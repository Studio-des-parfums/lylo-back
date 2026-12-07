from typing import Any, Literal

from pydantic import BaseModel, Field
from app.core.brands import DEFAULT_BRAND, BrandSlug

from app.core.languages import SupportedLanguage


class StartSessionRequest(BaseModel):
    language: SupportedLanguage = "fr"
    voice_gender: Literal["female", "male"] = "female"
    question_count: int = Field(default=1, ge=1, le=12)
    mode: Literal["guided", "discovery", "free", "reception"] = "guided"
    input_mode: Literal["voice", "click"] = "voice"
    brand: BrandSlug = DEFAULT_BRAND
    email: str | None = None
    owner_email: str | None = None
    avatar: bool = True
    # Capacité du client : accompagner physiquement le visiteur jusqu'à ce lieu en fin de
    # parcours (ex. tablette d'un robot). Absent = l'agent ne propose jamais l'accompagnement.
    guide_destination: str | None = Field(default=None, max_length=100)


class StartSessionResponse(BaseModel):
    session_id: str
    room_name: str
    token: str
    livekit_url: str
    identity: str


class SaveAnswerRequest(BaseModel):
    question_id: int
    question_text: str
    top_2: list[str]
    bottom_2: list[str]


class SavePortraitRequest(BaseModel):
    portrait: str = Field(min_length=1, max_length=5000)


class SaveProfileRequest(BaseModel):
    field: Literal["first_name", "last_name", "email", "phone", "gender", "age", "has_disliked_notes", "disliked_notes", "has_allergies", "allergies", "perfume_name"]
    value: str


class GenerateFormulasRequest(BaseModel):
    formula_type: Literal["frais", "mix", "puissant"] | None = None


class SelectFormulaRequest(BaseModel):
    formula_index: int  # 0 ou 1


class ChangeFormulaTypeRequest(BaseModel):
    formula_type: Literal["frais", "mix", "puissant"]


class ReplaceNoteRequest(BaseModel):
    note_type: Literal["top", "heart", "base"]
    old_note: str
    new_note: str


class SendMailRequest(BaseModel):
    to: str


class BatchAnswerItem(BaseModel):
    question_id: int
    question_text: str
    top_2: list[str]
    bottom_2: list[str] = []
    # Libellés du questionnaire (answer_format) : « Vos préférés », « Ce qui vous représente le plus »…
    positive_label: str | None = None
    negative_label: str | None = None


class BatchGenerateRequest(BaseModel):
    language: SupportedLanguage = "fr"
    brand: BrandSlug = DEFAULT_BRAND
    gender: str
    age: str
    has_disliked_notes: Literal["oui", "non"] = "non"
    disliked_notes: str | None = None
    has_allergies: Literal["oui", "non"] = "non"
    allergies: str | None = None
    answers: list[BatchAnswerItem]
    formula_type: Literal["frais", "mix", "puissant"] | None = None
    perfume_name: str | None = None


class SendFormulaMailRequest(BaseModel):
    email: str
    language: SupportedLanguage = "fr"
    formula: dict


class SendFormulaByReferenceRequest(BaseModel):
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    company: str | None = None
    job_title: str | None = None


class SaveFormulaRequest(BaseModel):
    formula: dict
    customer_name: str | None = None
    customer_email: str | None = None
    participant_id: int | None = None
    # Mode duo : couleur choisie par la personne (chaque participant enregistre sa formule
    # individuellement, depuis son propre écran final).
    participant_color: str | None = None
    language: SupportedLanguage = "fr"
    input_mode: str = "quiz"


class StartMoodboardsRequest(BaseModel):
    formulas: list[dict]
    language: SupportedLanguage = "fr"


class ReplaceNoteStatelessRequest(BaseModel):
    formula: dict
    note_type: Literal["top", "heart", "base"]
    old_note: str
    new_note: str
    language: SupportedLanguage = "fr"
    # Référence déjà sauvegardée en base pour cette formule (si l'utilisateur a déjà
    # choisi une carte) — permet de répercuter la note modifiée sur l'enregistrement
    # existant plutôt que de le laisser périmé.
    reference: str | None = None
    # Mode vocal : session LiveKit en cours — la formule sélectionnée côté session est aussi
    # mise à jour, pour que l'agent voie la note remplacée au clic.
    session_id: str | None = None
    # Marque : choisit le coffret de notes (descriptions, booster recalculé)
    brand: BrandSlug | None = None


class SimilarPerfumesRequest(BaseModel):
    formula: dict
    language: SupportedLanguage = "fr"


class MultiParticipant(BaseModel):
    color: str
    gender: str
    age: str
    has_disliked_notes: Literal["oui", "non"] = "non"
    disliked_notes: str | None = None
    has_allergies: Literal["oui", "non"] = "non"
    allergies: str | None = None
    pregnant: bool = False
    answers: list[BatchAnswerItem]
    formula_type: Literal["frais", "mix", "puissant"] | None = None
    perfume_name: str | None = None


class MultiGenerateRequest(BaseModel):
    language: SupportedLanguage = "fr"
    brand: BrandSlug = DEFAULT_BRAND
    participants: list[MultiParticipant]


class MultiFormulaSelection(BaseModel):
    color: str
    formula: dict
    customer_name: str | None = None
    customer_email: str | None = None
    participant_id: int | None = None


class SaveMultiFormulaRequest(BaseModel):
    language: SupportedLanguage = "fr"
    input_mode: str = "quiz"
    selections: list[MultiFormulaSelection]


class PrintMultiFormulaRequest(BaseModel):
    location: str
    formulas: list[dict]
