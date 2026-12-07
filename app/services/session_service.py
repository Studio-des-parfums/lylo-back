import random
import uuid
import logging

from app.config import get_settings
from app.database.connection import AsyncSessionLocal
from app.core.answer_format import answer_format_of
from app.database import crud
from app.services.livekit_service import create_token, create_room_with_agent
from app.services import session_store

logger = logging.getLogger("lylo.session")
_GROUP_PRIORITY_BY_NAME = {
    "Questionnaire 1": [12, 18, 13, 11],
    "Questionnaire 1 EN": [24, 30, 25, 23],
}


def order_questions_for_front(group_name: str, questions: list):
    """Prioritize image-backed questions for selected groups, keep others shuffled."""
    items = list(questions)
    random.shuffle(items)

    priority_ids = _GROUP_PRIORITY_BY_NAME.get(group_name)
    if not priority_ids:
        return items

    priority_index = {question_id: index for index, question_id in enumerate(priority_ids)}
    prioritized = [q for q in items if q.id in priority_index]
    remaining = [q for q in items if q.id not in priority_index]
    prioritized.sort(key=lambda q: priority_index[q.id])
    return prioritized + remaining


async def _load_questions_from_db(language: str, count: int, brand: str) -> tuple[list[dict], dict]:
    """Charge les questions et le format de réponse du questionnaire actif de la marque."""
    async with AsyncSessionLocal() as db:
        groups = await crud.get_active_question_groups_with_questions(db, language=language, brand=brand)

    if not groups:
        raise ValueError(
            f"Aucun questionnaire actif pour la marque '{brand}' et la langue '{language}'"
        )

    selected_group = random.choice(groups)
    questions = order_questions_for_front(selected_group.name, selected_group.questions)
    selected = questions[:count]

    result = []
    for q in selected:
        choices = list(q.choices)
        random.shuffle(choices)
        result.append({
            "id": q.id,
            "question": q.text,
            "choices": [
                {"label": c.text, "image": c.image_url or ""}
                for c in choices
            ],
        })
    return result, answer_format_of(selected_group, language)


async def create_session(
    language: str,
    voice_gender: str,
    question_count: int,
    mode: str = "guided",
    input_mode: str = "voice",
    brand: str = "lylo",
    email: str | None = None,
    owner_email: str | None = None,
    owner_type: str | None = None,
    owner_id: int | None = None,
    avatar: bool = True,
    guide_destination: str | None = None,
) -> dict:
    settings = get_settings()

    session_id = str(uuid.uuid4())
    room_name = f"room_{session_id}"
    user_identity = f"user_{session_id}"

    voice_id = settings.get_voice_id(language, voice_gender)
    questions, answer_format = await _load_questions_from_db(language, question_count, brand)
    if mode == "free":
        questions = []  # pas de questionnaire : discussion libre

    user_token = create_token(user_identity, room_name)

    # Save metadata BEFORE dispatching the agent so it can find the session immediately
    session_store.save_session_meta(
        session_id=session_id,
        language=language,
        voice_gender=voice_gender,
        voice_id=voice_id,
        room_name=room_name,
        questions=questions,
        answer_format=answer_format,
        mode=mode,
        input_mode=input_mode,
        brand=brand,
        email=email,
        owner_email=owner_email,
        owner_type=owner_type,
        owner_id=owner_id,
        avatar=avatar,
        guide_destination=guide_destination,
    )
    logger.info(
        "[session] session meta saved session_id=%s room=%s language=%s voice_gender=%s questions=%s mode=%s input_mode=%s brand=%s avatar=%s",
        session_id,
        room_name,
        language,
        voice_gender,
        len(questions),
        mode,
        input_mode,
        brand,
        avatar,
    )

    try:
        logger.info("[session] creating LiveKit room and dispatch for session_id=%s room=%s", session_id, room_name)
        await create_room_with_agent(room_name)
        logger.info("[session] LiveKit room ready for session_id=%s room=%s", session_id, room_name)
    except Exception:
        logger.exception("[session] failed to create LiveKit room for session_id=%s room=%s", session_id, room_name)
        session_store.delete_session(session_id)
        raise

    return {
        "session_id": session_id,
        "room_name": room_name,
        "token": user_token,
        "livekit_url": settings.livekit_url,
        "identity": user_identity,
    }


def get_session(session_id: str) -> dict | None:
    return session_store.get_session_meta(session_id)


def list_session_ids() -> list[str]:
    return session_store.list_session_ids()
