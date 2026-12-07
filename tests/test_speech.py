from app.agent.speech import resolve_gender_forms


def test_feminine_forms():
    assert resolve_gender_forms("En calma, solo/a", True) == "En calma, sola"
    assert resolve_gender_forms("Rodeado/a de tus seres queridos", True) == "Rodeada de tus seres queridos"
    assert resolve_gender_forms("todos/as", True) == "todas"
    assert resolve_gender_forms("seul(e) au calme", True) == "seule au calme"


def test_masculine_or_unknown_forms():
    assert resolve_gender_forms("En calma, solo/a", False) == "En calma, solo"
    assert resolve_gender_forms("seul(e)", False) == "seul"


def test_non_gender_slashes_untouched():
    assert resolve_gender_forms("et/ou 50 km/h", True) == "et/ou 50 km/h"


def test_first_question_only_drops_extra_questions():
    import asyncio
    from app.agent.speech import first_question_only

    async def run(chunks):
        async def gen():
            for c in chunks:
                yield c
        return "".join([c async for c in first_question_only(gen())])

    assert asyncio.run(run(["Dites-moi, quels endroits vous inspirent", " le plus ?", " Plutôt mer", " ou montagne ?"])) \
        == "Dites-moi, quels endroits vous inspirent le plus ?"
    assert asyncio.run(run(["Pas de question."])) == "Pas de question."
    assert asyncio.run(run(["ما اسمك؟ وكم عمرك؟"])) == "ما اسمك؟"


def test_foreign_notes_detects_note_not_in_formulas():
    from app.agent.speech import foreign_notes
    vocab = {"Santal", "Vanille", "Bergamote", "Fève tonka"}
    allowed = {"Santal", "Vanille"}
    assert foreign_notes("Je vous propose du santal et de la vanille.", allowed, vocab) == set()
    assert foreign_notes("Et une touche de bergamote.", allowed, vocab) == {"Bergamote"}
    assert foreign_notes("Avec de la feve tonka.", allowed, vocab) == {"Fève tonka"}


def test_drop_foreign_note_sentences_keeps_other_sentences():
    import asyncio
    from app.agent.speech import drop_foreign_note_sentences

    async def gen():
        for c in ["Vous aimez le calme, donc du san", "tal. Et un peu de bergamote. ", "Laquelle préférez-vous ?"]:
            yield c

    async def run():
        return "".join([c async for c in drop_foreign_note_sentences(gen(), {"Santal"}, {"Santal", "Bergamote"})])
    assert asyncio.run(run()) == "Vous aimez le calme, donc du santal. Laquelle préférez-vous ?"


def test_asks_perfume_name_detects_reask():
    from app.agent.speech import asks_perfume_name
    assert asks_perfume_name("Inscrivez votre nom préféré à l'écran, et on passe à la création.")
    assert asks_perfume_name("Dites-moi dès que le nom est écrit à l'écran !")
    assert not asks_perfume_name("Vous avez choisi le nom Haribo, et j'adore.")
    assert not asks_perfume_name("Hahaha, quel nom original ! Je crée vos formules maintenant.")
    assert not asks_perfume_name("La première, Icon, est boisée et chaude.")


def test_foreign_notes_accepts_part_of_an_allowed_name():
    from app.agent.speech import foreign_notes
    assert foreign_notes("la fraîcheur du bambou", {"Feuille de bambou"}, {"Bambou", "Feuille de bambou"}) == set()
