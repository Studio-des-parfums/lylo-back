"""Adaptation du texte avant synthèse vocale.

Les libellés de choix contiennent des formes inclusives (« solo/a », « Rodeado/a »,
« seul(e) ») que le TTS lit littéralement. On les remplace par la forme qui correspond au
genre de l'utilisateur (masculin par défaut si inconnu).
"""
import re

_GENDER_FORM = re.compile(r"\b(\w+)(?:/(\w{1,2})\b|\((\w{1,2})\))")
_GENDER_SUFFIXES = {"a", "e", "as", "es"}
_FEMININE = {"féminin", "feminin", "female", "f", "femenino", "femenina", "weiblich", "женский", "أنثى"}


def is_feminine(gender: str | None) -> bool:
    return (gender or "").strip().lower() in _FEMININE


def _gendered(match: re.Match, feminine: bool) -> str:
    word, suffix = match.group(1), match.group(2) or match.group(3)
    if suffix.lower() not in _GENDER_SUFFIXES:
        return match.group(0)  # « et/ou », « km/h »… : inchangé
    if not feminine:
        return word
    # solo/a → sola, todos/as → todas ; seul(e) → seule, prêt/e → prête
    if len(suffix) == 1 and word[-1].lower() in "aeiou" and word[-1].lower() != suffix.lower():
        return word[:-1] + suffix
    if len(suffix) == 2 and word[-2:].lower() in ("os", "es") and word[-2:].lower() != suffix.lower():
        return word[:-2] + suffix
    return word + suffix


def resolve_gender_forms(text: str, feminine: bool) -> str:
    return _GENDER_FORM.sub(lambda m: _gendered(m, feminine), text)


_QUESTION_MARKS = ("?", "؟")


async def first_question_only(text):
    """Garde-fou « une seule question par réplique » (mode Libre) : laisse passer le texte
    jusqu'au premier point d'interrogation inclus, puis ignore la suite. Le prompt seul ne
    suffisait pas (le LLM enchaînait « …vous inspirent ? Plutôt mer ou montagne ? »)."""
    done = False
    async for chunk in text:
        if done:
            continue  # on consomme le flux sans rien émettre
        cut = min((i for i in (chunk.find(q) for q in _QUESTION_MARKS) if i >= 0), default=-1)
        if cut >= 0:
            done = True
            yield chunk[:cut + 1]
        else:
            yield chunk


# ─── Garde-fou présentation des formules ───────────────────────────────
# Rose justifie ses choix (« c'est pour ça que je vous propose du santal ») : une note du
# catalogue citée mais absente des formules affichées serait un mensonge au client. La phrase
# fautive est retirée avant d'être dite et affichée.
import unicodedata

_SENTENCE_END = re.compile(r"(?<=[.!?…؟])\s+")


def _fold(text: str) -> str:
    t = unicodedata.normalize("NFD", text)
    return "".join(c for c in t if unicodedata.category(c) != "Mn").lower()


def foreign_notes(sentence: str, allowed: set[str], vocabulary: set[str]) -> set[str]:
    """Notes du catalogue citées dans la phrase mais absentes des formules."""
    s = _fold(sentence)
    allowed_f = {_fold(a) for a in allowed}
    # « Bambou » n'est pas étranger si la formule contient « Feuille de bambou »
    return {v for v in vocabulary
            if not any(_fold(v) in a for a in allowed_f) and re.search(rf"\b{re.escape(_fold(v))}\b", s)}


async def drop_foreign_note_sentences(text, allowed: set[str], vocabulary: set[str], on_drop=None):
    """Émet le texte phrase par phrase, sans les phrases qui citent une note hors formules."""
    buf = ""

    def check(sentence: str) -> str:
        bad = foreign_notes(sentence, allowed, vocabulary)
        if bad:
            if on_drop:
                on_drop(sentence, bad)
            return ""
        return sentence

    async for chunk in text:
        buf += chunk
        parts = _SENTENCE_END.split(buf)
        for sentence in parts[:-1]:
            if out := check(sentence):
                yield out + " "
        buf = parts[-1]
    if buf and (out := check(buf)):
        yield out


# Nom du parfum déjà reçu : jamais de phrase qui le redemande (« Inscrivez votre nom à l'écran »)
_ASK_NAME = re.compile(r"(écri|ecri|inscri|tape|tapez|saisi|donnez|choisi)\w*[^.!?]*\bnom\b|\bnom\b[^.!?]*(écran|ecran|dites-moi)",
                       re.IGNORECASE)


def asks_perfume_name(sentence: str) -> bool:
    return bool(_ASK_NAME.search(sentence))


async def drop_sentences(text, should_drop, on_drop=None):
    """Émet le texte phrase par phrase, sans les phrases pour lesquelles should_drop est vrai."""
    buf = ""
    async for chunk in text:
        buf += chunk
        parts = _SENTENCE_END.split(buf)
        for sentence in parts[:-1]:
            if should_drop(sentence):
                if on_drop:
                    on_drop(sentence)
            else:
                yield sentence + " "
        buf = parts[-1]
    if buf:
        if should_drop(buf):
            if on_drop:
                on_drop(buf)
        else:
            yield buf
