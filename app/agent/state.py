"""Machine à états de l'agent vocal."""
from dataclasses import dataclass, field
from enum import Enum, auto


class AgentPhase(Enum):
    # Phase 1 — Profil
    GREET = auto()
    GET_GENDER = auto()
    GET_AGE = auto()
    GET_PREGNANT = auto()
    GET_DISLIKES = auto()
    GET_DISLIKE_DETAIL = auto()
    GET_ALLERGIES = auto()
    GET_ALLERGY_DETAIL = auto()
    # Phase 2 — Questionnaire
    # Enchaînement selon le format de réponse : voir app/agent/questionnaire_flow.py
    Q_FAVORITES = auto()          # choix « le plus » (favoris / me représente le plus)
    Q_JUSTIFY_POSITIVE = auto()   # justification de current_top_2[justify_index]
    Q_LEAST = auto()              # choix « le moins »
    Q_JUSTIFY_NEGATIVE = auto()   # justification de current_bottom_2[justify_index]
    Q_CONFIRM = auto()
    # Mode « Libre » : discussion libre qui remplace GET_GENDER … Q_CONFIRM
    FREE_CHAT = auto()
    # Phase 3 — Formules
    INTENSITY = auto()
    PERFUME_NAME = auto()
    PRESENT_FORMULAS = auto()
    # Phase 4 — Personnalisation / Découverte
    CUSTOMIZATION = auto()
    # Accompagnement physique jusqu'au lieu annoncé par le client (voir prompts/guide.py)
    GUIDING = auto()
    # Phase 5 — Fin
    STANDBY = auto()


@dataclass
class SessionState:
    phase: AgentPhase = AgentPhase.GREET
    current_question_index: int = 0
    current_top_2: list = field(default_factory=list)
    current_bottom_2: list = field(default_factory=list)
    justify_index: int = 0  # choix en cours de justification (Q_JUSTIFY_*)
    profile: dict = field(default_factory=dict)
    answers_saved: int = 0
    # Réponses enregistrées (guidé/découverte) : servent à justifier les notes à la présentation
    answers_log: list = field(default_factory=list)
    # Mode Libre : tours utilisateur dans FREE_CHAT et portrait enregistré (remplace le questionnaire)
    free_chat_turns: int = 0
    portrait_saved: bool = False
    free_notes: list = field(default_factory=list)
    free_note_topics: list = field(default_factory=list)  # sujet de chaque note (même index)
    free_topics: dict = field(default_factory=dict)  # sujet → nombre de notes (note_insight)
    free_portrait: str = ""
    free_pending: list = field(default_factory=list)  # activités citées à creuser (extracteur)
    free_queues: dict = field(default_factory=dict)  # étape → sous-sujets restants (file tenue par le code)
    free_done_subjects: set = field(default_factory=set)
    free_subject_step: str | None = None
    free_occupation: str | None = None
    free_job_known: bool = False
    free_life_followups: bool = False  # sous-étapes « vie » construites après la 1re réponse
    free_subject: str | None = None  # sous-étape posée à cette réplique (retirée à la réponse)
    free_progress_max: int = 0
    free_implications: list = field(default_factory=list)  # « note → piste olfactive »
    formula_type: str | None = None
    perfume_name: str | None = None
    selected_formula_index: int | None = None
    # Accompagnement : None (pas encore) | "moving" | "arrived" | "failed"
    guide_status: str | None = None
    guide_error: str | None = None
