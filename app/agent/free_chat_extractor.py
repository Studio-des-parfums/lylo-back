"""Mode Libre : prise de notes par un appel LLM séparé, après chaque réponse de l'utilisateur.

Le modèle de conversation oubliait d'appeler note_insight (3 notes sur toute une session) :
les étapes restaient bloquées côté code pendant qu'il passait à autre chose, puis il improvisait
des questions de remplissage. Ici, le code extrait lui-même les notes de chaque échange.
"""
import json
import logging
import re

from openai import AsyncOpenAI

from app.agent.free_chat_topics import TOPICS

logger = logging.getLogger("lylo.agent")

MODEL = "gpt-4.1-mini"

_SYSTEM = """You are the note-taker of a perfume specialist who is chatting with a customer to create their personal perfume.
From the LAST exchange only (the specialist's question and the customer's answer), extract what is useful for the perfume.

Return JSON: {"subject_answered": ..., "occupation": ..., "job_known": ..., "new_activities": [...], "notes": [{"topic": ..., "note": ..., "implication": ...}], "corrections": [{"note_number": ..., "note": ...}], "deletions": [note_number, ...]}
- topic: one of %(topics)s. Use the topic the answer is about (the current step is "%(step)s").
- note: ONE short factual sentence, about the person's tastes and life only, never about the conversation itself (no "il précise", "il corrige", "il confirme") in %(lang)s, third person, with the first name "%(name)s". If a perfume is named, add its known family and main notes in brackets, e.g. "Marine porte L'Interdit de Givenchy (floral blanc : tubéreuse, jasmin, patchouli)".
- implication: what it suggests for the perfume, as an expert perfumer (e.g. "casanière, cocooning → notes douces et chaleureuses, pas pétillantes"), in %(lang)s.
- ONLY note what helps choose the perfume: tastes, character, lifestyle, places, moods, occasions, perfumes. A bare fact with no olfactive interest is NOT a note: "Dwain est développeur" alone is useless; "Dwain est développeur, passionné, en télétravail la plupart du temps" says something about his life and the occasions to wear it. Wait for details if the answer is too thin.
- NO REPETITION: if the answer completes or refines an existing note (same subject: holidays, job, a perfume, a hobby…), do NOT add a new note: put a "correction" that rewrites that note as ONE merged sentence (e.g. notes "Dwain part en vacances pour Noël" + answer "en Espagne, à la mer" → correction: "Dwain passe Noël et le Nouvel An en Espagne, au bord de la mer."). One subject = one note.
- NEVER put the age (or "X ans"), first name, gender, pregnancy, allergies or disliked smells (stored elsewhere), nor anything already in the existing notes.
- If the customer corrects something in the existing notes, put it in "corrections": note_number from the list, and note = the CORRECT fact rewritten (e.g. "Marine est préparatrice en pharmacie en laboratoire."), not a negation. Do not also add it as a new note.
- If an existing note is wrong and the customer gives NO replacement fact (e.g. "non, je ne suis pas en formation"), put its note_number in "deletions" and nothing in "corrections". A note must NEVER state what the person is not ("Marine n'est pas en formation" is forbidden).
- subject_answered: the specialist's question was about the subject "%(subject)s". true only if the answer FULLY gives it: for "ce qu'il/elle fait concrètement" a real description of their tasks (not just "du code" or "des trucs"), for "s'il/elle aime … et pourquoi" BOTH whether they like it AND a reason. A bare "oui", "non", "ça va" is false. If there is no subject, true.
- occupation: what the customer does in life according to this answer: "work", "study", "school" (child/teenager at school), "retired", "none", or null if this answer does not say. job_known: true if the precise job is stated ("développeur", "infirmière"), false otherwise (e.g. just "je travaille").
- new_activities: ONLY free-time activities, hobbies or passions mentioned in this answer (TV, video games, sport, music, reading, cooking, restaurants, outings, hiking…), one item per activity, never grouped, as a short label in %(lang)s saying what to find out, e.g. "restaurant : type de cuisine préféré", "musique : genres préférés", "PlayStation : types de jeux préférés", "randonnée : où il/elle aime randonner". NEVER the job, travel, seasons, perfumes or intensity. Skip an activity if this answer already gives the preference or if it is already in "Still to explore".
- Nothing useful (e.g. "oui", "je ne sais pas", a confirmation already noted) → empty lists. Never invent."""

_LANG = {"fr": "French", "en": "English", "es": "Spanish", "de": "German", "ar": "Arabic", "ru": "Russian",
         "nl": "Dutch"}

_client: AsyncOpenAI | None = None

# Une note ne dit jamais ce que la personne n'est pas : une « correction » négative = suppression.
_NEGATION = re.compile(r"\b(n'|ne|pas|plus|jamais|not|no longer|never)\b", re.IGNORECASE)


# Infos déjà affichées dans la carte profil : jamais dans les notes (le modèle y mettait l'âge).
_PROFILE_INFO = re.compile(r"\b\d+\s*ans\b|\b(âgée?|age[ds]?|years? old|enceinte|allergi|prénom|prenom|orthographe|épel|epel|s'appelle|first name)", re.IGNORECASE)


def similar_note_index(note: str, notes: list[str], threshold: float = 0.7) -> int | None:
    """Index d'une note existante qui dit presque la même chose (le modèle ajoutait
    « X porte Paradigme de Prada » une 2e fois au lieu de corriger la 1re)."""
    from difflib import SequenceMatcher
    a = re.sub(r"\W+", " ", note.lower()).strip()
    best, best_i = 0.0, None
    for i, n in enumerate(notes):
        b = re.sub(r"\W+", " ", n.lower()).strip()
        r = 1.0 if (a in b or b in a) else SequenceMatcher(None, a, b).ratio()
        if r > best:
            best, best_i = r, i
    return best_i if best >= threshold else None


def merge_pending(pending: list[str], explored: list, new: list) -> list[str]:
    """La liste « à creuser » est tenue par le code : un élément n'en sort que si le modèle dit
    explicitement qu'il est réglé (il en perdait en renvoyant une liste complète réécrite)."""
    done = {e - 1 for e in explored if isinstance(e, int)}
    kept = [p for i, p in enumerate(pending) if i not in done]
    known = {p.split(":")[0].strip().lower() for p in kept}
    for item in new:
        item = str(item).strip()
        if item and item.split(":")[0].strip().lower() not in known:
            kept.append(item)
            known.add(item.split(":")[0].strip().lower())
    return kept[:8]


def clean(notes: list[dict], corrections: list[dict], deletions: list[int]) -> dict:
    """Rend le résultat du modèle cohérent (il mélange parfois correction, suppression et ajout)."""
    notes = [n for n in notes if not _PROFILE_INFO.search(str(n["note"]))]
    corrections = [c for c in corrections if not _PROFILE_INFO.search(str(c["note"]))]
    deleted = set(deletions)
    kept = []
    for c in corrections:
        if c["note_number"] in deleted or _NEGATION.search(str(c["note"])):
            deleted.add(c["note_number"])
        else:
            kept.append(c)
    corrected = {str(c["note"]).strip().lower() for c in kept}
    notes = [n for n in notes if str(n["note"]).strip().lower() not in corrected]
    return {"notes": notes, "corrections": kept, "deletions": sorted(deleted)}


async def extract(*, step: str, name: str, lang: str, question: str, answer: str, notes: list[str],
                  pending: list[str] | None = None, subject: str | None = None) -> dict:
    global _client
    _client = _client or AsyncOpenAI()
    existing = "\n".join(f"{i}. {n}" for i, n in enumerate(notes, 1)) or "(none)"
    todo = "\n".join(f"{i}. {p}" for i, p in enumerate(pending or [], 1)) or "(none)"
    system = _SYSTEM % {"topics": ", ".join(TOPICS), "step": step, "lang": _LANG.get(lang, "French"), "name": name,
                       "subject": subject or "(none)"}
    try:
        resp = await _client.chat.completions.create(
            model=MODEL,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": f"Existing notes:\n{existing}\n\nStill to explore:\n{todo}\n\nSpecialist: {question}\nCustomer: {answer}"},
            ],
        )
        data = json.loads(resp.choices[0].message.content or "{}")
    except Exception as e:  # une note manquée ne doit jamais casser la conversation
        logger.warning(f"[FREE] extraction des notes échouée : {e}")
        return {"notes": [], "corrections": [], "deletions": [], "pending": list(pending or []),
                "occupation": None, "job_known": False, "subject_answered": True}
    notes_out = [n for n in data.get("notes", []) if isinstance(n, dict) and n.get("topic") in TOPICS
                 and str(n.get("note", "")).strip()]
    corrections = [c for c in data.get("corrections", []) if isinstance(c, dict)
                   and isinstance(c.get("note_number"), int) and str(c.get("note", "")).strip()]
    deletions = [d for d in data.get("deletions", []) if isinstance(d, int)]
    out = clean(notes_out, corrections, deletions)
    out["occupation"] = data.get("occupation") if data.get("occupation") in ("work", "study", "school", "retired", "none") else None
    out["job_known"] = bool(data.get("job_known"))
    out["subject_answered"] = data.get("subject_answered") is not False
    out["pending"] = merge_pending(list(pending or []), [], data.get("new_activities", []))
    return out
