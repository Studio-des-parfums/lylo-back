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

Return JSON: {"pending": [...], "notes": [{"topic": ..., "note": ..., "implication": ...}], "corrections": [{"note_number": ..., "note": ...}], "deletions": [note_number, ...]}
- topic: one of %(topics)s. Use the topic the answer is about (the current step is "%(step)s").
- note: ONE short factual sentence in %(lang)s, third person, with the first name "%(name)s". If a perfume is named, add its known family and main notes in brackets, e.g. "Marine porte L'Interdit de Givenchy (floral blanc : tubéreuse, jasmin, patchouli)".
- implication: what it suggests for the perfume, as an expert perfumer (e.g. "casanière, cocooning → notes douces et chaleureuses, pas pétillantes"), in %(lang)s.
- ONLY note what helps choose the perfume: tastes, character, lifestyle, places, moods, occasions, perfumes. A bare fact with no olfactive interest is NOT a note: "Dwain est développeur" alone is useless; "Dwain est développeur, passionné, en télétravail la plupart du temps" says something about his life and the occasions to wear it. Wait for details if the answer is too thin.
- NO REPETITION: if the answer completes or refines an existing note (same subject: holidays, job, a perfume, a hobby…), do NOT add a new note: put a "correction" that rewrites that note as ONE merged sentence (e.g. notes "Dwain part en vacances pour Noël" + answer "en Espagne, à la mer" → correction: "Dwain passe Noël et le Nouvel An en Espagne, au bord de la mer."). One subject = one note.
- NEVER put the age (or "X ans"), first name, gender, pregnancy, allergies or disliked smells (stored elsewhere), nor anything already in the existing notes.
- If the customer corrects something in the existing notes, put it in "corrections": note_number from the list, and note = the CORRECT fact rewritten (e.g. "Marine est préparatrice en pharmacie en laboratoire."), not a negation. Do not also add it as a new note.
- If an existing note is wrong and the customer gives NO replacement fact (e.g. "non, je ne suis pas en formation"), put its note_number in "deletions" and nothing in "corrections". A note must NEVER state what the person is not ("Marine n'est pas en formation" is forbidden).
- pending: the UPDATED list of activities or tastes the customer mentioned (in this exchange or in "Still to explore") whose specific preference is NOT known yet, each as a short label in %(lang)s saying what to ask, e.g. "restaurant : type de cuisine préféré", "PlayStation : jeux préférés", "télé : séries ou films préférés", "randonnée : où". Remove an item once the answer gives the preference (or the customer clearly has none).
- Nothing useful (e.g. "oui", "je ne sais pas", a confirmation already noted) → empty lists. Never invent."""

_LANG = {"fr": "French", "en": "English", "es": "Spanish", "de": "German", "ar": "Arabic", "ru": "Russian",
         "nl": "Dutch"}

_client: AsyncOpenAI | None = None

# Une note ne dit jamais ce que la personne n'est pas : une « correction » négative = suppression.
_NEGATION = re.compile(r"\b(n'|ne|pas|plus|jamais|not|no longer|never)\b", re.IGNORECASE)


# Infos déjà affichées dans la carte profil : jamais dans les notes (le modèle y mettait l'âge).
_PROFILE_INFO = re.compile(r"\b\d+\s*ans\b|\bans?\b.*\b(âge|age)\b|\b(âgée?|age[ds]?|years? old|enceinte|allergi)", re.IGNORECASE)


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
                  pending: list[str] | None = None) -> dict:
    global _client
    _client = _client or AsyncOpenAI()
    existing = "\n".join(f"{i}. {n}" for i, n in enumerate(notes, 1)) or "(none)"
    system = _SYSTEM % {"topics": ", ".join(TOPICS), "step": step, "lang": _LANG.get(lang, "French"), "name": name}
    try:
        resp = await _client.chat.completions.create(
            model=MODEL,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": f"Existing notes:\n{existing}\n\nStill to explore: {'; '.join(pending or []) or '(none)'}\n\nSpecialist: {question}\nCustomer: {answer}"},
            ],
        )
        data = json.loads(resp.choices[0].message.content or "{}")
    except Exception as e:  # une note manquée ne doit jamais casser la conversation
        logger.warning(f"[FREE] extraction des notes échouée : {e}")
        return {"notes": [], "corrections": [], "deletions": [], "pending": list(pending or [])}
    notes_out = [n for n in data.get("notes", []) if isinstance(n, dict) and n.get("topic") in TOPICS
                 and str(n.get("note", "")).strip()]
    corrections = [c for c in data.get("corrections", []) if isinstance(c, dict)
                   and isinstance(c.get("note_number"), int) and str(c.get("note", "")).strip()]
    deletions = [d for d in data.get("deletions", []) if isinstance(d, int)]
    out = clean(notes_out, corrections, deletions)
    out["pending"] = [str(p).strip() for p in data.get("pending", []) if str(p).strip()][:6]
    return out
