import random
import unicodedata
import logging
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.languages import SupportedLanguage
from app.agent.brands.registry import get_brand_profile
from app.core.answer_format import answer_format_of
from app.core.brands import DEFAULT_BRAND, BrandSlug
from app.database.connection import get_db
from app.database import crud
from app.models.schemas import (
    BatchGenerateRequest,
    ChangeFormulaTypeRequest,
    GenerateFormulasRequest,
    MultiGenerateRequest,
    SaveMultiFormulaRequest,
    ReplaceNoteRequest,
    ReplaceNoteStatelessRequest,
    SaveAnswerRequest,
    SavePortraitRequest,
    SaveFormulaRequest,
    SaveProfileRequest,
    SelectFormulaRequest,
    SendFormulaByReferenceRequest,
    SendFormulaMailRequest,
    SimilarPerfumesRequest,
    StartMoodboardsRequest,
    StartSessionRequest,
    StartSessionResponse,
)
from app.config import get_settings
from app.services import catalog_service, formula_service, livekit_service, mail_service, moodboard_service, pdf_service, session_store, session_service, similar_perfumes_service

router = APIRouter(prefix="/api", tags=["sessions"])
logger = logging.getLogger("lylo.sessions_api")



def _uses_catalog(brand: str | None) -> bool:
    """La marque recommande des parfums du catalogue (Ester) au lieu de générer des formules."""
    return get_brand_profile(brand).result_engine == "catalog"

@router.post("/session/start", response_model=StartSessionResponse)
async def start_session(body: StartSessionRequest, db: AsyncSession = Depends(get_db)):
    owner_email = (body.owner_email or body.email or "").strip() or None
    owner_type = None
    owner_id = None
    customer = None
    logger.info(
        "[start_session] request language=%s voice_gender=%s question_count=%s mode=%s input_mode=%s brand=%s avatar=%s owner_email=%s",
        body.language,
        body.voice_gender,
        body.question_count,
        body.mode,
        body.input_mode,
        body.brand,
        body.avatar,
        bool(owner_email),
    )
    if owner_email:
        customer = await crud.get_customer_by_email(db, owner_email)
        if customer:
            owner_type = "customer"
            owner_id = customer.id
            if int(customer.sessions_available) <= 0:
                raise HTTPException(status_code=403, detail="Aucune session disponible")
            max_date = customer.max_date.date() if hasattr(customer.max_date, 'date') else customer.max_date
            if max_date and date.today() > max_date:
                raise HTTPException(status_code=403, detail="Date d'accès expirée")
            await crud.update_customer(db, customer.id, sessions_available=int(customer.sessions_available) - 1)
        else:
            member = await crud.get_team_member_by_email(db, owner_email)
            if not member:
                raise HTTPException(status_code=404, detail="Email introuvable")
            owner_type = "team"
            owner_id = member.id

    try:
        result = await session_service.create_session(
            language=body.language,
            voice_gender=body.voice_gender,
            question_count=body.question_count,
            mode=body.mode,
            input_mode=body.input_mode,
            brand=body.brand,
            email=(body.email or "").strip() or None,
            owner_email=owner_email,
            owner_type=owner_type,
            owner_id=owner_id,
            avatar=body.avatar,
            guide_destination=(body.guide_destination or "").strip() or None,
        )
        logger.info(
            "[start_session] success session_id=%s room=%s",
            result["session_id"],
            result["room_name"],
        )
    except Exception as e:
        if owner_email and customer:
            await crud.update_customer(db, customer.id, sessions_available=int(customer.sessions_available) + 1)
        logger.exception("[start_session] failed: %s", e)
        raise HTTPException(status_code=500, detail=f"Erreur création session: {e}")
    return result


@router.get("/session/{session_id}")
async def get_session(session_id: str):
    session = session_service.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


@router.delete("/session/{session_id}")
async def delete_session(session_id: str, db: AsyncSession = Depends(get_db)):
    meta = session_store.get_session_meta(session_id)
    if meta is None:
        raise HTTPException(status_code=404, detail="Session not found")
    room_name = meta.get("room_name", f"room_{session_id}")
    session_store.delete_session(session_id)
    await livekit_service.delete_room(room_name)
    return {"status": "ok", "session_id": session_id}


@router.get("/session_list")
async def session_list():
    return session_service.list_session_ids()


def _normalize(s: str) -> str:
    """Lowercase + supprime les accents pour comparaison souple."""
    return "".join(
        c for c in unicodedata.normalize("NFD", s.lower())
        if unicodedata.category(c) != "Mn"
    )


def _canonical_choice(submitted: str, valid_labels: list[str]) -> str:
    """Retourne le label canonique le plus proche parmi valid_labels.

    Ordre de priorité :
    1. Correspondance exacte (insensible à la casse/accents)
    2. Correspondance du préfixe avant " - " (insensible à la casse/accents)
    3. Le label canonique dont le préfixe normalisé contient le texte soumis
    4. Valeur soumise inchangée si aucun match
    """
    norm_submitted = _normalize(submitted)
    # Préfixe soumis (avant " - ")
    submitted_prefix = norm_submitted.split(" - ")[0].strip()

    for label in valid_labels:
        if _normalize(label) == norm_submitted:
            return label

    for label in valid_labels:
        label_prefix = _normalize(label).split(" - ")[0].strip()
        if label_prefix == submitted_prefix:
            return label

    for label in valid_labels:
        label_prefix = _normalize(label).split(" - ")[0].strip()
        if submitted_prefix in label_prefix or label_prefix in submitted_prefix:
            return label

    return submitted


def _normalize_choices(choices: list[str], valid_labels: list[str]) -> list[str]:
    return [_canonical_choice(c, valid_labels) for c in choices]


@router.post("/session/{session_id}/save-answer")
async def save_answer(session_id: str, body: SaveAnswerRequest):
    if not session_store.is_profile_complete(session_id):
        raise HTTPException(
            status_code=400,
            detail="Profile incomplete, cannot save answers yet",
        )

    # Récupérer les choix valides pour cette question depuis la session
    meta = session_store.get_session_meta(session_id)
    top_2 = body.top_2
    bottom_2 = body.bottom_2
    if meta:
        questions = meta.get("questions", [])
        question = next((q for q in questions if q["id"] == body.question_id), None)
        if question:
            valid_labels = [
                c["label"] if isinstance(c, dict) else c
                for c in question.get("choices", [])
            ]
            top_2 = _normalize_choices(top_2, valid_labels)
            bottom_2 = _normalize_choices(bottom_2, valid_labels)

    session_store.save_answer(
        session_id=session_id,
        question_id=body.question_id,
        question_text=body.question_text,
        top_2=top_2,
        bottom_2=bottom_2,
        positive_label=((meta or {}).get("answer_format") or {}).get("positive_label"),
        negative_label=((meta or {}).get("answer_format") or {}).get("negative_label"),
    )
    return {"status": "ok"}


@router.post("/session/{session_id}/save-portrait")
async def save_portrait(session_id: str, body: SavePortraitRequest):
    """Mode Libre : le portrait issu de la discussion remplace les réponses au questionnaire."""
    if not session_store.is_profile_complete(session_id):
        raise HTTPException(status_code=400, detail="Profile incomplete, cannot save portrait yet")
    session_store.save_portrait(session_id, body.portrait)
    return {"status": "ok"}


@router.get("/session/{session_id}/answers")
async def get_answers(session_id: str):
    data = session_store.get_session_answers(session_id)
    if data is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return data


@router.post("/session/{session_id}/save-profile")
async def save_profile(session_id: str, body: SaveProfileRequest):
    session_store.save_user_profile(session_id, body.field, body.value)
    complete = session_store.is_profile_complete(session_id)
    missing = session_store.get_missing_profile_fields(session_id)
    state = "questionnaire" if complete else "collecting_profile"
    return {
        "status": "ok",
        "state": state,
        "profile_complete": complete,
        "missing_fields": missing,
    }


@router.get("/session/{session_id}/state")
async def get_state(session_id: str):
    state = session_store.get_session_state(session_id)
    complete = session_store.is_profile_complete(session_id)
    missing = session_store.get_missing_profile_fields(session_id)
    mail_available = session_store.get_selected_formula(session_id) is not None
    return {
        "state": state,
        "profile_complete": complete,
        "missing_fields": missing,
        "mail_available": mail_available,
    }


@router.get("/session/{session_id}/profile")
async def get_profile(session_id: str):
    profile = session_store.get_user_profile(session_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    return profile


@router.post("/session/{session_id}/generate-formulas")
async def generate_formulas(
    session_id: str, background_tasks: BackgroundTasks,
    body: GenerateFormulasRequest = GenerateFormulasRequest(),
):
    if not session_store.is_profile_complete(session_id):
        raise HTTPException(
            status_code=400,
            detail="Profile incomplete, cannot generate formulas",
        )
    meta = session_store.get_session_meta(session_id) or {}
    brand = meta.get("brand", "lylo")
    if _uses_catalog(brand):
        result = await catalog_service.match_perfumes(session_id, count=3)
    else:
        result = await formula_service.generate_formulas(session_id, force_type=body.formula_type)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    _queue_moodboards(background_tasks, result.get("formulas", []), meta.get("language", "fr"))
    return result


def _extract_moodboard_fields(formula: dict) -> dict:
    moodboard = formula.get("moodboard") or {}
    return {
        "moodboard_notes_key": moodboard.get("notes_key"),
        "moodboard_image_url": moodboard.get("image_url"),
    }


def _queue_moodboards(background_tasks: BackgroundTasks, formulas: list[dict], language: str) -> None:
    """Démarre la génération des moodboards dès que les formules existent, en tâche de
    fond — la réponse HTTP de génération part immédiatement, sans attendre les images.
    Le résultat est mis en cache par notes_key (formula_moodboards), donc une sélection
    ultérieure de l'une de ces formules retrouvera l'image déjà prête ou en cours."""
    for formula in formulas:
        if formula.get("source") == "catalog":
            continue
        background_tasks.add_task(
            moodboard_service.generate_moodboard_in_background, formula, language,
        )


@router.post("/session/{session_id}/select-formula")
async def select_formula(
    session_id: str, body: SelectFormulaRequest, background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    meta = session_store.get_session_meta(session_id) or {}
    brand = meta.get("brand", "lylo")

    if _uses_catalog(brand):
        result = catalog_service.select_match(session_id, body.formula_index)
    else:
        result = formula_service.select_formula(session_id, body.formula_index)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])

    formula = result["formula"]
    profile = session_store.get_user_profile(session_id) or {}
    customer_name = " ".join(
        part for part in [profile.get("first_name"), profile.get("last_name")] if part
    ) or None

    if _uses_catalog(brand):
        db_formula = await crud.create_generated_formula(
            db,
            session_id=session_id,
            brand=brand,
            source="catalog",
            profile=formula.get("brand"),
            formula_type=None,
            catalog_brand=formula.get("brand"),
            catalog_perfume_name=formula.get("name"),
            match_reason=formula.get("match_reason"),
            top_notes=formula.get("top_notes"),
            heart_notes=formula.get("heart_notes"),
            base_notes=formula.get("base_notes"),
            sizes=None,
            customer_name=customer_name,
            customer_email=profile.get("email"),
            customer_gender=profile.get("gender"),
            customer_first_name=profile.get("first_name"),
            language=meta.get("language"),
            input_mode=meta.get("input_mode"),
            session_mode=meta.get("mode"),
            participant_id=meta.get("participant_id"),
            owner_type=meta.get("owner_type"),
            owner_team_id=meta.get("owner_id") if meta.get("owner_type") == "team" else None,
            owner_customer_id=meta.get("owner_id") if meta.get("owner_type") == "customer" else None,
        )
    else:
        db_formula = await crud.create_generated_formula(
            db,
            session_id=session_id,
            brand=brand,
            source="generated",
            profile=formula.get("profile"),
            formula_type=formula.get("formula_type"),
            top_notes=formula.get("top_notes"),
            heart_notes=formula.get("heart_notes"),
            base_notes=formula.get("base_notes"),
            sizes=formula.get("sizes"),
            customer_name=customer_name,
            customer_email=profile.get("email"),
            customer_gender=profile.get("gender"),
            customer_first_name=profile.get("first_name"),
            language=meta.get("language"),
            input_mode=meta.get("input_mode"),
            session_mode=meta.get("mode"),
            perfume_name=formula.get("perfume_name") or profile.get("perfume_name"),
            **_extract_moodboard_fields(formula),
            participant_id=meta.get("participant_id"),
            owner_type=meta.get("owner_type"),
            owner_team_id=meta.get("owner_id") if meta.get("owner_type") == "team" else None,
            owner_customer_id=meta.get("owner_id") if meta.get("owner_type") == "customer" else None,
        )
    result["reference"] = db_formula.reference

    if not _uses_catalog(brand) and not db_formula.moodboard_image_url:
        background_tasks.add_task(
            moodboard_service.generate_moodboard_for_reference,
            db_formula.reference,
            formula,
            meta.get("language", "fr"),
        )

    # Plus d'envoi automatique ici : l'utilisateur déclenche l'envoi explicitement via
    # le bouton "Recevoir par mail" (POST /formulas/{reference}/send-mail), qui recueille
    # aussi son nom/prénom à cette occasion plutôt qu'à l'oral ou à la configuration.
    return result


@router.post("/session/{session_id}/change-formula-type")
async def change_formula_type(session_id: str, body: ChangeFormulaTypeRequest):
    result = await formula_service.change_selected_formula_type(session_id, body.formula_type)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.get("/session/{session_id}/available-ingredients/{note_type}")
async def available_ingredients(session_id: str, note_type: str):
    result = await formula_service.get_available_ingredients(session_id, note_type)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.post("/session/{session_id}/replace-note")
async def replace_note(
    session_id: str, body: ReplaceNoteRequest, background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    result = await formula_service.replace_note(
        session_id, body.note_type, body.old_note, body.new_note
    )
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    formula = session_store.get_selected_formula(session_id)
    if formula:
        await crud.update_generated_formula_by_session(
            db,
            session_id=session_id,
            top_notes=formula.get("top_notes"),
            heart_notes=formula.get("heart_notes"),
            base_notes=formula.get("base_notes"),
            sizes=formula.get("sizes"),
            **_extract_moodboard_fields(formula),
        )
    return result


@router.get("/formulas/{reference}/moodboard")
async def get_formula_moodboard(reference: str, db: AsyncSession = Depends(get_db)):
    """Poll léger pour récupérer l'image moodboard une fois générée en arrière-plan."""
    formula = await crud.get_generated_formula_by_reference(db, reference)
    if not formula:
        raise HTTPException(status_code=404, detail="Formula not found")
    return {
        "reference": reference,
        "moodboard_image_url": formula.moodboard_image_url,
        "ready": formula.moodboard_image_url is not None,
    }


@router.post("/formulas/moodboard/start")
async def start_moodboards(body: StartMoodboardsRequest, background_tasks: BackgroundTasks):
    """Démarre la génération des moodboards dès l'écran de comparaison (avant toute
    sélection/sauvegarde), par notes_key uniquement — pas de session ni de reference requise.
    Le résultat est mis en cache (formula_moodboards), donc une sélection ultérieure de l'une
    de ces formules retrouvera directement l'image déjà prête ou en cours."""
    started = []
    for formula in body.formulas:
        notes_key = moodboard_service.build_notes_key(formula)
        background_tasks.add_task(
            moodboard_service.generate_moodboard_in_background, formula, body.language,
        )
        started.append(notes_key)
    return {"notes_keys": started}


@router.get("/formulas/moodboard/by-notes/{notes_key}")
async def get_moodboard_by_notes(notes_key: str):
    """Poll par notes_key — utilisé tant qu'aucune reference DB n'existe encore pour la
    formule (avant sélection/sauvegarde définitive)."""
    image_url = await moodboard_service.get_moodboard_image_url(notes_key)
    return {
        "notes_key": notes_key,
        "moodboard_image_url": image_url,
        "ready": image_url is not None,
    }


@router.get("/session/{session_id}/formula/pdf")
async def get_formula_pdf(session_id: str):
    formula = session_store.get_selected_formula(session_id)
    if formula is None:
        raise HTTPException(status_code=404, detail="No formula selected for this session")
    pdf_bytes = pdf_service.generate_formula_pdf(formula)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="formule-{session_id}.pdf"'},
    )


@router.get("/sessions/all-answers")
async def get_all_answers():
    return session_store.get_all_sessions()


@router.get("/languages")
async def get_languages(db: AsyncSession = Depends(get_db)):
    return {"languages": await crud.get_distinct_question_languages(db)}


@router.get("/questions")
async def get_questions(
    count: int = 12,
    language: SupportedLanguage = "fr",
    brand: BrandSlug = DEFAULT_BRAND,
    db: AsyncSession = Depends(get_db),
):
    groups = await crud.get_active_question_groups_with_questions(db, language=language, brand=brand)
    if not groups:
        raise HTTPException(
            status_code=404, detail=f"Aucun questionnaire actif pour la marque '{brand}'",
        )
    selected_group = random.choice(groups)
    questions = session_service.order_questions_for_front(selected_group.name, selected_group.questions)
    selected = questions[:count]
    return {
        "group_id": selected_group.id,
        "group_name": selected_group.name,
        "answer_format": answer_format_of(selected_group, language),
        "questions": [
            {
                "id": q.id,
                "question": q.text,
                "choices": [{"label": c.text, "image": c.image_url or ""} for c in q.choices],
            }
            for q in selected
        ]
    }


@router.post("/formulas/send-mail")
async def send_formula_mail(body: SendFormulaMailRequest, background_tasks: BackgroundTasks):
    try:
        mail_service.send_formula_mail_stateless(body.email, body.formula, body.language)
    except Exception as e:
        print(f"[mail] Erreur envoi: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    return {"status": "ok"}


@router.post("/formulas/{reference}/send-mail")
async def send_formula_mail_by_reference(
    reference: str,
    body: SendFormulaByReferenceRequest,
    db: AsyncSession = Depends(get_db),
):
    db_formula = await crud.get_generated_formula_by_reference(db, reference)
    if not db_formula:
        raise HTTPException(status_code=404, detail="Formula not found")

    target_email = (body.email or db_formula.customer_email or "").strip()
    if not target_email:
        raise HTTPException(
            status_code=400,
            detail="Missing email: provide one or store a customer_email on the formula",
        )

    target_name = " ".join(
        part for part in [(body.first_name or "").strip(), (body.last_name or "").strip()] if part
    ) or None

    updates: dict = {}
    if body.email and body.email.strip() != (db_formula.customer_email or "").strip():
        updates["customer_email"] = target_email
    if target_name and target_name != (db_formula.customer_name or ""):
        updates["customer_name"] = target_name
    # Champs optionnels : on n'écrase une valeur existante que si une nouvelle est fournie.
    for field, column in (
        ("first_name", "customer_first_name"),
        ("company", "customer_company"),
        ("job_title", "customer_job_title"),
    ):
        value = (getattr(body, field) or "").strip()
        if value and value != (getattr(db_formula, column) or ""):
            updates[column] = value
    if updates:
        db_formula = await crud.update_generated_formula_by_reference(db, reference, **updates)
        if not db_formula:
            raise HTTPException(status_code=404, detail="Formula not found")

    formula = {
        "reference": db_formula.reference,
        "session_id": db_formula.session_id,
        "profile": db_formula.profile,
        "formula_type": db_formula.formula_type,
        "source": db_formula.source,
        "brand": db_formula.catalog_brand,
        "name": db_formula.catalog_perfume_name,
        "match_reason": db_formula.match_reason,
        "top_notes": db_formula.top_notes,
        "heart_notes": db_formula.heart_notes,
        "base_notes": db_formula.base_notes,
        "sizes": db_formula.sizes,
        "customer_name": db_formula.customer_name,
        "customer_email": db_formula.customer_email,
        "customer_gender": db_formula.customer_gender,
        "perfume_name": db_formula.perfume_name,
        "language": db_formula.language,
        "participant_id": db_formula.participant_id,
        "owner_type": db_formula.owner_type,
        "owner_team_id": db_formula.owner_team_id,
        "owner_customer_id": db_formula.owner_customer_id,
        "created_at": db_formula.created_at.isoformat() if db_formula.created_at else None,
    }

    try:
        mail_service.send_formula_mail_stateless(
            target_email,
            formula,
            db_formula.language or "fr",
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to send email: {exc}")

    return {
        "status": "ok",
        "reference": db_formula.reference,
        "email": target_email,
    }


@router.get("/formulas")
async def list_formulas(
    search: str = "",
    page: int = 1,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
):
    skip = (max(page, 1) - 1) * limit
    rows, total = await crud.get_formulas(db, search=search.strip(), skip=skip, limit=limit)
    return {
        "total": total,
        "page": page,
        "limit": limit,
        "results": [
            {
                "id": r.id,
                "reference": r.reference,
                "session_id": r.session_id,
                "profile": r.profile,
                "formula_type": r.formula_type,
                "top_notes": r.top_notes,
                "heart_notes": r.heart_notes,
                "base_notes": r.base_notes,
                "sizes": r.sizes,
                "customer_name": r.customer_name,
                "customer_email": r.customer_email,
                "customer_company": r.customer_company,
                "customer_job_title": r.customer_job_title,
                # Lignes antérieures à la colonne : on retombe sur le 1er mot de customer_name.
                "customer_first_name": r.customer_first_name
                or ((r.customer_name or "").split() or [None])[0],
                "perfume_name": r.perfume_name,
                "language": r.language,
                "moodboard_notes_key": r.moodboard_notes_key,
                "moodboard_image_url": r.moodboard_image_url,
                "participant_id": r.participant_id,
                "owner_type": r.owner_type,
                "owner_team_id": r.owner_team_id,
                "owner_customer_id": r.owner_customer_id,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }


@router.post("/formulas/save")
async def save_formula(
    body: SaveFormulaRequest, background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    formula = body.formula
    db_formula = await crud.create_generated_formula(
        db,
        session_id=formula.get("session_id") or ("quiz-multi" if body.participant_color else "quiz"),
        profile=formula.get("profile"),
        formula_type=formula.get("formula_type"),
        top_notes=formula.get("top_notes"),
        heart_notes=formula.get("heart_notes"),
        base_notes=formula.get("base_notes"),
        sizes=formula.get("sizes"),
        customer_name=body.customer_name,
        customer_email=body.customer_email,
        language=body.language,
        input_mode=body.input_mode,
        perfume_name=formula.get("perfume_name"),
        **_extract_moodboard_fields(formula),
        participant_id=body.participant_id,
        participant_color=body.participant_color,
    )

    if not db_formula.moodboard_image_url:
        background_tasks.add_task(
            moodboard_service.generate_moodboard_for_reference,
            db_formula.reference,
            formula,
            body.language or "fr",
        )

    return {"reference": db_formula.reference}


@router.post("/formulas/replace-note")
async def replace_note_stateless(
    body: ReplaceNoteStatelessRequest, db: AsyncSession = Depends(get_db)
):
    """Remplace une note dans une formule sans session serveur active — utilisé par l'écran
    de personnalisation visuelle (mode quiz), où le client choisit une des 2 alternatives
    proposées pour une note plutôt que de le dire à l'oral."""
    result = await formula_service.replace_note_stateless(
        body.formula, body.note_type, body.old_note, body.new_note, body.language, body.brand,
    )
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])

    if body.reference:
        updated = result["formula"]
        await crud.update_generated_formula_by_reference(
            db,
            body.reference,
            top_notes=updated.get("top_notes"),
            heart_notes=updated.get("heart_notes"),
            base_notes=updated.get("base_notes"),
            sizes=updated.get("sizes"),
        )

    # Mode vocal : garde l'état de session (lu par l'agent via l'API) aligné sur l'écran.
    if body.session_id and session_store.get_selected_formula(body.session_id):
        session_store.save_selected_formula(body.session_id, result["formula"])

    return result


@router.post("/formulas/similar-perfumes")
async def similar_perfumes(body: SimilarPerfumesRequest):
    """Cherche, via un LLM avec accès web, 2 parfums du commerce ressemblant à la
    formule donnée — appelé à la demande (bouton "?" sur la carte formule), pas
    automatiquement à la génération."""
    result = await similar_perfumes_service.find_similar_perfumes(body.formula, body.language)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.post("/formulas/generate")
async def batch_generate_formulas(body: BatchGenerateRequest, background_tasks: BackgroundTasks):
    answers = {
        str(a.question_id): {
            "question": a.question_text,
            "top_2": a.top_2,
            "bottom_2": a.bottom_2,
            "positive_label": a.positive_label,
            "negative_label": a.negative_label,
        }
        for a in body.answers
    }
    if _uses_catalog(body.brand):
        result = await catalog_service.match_perfumes_stateless(
            answers=answers,
            language=body.language,
            has_allergies=body.has_allergies,
            user_allergens_raw=body.allergies or "",
        )
    else:
        result = await formula_service.generate_formulas_stateless(
            answers=answers,
            language=body.language,
            has_allergies=body.has_allergies,
            user_allergens_raw=body.allergies or "",
            has_disliked_notes=body.has_disliked_notes,
            user_dislikes_raw=body.disliked_notes or "",
            force_type=body.formula_type,
            perfume_name=body.perfume_name,
            brand=body.brand,
        )
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    _queue_moodboards(background_tasks, result.get("formulas", []), body.language)
    return result


@router.post("/formulas/generate-multi")
async def multi_generate_formulas(body: MultiGenerateRequest, background_tasks: BackgroundTasks):
    """Génère 2 formules pour chaque participant (mode visuel multi-utilisateurs)."""
    results = []
    for participant in body.participants:
        answers = {
            str(a.question_id): {
                "question": a.question_text,
                "top_2": a.top_2,
                "bottom_2": a.bottom_2,
            "positive_label": a.positive_label,
            "negative_label": a.negative_label,
            }
            for a in participant.answers
        }
        if _uses_catalog(body.brand):
            result = await catalog_service.match_perfumes_stateless(
                answers=answers,
                language=body.language,
                has_allergies=participant.has_allergies,
                user_allergens_raw=participant.allergies or "",
            )
        else:
            result = await formula_service.generate_formulas_stateless(
                answers=answers,
                language=body.language,
                has_allergies=participant.has_allergies,
                user_allergens_raw=participant.allergies or "",
                has_disliked_notes=participant.has_disliked_notes,
                user_dislikes_raw=participant.disliked_notes or "",
                force_type=participant.formula_type,
                perfume_name=participant.perfume_name,
                brand=body.brand,
            )
        if "error" in result:
            raise HTTPException(status_code=400, detail=f"[{participant.color}] {result['error']}")
        _queue_moodboards(background_tasks, result.get("formulas", []), body.language)
        results.append({
            "color": participant.color,
            "formulas": result.get("formulas", []),
        })
    return {"participants": results}


@router.post("/formulas/save-multi")
async def save_multi_formulas(
    body: SaveMultiFormulaRequest, background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """Sauvegarde la formule sélectionnée par chaque participant, avec référence individuelle."""
    saved = []
    for sel in body.selections:
        formula = sel.formula
        db_formula = await crud.create_generated_formula(
            db,
            session_id=formula.get("session_id") or "quiz-multi",
            profile=formula.get("profile"),
            formula_type=formula.get("formula_type"),
            top_notes=formula.get("top_notes"),
            heart_notes=formula.get("heart_notes"),
            base_notes=formula.get("base_notes"),
            sizes=formula.get("sizes"),
            customer_name=sel.customer_name,
            customer_email=sel.customer_email,
            language=body.language,
            perfume_name=formula.get("perfume_name"),
            **_extract_moodboard_fields(formula),
            input_mode=body.input_mode,
            participant_color=sel.color,
            participant_id=sel.participant_id,
        )
        if not db_formula.moodboard_image_url:
            background_tasks.add_task(
                moodboard_service.generate_moodboard_for_reference,
                db_formula.reference,
                formula,
                body.language or "fr",
            )
        saved.append({
            "color": sel.color,
            "reference": db_formula.reference,
        })
    return {"saved": saved}
