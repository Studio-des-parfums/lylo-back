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

# Chaque étape de discussion a une file de sous-sujets, tenue par le code : une étape est finie
# quand sa file est vide (compteur open_<étape> ; absent = pas commencée). Les étapes ne dépendent
# plus du nombre de notes, que la fusion des doublons faisait baisser (étape « parfum » bloquée).
def open_key(step_key: str) -> str:
    return f"open_{step_key}"


def _is_counter(key: str) -> bool:
    return key == NAME_CONFIRMED or key.startswith("open_")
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
MIN_NOTES = 5  # notes minimum (hors confirmation du prénom) avant de pouvoir conclure


def notes_total(notes_by_topic: dict[str, int]) -> int:
    return sum(n for t, n in notes_by_topic.items() if not _is_counter(t))


def _age(profile: dict) -> int | None:
    try:
        return int(str(profile.get("age", "")).strip())
    except ValueError:
        return None


def step_done(step: Step, profile: dict, notes_by_topic: dict[str, int]) -> bool:
    if step.key == "deepen":
        return notes_total(notes_by_topic) >= MIN_NOTES
    if step.topic == NAME_CONFIRMED:
        return notes_by_topic.get(NAME_CONFIRMED, 0) >= 1
    if step.topic:
        return notes_by_topic.get(open_key(step.key), 1) == 0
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
    done = sum(1 for s in talk if step_done(s, profile, notes_by_topic)) / len(talk)
    return 0.5 * done + 0.5 * min(notes_total(notes_by_topic), MIN_NOTES) / MIN_NOTES


def initial_subjects(step_key: str, profile: dict, activities: list[str] | None = None) -> list[str]:
    """Sous-sujets d'une étape au moment où elle commence."""
    if step_key == "perfume":
        return ["parfum : le parfum porté en ce moment (nom et marque), ou aucun",
                "parfum : la famille olfactive qu'il/elle aime, et rester dedans ou changer",
                "parfum : un parfum porté par quelqu'un de l'entourage qu'il/elle aime"]
    if step_key == "life":
        return [life_first_subject(profile)]
    if step_key == "leisure":
        return ["loisirs : ce qu'il/elle aime faire de son temps libre"] + list(activities or [])
    if step_key == "travel":
        return ["voyages : où il/elle part en vacances d'habitude (ou rêve d'aller)",
                "voyages : ce qu'il/elle aime faire en vacances"]
    if step_key == "season":
        return ["saison : la saison en cours et les fêtes qui approchent (ses projets)"]
    return []


def life_first_subject(profile: dict) -> str:
    age = _age(profile)
    if age is not None and age <= STUDENT_MAX_AGE:
        return "école : comment ça se passe, ce qu'il/elle préfère à l'école"
    return "vie : ce que la personne fait dans la vie (études, travail ou autre), question ouverte"


def life_followups(profile: dict, occupation: str | None, job_known: bool) -> list[str] | None:
    """Sous-étapes après la 1re réponse ; None si l'occupation n'est pas encore claire."""
    if occupation == "work":
        out = [] if job_known else ["travail : quel métier exactement"]
        return out + ["travail : ce qu'il/elle fait concrètement dans son métier, au quotidien",
                      "travail : s'il/elle aime son métier, et pourquoi"]
    if occupation == "study":
        return ["études : ce qu'il/elle étudie", "études : s'il/elle aime ses études, et pourquoi"]
    if occupation == "school":
        return ["école : s'il/elle aime l'école, ce qu'il/elle y préfère, et pourquoi"]
    if occupation in ("retired", "none"):
        return ["quotidien : comment il/elle occupe ses journées, et s'il/elle aime ce rythme"]
    return None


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
