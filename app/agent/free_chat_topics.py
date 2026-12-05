"""Mode Libre : déroulé en étapes ordonnées, et contexte de saison.

La discussion suit des étapes dans un ordre fixe (identité → parfum → ce que fait la personne →
temps libre → saison/fêtes → préférences et sécurité). Le prompt ne montre à l'IA que l'étape
en cours et la suivante, pour qu'elle enchaîne en rebondissant sur la réponse précédente au lieu
de sauter d'un sujet à l'autre. Une étape de discussion est terminée quand l'IA a pris assez de
notes sur son sujet (note_insight) ; une étape de profil quand les champs sont enregistrés.
finish_conversation est refusé tant qu'une étape reste ouverte.
"""
from dataclasses import dataclass
from datetime import date

from app.agent.profile_validation import missing_required_fields

# Sujets acceptés par note_insight (« other » : info utile hors étape, ex. « aime la vanille »)
TOPICS: dict[str, str] = {
    "perfume": "their current perfume (or none) and what they think of it, what they expect from a new one",
    "life": "what they do in life: school, work (which job, do they like it), retired, other",
    "leisure": "their free time and daily life: what they enjoy doing, hobbies, passions",
    "travel": "how often they go on holiday and where they have been (sun, sea, mountains, cities…)",
    "season": "the current season and upcoming holidays: their plans, traditions, favourite moments",
    "other": "any other useful taste or detail (a smell they love, a place, a memory, their style…)",
}

NAME_CONFIRMED = "name_confirmed"  # pseudo-sujet posé par confirm_first_name, pas par note_insight
PENDING = "pending"  # nombre d'activités citées dont on ne connaît pas encore la préférence
STUDENT_MAX_AGE = 15  # en dessous de 16 ans : on parle d'école, jamais de travail
RETIRED_MIN_AGE = 65


@dataclass(frozen=True)
class Step:
    key: str
    topic: str | None = None    # étape de discussion : sujet des notes
    min_notes: int = 0
    fields: tuple[str, ...] = ()  # étape de profil : champs à enregistrer


STEPS: tuple[Step, ...] = (
    # Prénom affiché à l'écran et validé par la personne (outil confirm_first_name)
    Step("name", topic=NAME_CONFIRMED, min_notes=1),
    Step("identity", fields=("age", "gender")),
    Step("perfume", topic="perfume", min_notes=2),
    Step("life", topic="life", min_notes=1),
    Step("leisure", topic="leisure", min_notes=1),
    Step("travel", topic="travel", min_notes=1),
    Step("season", topic="season", min_notes=1),
    # Moins de MIN_NOTES notes au total : on approfondit avant de passer aux questions de sécurité
    Step("deepen"),
    Step("preferences", fields=("pregnant", "has_disliked_notes", "disliked_notes", "has_allergies", "allergies")),
)
MIN_NOTES = 10  # notes minimum (hors confirmation du prénom) avant de pouvoir conclure


def notes_total(notes_by_topic: dict[str, int]) -> int:
    return sum(n for t, n in notes_by_topic.items() if t not in (NAME_CONFIRMED, PENDING))


def _age(profile: dict) -> int | None:
    try:
        return int(str(profile.get("age", "")).strip())
    except ValueError:
        return None


def step_done(step: Step, profile: dict, notes_by_topic: dict[str, int]) -> bool:
    if step.key == "deepen":
        return notes_total(notes_by_topic) >= MIN_NOTES
    if step.topic == "leisure" and notes_by_topic.get(PENDING, 0):
        return False  # une activité citée n'a pas encore été creusée
    if step.topic:
        return notes_by_topic.get(step.topic, 0) >= step.min_notes
    missing = set(missing_required_fields(profile))
    return not missing.intersection(step.fields)


def current_step(profile: dict, notes_by_topic: dict[str, int]) -> Step | None:
    """Première étape non terminée, dans l'ordre ; None quand tout est fait."""
    for step in STEPS:
        if not step_done(step, profile, notes_by_topic):
            return step
    return None


def next_step(step: Step) -> Step | None:
    i = STEPS.index(step)
    return STEPS[i + 1] if i + 1 < len(STEPS) else None


def missing_steps(profile: dict, notes_by_topic: dict[str, int]) -> list[str]:
    return [s.key for s in STEPS if not step_done(s, profile, notes_by_topic)]


def topics_progress(profile: dict, notes_by_topic: dict[str, int], notes_count: int = 0) -> float:
    """0..1 : moitié étapes de discussion terminées, moitié nombre de notes (sur MIN_NOTES)."""
    talk = [s for s in STEPS if s.topic]
    done = sum(1 for s in talk if notes_by_topic.get(s.topic, 0) >= s.min_notes) / len(talk)
    return 0.5 * done + 0.5 * min(notes_total(notes_by_topic), MIN_NOTES) / MIN_NOTES


def life_guidance(profile: dict) -> str:
    """Comment aborder « ce que fait la personne dans la vie » selon l'âge."""
    age = _age(profile)
    if age is not None and age <= STUDENT_MAX_AGE:
        return ("They are a child/teenager: talk about school (how it goes, what they like there). NEVER mention work "
                "or a job.")
    if age is not None and age >= RETIRED_MIN_AGE:
        return ("Ask openly what fills their days now (they may be retired, or not: do not assume). If they worked, "
                "you may ask what they did.")
    return ("Ask ONE open question about what they do in life, without assuming anything, e.g. \"Et dans la vie, "
            "qu'est-ce que vous faites ?\" (they may study, work, or neither). Then bounce on the answer: if they "
            "work → which job, do they like it, do they still have time for themselves; if they study → what they "
            "study, do they like it; if neither → what they like to do day to day.")


_SEASON_HINTS = {
    1: "winter; New Year just passed, winter sales, possibly ski holidays",
    2: "winter; Valentine's Day, winter/ski holidays",
    3: "early spring; the days get longer",
    4: "spring; Easter, spring holidays",
    5: "late spring; Mother's Day, long weekends",
    6: "start of summer; summer holidays are coming, Fête de la musique, end of the school year",
    7: "summer; summer holidays",
    8: "summer; summer holidays",
    9: "early autumn; back to school/work after the summer",
    10: "autumn; Halloween, autumn holidays",
    11: "late autumn; the end-of-year holidays are approaching",
    12: "start of winter; Christmas and New Year's Eve are coming",
}


def season_context(today: date | None = None) -> str:
    today = today or date.today()
    return f"Today is {today.isoformat()} ({_SEASON_HINTS[today.month]})."
