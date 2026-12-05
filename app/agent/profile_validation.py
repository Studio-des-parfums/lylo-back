"""Validation des réponses du profil (étapes obligatoires, pilotées par le code).

Prénom, genre, âge, grossesse, notes détestées et allergies sont OBLIGATOIRES : le genre
et l'âge changent complètement la recommandation, les autres sont des questions de
sécurité. Le LLM ne peut enregistrer qu'une valeur valide pour l'étape en cours — sinon
l'outil refuse et l'agent doit reposer la question, jamais passer à la suite.
"""
import re
import unicodedata

from app.agent.state import AgentPhase

# Champ attendu à chaque étape du profil
EXPECTED_FIELD = {
    AgentPhase.GREET: "first_name",
    AgentPhase.GET_GENDER: "gender",
    AgentPhase.GET_AGE: "age",
    AgentPhase.GET_PREGNANT: "pregnant",
    AgentPhase.GET_DISLIKES: "has_disliked_notes",
    AgentPhase.GET_DISLIKE_DETAIL: "disliked_notes",
    AgentPhase.GET_ALLERGIES: "has_allergies",
    AgentPhase.GET_ALLERGY_DETAIL: "allergies",
}

# Champs acceptés par save_user_profile en mode Libre (ordre libre)
FREE_CHAT_FIELDS = {"first_name", "gender", "age", "pregnant", "has_disliked_notes", "disliked_notes",
                    "has_allergies", "allergies"}

_MASCULINE = {"masculin", "homme", "male", "man", "masculine", "m", "hombre", "masculino", "mann", "mannlich",
              "мужской", "мужчина", "ذكر", "رجل", "مذكر"}
_FEMININE = {"feminin", "femme", "female", "woman", "feminine", "f", "mujer", "femenino", "femenina", "frau",
             "weiblich", "женский", "женщина", "أنثى", "امرأة", "مؤنث"}
_YES = {"oui", "yes", "si", "ja", "да", "نعم"}
_NO = {"non", "no", "nein", "нет", "لا"}

_GENDER_REFUSAL = (
    "[rejected] Gender is REQUIRED and must be masculine or feminine: the perfume recommendation (notes, "
    "formula) is completely different depending on it. Nothing was recorded. Do NOT move on to another step. "
    "Kindly explain this in one sentence, in the user's language, and ask again whether you should base the "
    "formula on a masculine or a feminine profile."
)


def _norm(value: str) -> str:
    v = unicodedata.normalize("NFD", str(value))
    return "".join(c for c in v if unicodedata.category(c) != "Mn").lower().strip(" .!?,;")


def _required(what: str) -> str:
    return (f"[rejected] {what} Nothing was recorded. This step is REQUIRED: do NOT move on. "
            "Briefly ask the same question again, in the user's language.")


def _yes_no(value: str) -> str | None:
    words = set(re.findall(r"\w+", _norm(value)))
    if words & _YES and not words & _NO:
        return "oui"
    if words & _NO and not words & _YES:
        return "non"
    return None


def validate(field: str, value: str) -> tuple[str | None, str | None]:
    """(valeur normalisée, None) si valide, sinon (None, message de refus pour le LLM)."""
    raw = str(value or "").strip()
    if field == "first_name":
        if not raw or len(raw) > 40 or len(raw.split()) > 3:
            return None, _required("This does not look like a first name.")
        return raw, None
    if field == "gender":
        words = set(re.findall(r"\w+", _norm(raw)))
        is_m, is_f = bool(words & _MASCULINE), bool(words & _FEMININE)
        if is_m == is_f:  # ni l'un ni l'autre, ou les deux
            return None, _GENDER_REFUSAL
        return ("masculin" if is_m else "féminin"), None
    if field == "age":
        m = re.search(r"\d+", raw)
        if not m or not 12 <= int(m.group()) <= 120:
            return None, _required("The age must be a number between 12 and 120.")
        return m.group(), None
    if field in ("pregnant", "has_disliked_notes", "has_allergies"):
        yn = _yes_no(raw)
        if yn is None:
            return None, _required("The answer must be yes or no.")
        return yn, None
    if field in ("disliked_notes", "allergies"):
        if not raw:
            return None, _required("The details are missing.")
        return raw, None
    return raw, None


_FEMININE_VALUE = "féminin"


def missing_required_fields(profile: dict) -> list[str]:
    """Champs obligatoires encore absents du profil (mode Libre : ordre libre, mais rien ne
    doit manquer avant de générer). La grossesse ne concerne que les profils féminins ; le
    détail des notes détestées / allergies n'est requis que si la réponse est « oui »."""
    missing = [f for f in ("first_name", "gender", "age") if f not in profile]
    if profile.get("gender") == _FEMININE_VALUE and "pregnant" not in profile:
        missing.append("pregnant")
    for flag, detail in (("has_disliked_notes", "disliked_notes"), ("has_allergies", "allergies")):
        if flag not in profile:
            missing.append(flag)
        elif profile[flag] == "oui" and detail not in profile:
            missing.append(detail)
    return missing


# Radicaux de nombres (dizaines et « teens ») dans les langues de l'agent : l'âge peut être dicté en lettres.
_NUMBER_WORDS = re.compile(
    r"vingt|trente|quarante|cinquante|soixante|dix|onze|douze|treize|quatorze|quinze|seize"
    r"|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|teen|eleven|twelve"
    r"|veinte|treinta|cuarenta|cincuenta|sesenta|setenta|ochenta|noventa|once|doce|trece|catorce|quince"
    r"|zwanzig|dreißig|dreissig|vierzig|fünfzig|funfzig|sechzig|siebzig|achtzig|neunzig|zehn|elf|zwölf|zwolf"
    r"|двадцат|тридцат|сорок|пятьдесят|шестьдесят|семьдесят|восемьдесят|девяносто|десят|надцат"
    r"|عشر|عشرين|ثلاثين|أربعين|اربعين|خمسين|ستين|سبعين|ثمانين|تسعين"
)


def age_was_stated(value: str, user_text: str) -> bool:
    """Garde-fou anti-invention : l'âge enregistré doit venir de ce que l'utilisateur a dit
    (chiffres, ou nombre dicté en lettres). Le LLM déduisait parfois un âge jamais énoncé."""
    m = re.search(r"\d+", str(value))
    if m and m.group() in re.findall(r"\d+", user_text):
        return True
    return bool(_NUMBER_WORDS.search(_norm(user_text)) or _NUMBER_WORDS.search(user_text.lower()))


def free_chat_progress(profile: dict, covered: set, notes_count: int, done: bool = False) -> int:
    """Pourcentage affiché au client : 40 % champs obligatoires, 60 % matière recueillie
    (sujets requis couverts + nombre de notes) ; 100 % une fois le portrait enregistré."""
    from app.agent.free_chat_topics import topics_progress
    if done:
        return 100
    missing = len(missing_required_fields(profile))
    filled = sum(1 for f in FREE_CHAT_FIELDS if f in profile)
    required = filled / (filled + missing) if filled + missing else 0
    return min(99, round(40 * required + 60 * topics_progress(profile, covered, notes_count)))


# Intensité (frais / mix / puissant) : seule une réponse explicite compte. « Je veux qu'on se
# retourne sur mon passage » n'est pas un choix : l'IA doit conseiller, puis faire confirmer.
_INTENSITY_WORDS = {
    "frais": r"leger|legere|frais|fraiche|light|fresh|ligero|fresco|leicht|frisch|легк|свеж|خفيف|منعش",
    "mix": r"mix|mixte|melange|entre les deux|les deux|mezcla|mischung|beides|микс|смесь|مزيج",
    "puissant": r"intense|intenso|intensiv|puissant|fort|strong|powerful|potente|stark|интенсив|насыщен|قوي|مكثف",
}
_AGREE = re.compile(r"\b(oui|ouais|d'accord|ok|okay|va pour|allons-y|parfait|yes|si|ja|да|نعم)\b")


def _types_in(text: str) -> set[str]:
    t = _norm(text)
    return {k for k, pat in _INTENSITY_WORDS.items() if re.search(rf"\b({pat})", t)}


def intensity_choice(user_text: str, agent_text: str = "") -> str | None:
    """Le type choisi par l'utilisateur, ou None s'il n'a pas clairement dit léger, mix ou intense.
    Accepte aussi « oui » quand la dernière réplique de l'IA ne conseillait qu'un seul type."""
    said = _types_in(user_text)
    if len(said) == 1:
        return said.pop()
    if not said and _AGREE.search(_norm(user_text)):
        advised = _types_in(agent_text)
        if len(advised) == 1:
            return advised.pop()
    return None
