"""Mode Libre : champs obligatoires, portrait, résumé pour les formules."""
from app.agent.profile_validation import missing_required_fields
from app.services.answers_summary import summarize_answers


def test_everything_missing_at_start():
    assert missing_required_fields({}) == [
        "first_name", "gender", "age", "has_disliked_notes", "has_allergies",
    ]


def test_pregnancy_only_for_feminine_profiles():
    base = {"first_name": "Camille", "age": "34", "has_disliked_notes": "non", "has_allergies": "non"}
    assert missing_required_fields({**base, "gender": "féminin"}) == ["pregnant"]
    assert missing_required_fields({**base, "gender": "masculin"}) == []


def test_details_required_only_when_answer_is_yes():
    profile = {"first_name": "Léo", "gender": "masculin", "age": "40",
               "has_disliked_notes": "oui", "has_allergies": "oui"}
    assert missing_required_fields(profile) == ["disliked_notes", "allergies"]
    profile.update(disliked_notes="rose", allergies="musc")
    assert missing_required_fields(profile) == []


def test_portrait_is_summarized_for_formulas():
    out = summarize_answers({"free_chat": {"portrait": "Architecte discrète, amoureuse de la montagne."}})
    assert "Architecte discrète" in out


def test_age_must_have_been_stated():
    from app.agent.profile_validation import age_was_stated
    assert age_was_stated("34", "j'ai 34 ans")
    assert age_was_stated("34", "trente-quatre ans")
    assert age_was_stated("12", "douze")
    assert not age_was_stated("34", "Féminin.")
    assert not age_was_stated("34", "Terre d'Hermès")


def test_free_chat_progress():
    from app.agent.profile_validation import free_chat_progress
    assert free_chat_progress({}, {}, 0) == 0
    full = {"first_name": "M", "gender": "masculin", "age": "40", "has_disliked_notes": "non", "has_allergies": "non"}
    assert free_chat_progress(full, {}, 0) == 40
    notes = {"name_confirmed": 1, "perfume": 2, "life": 2, "leisure": 3, "travel": 1, "season": 1, "other": 1}
    assert free_chat_progress(full, notes, 8) == 99  # 100 réservé au portrait enregistré
    assert free_chat_progress(full, notes, 8, done=True) == 100


def test_steps_run_in_order():
    from app.agent.free_chat_topics import current_step, missing_steps
    profile = {"first_name": "C"}
    assert current_step(profile, {}).key == "name"
    assert current_step(profile, {"name_confirmed": 1}).key == "identity"
    profile.update(age="12", gender="féminin")
    assert current_step(profile, {"name_confirmed": 1}).key == "perfume"
    notes = {"name_confirmed": 1, "perfume": 2, "life": 2}
    assert current_step(profile, notes).key == "leisure"
    notes.update(leisure=2, travel=1, season=1)
    assert current_step(profile, notes).key == "deepen"
    notes.update(other=2)
    assert current_step(profile, notes).key == "preferences"
    profile.update(pregnant="non", has_disliked_notes="non", has_allergies="non")
    assert current_step(profile, notes) is None
    assert missing_steps(profile, notes) == []


def test_life_guidance_by_age():
    from app.agent.free_chat_topics import life_guidance
    assert "NEVER mention work" in life_guidance({"age": "12"})
    assert "qu'est-ce que vous faites" in life_guidance({"age": "16"})
    assert "retired" in life_guidance({"age": "80"})


def test_free_chat_prompt_shows_only_current_step():
    from app.agent.prompts.context import PromptContext
    from app.agent.prompts.free_chat import free_chat
    from app.agent.state import SessionState
    state = SessionState()
    state.profile.update(first_name="C", age="30", gender="masculin")
    state.free_topics.update(name_confirmed=1, perfume=2)
    out = free_chat(PromptContext(state=state, config={"mode": "free"}, ai_name="Rose", lang="fr", input_mode="voice"))
    assert "CURRENT STEP (4/9) — life" in out
    assert "finish_conversation yet" in out


def test_season_context_mentions_christmas_in_december():
    from datetime import date
    from app.agent.free_chat_topics import season_context
    assert "Christmas" in season_context(date(2026, 12, 4))
    assert "summer holidays" in season_context(date(2026, 7, 14))


def test_extractor_clean_turns_negative_correction_into_deletion():
    from app.agent.free_chat_extractor import clean
    out = clean([], [{"note_number": 2, "note": "Marine n'est pas en formation."}], [])
    assert out == {"notes": [], "corrections": [], "deletions": [2]}
    fix = {"note_number": 2, "note": "Marine est préparatrice en pharmacie."}
    out = clean([{"topic": "life", "note": "Marine est préparatrice en pharmacie.", "implication": ""}], [fix], [])
    assert out == {"notes": [], "corrections": [fix], "deletions": []}


def test_intensity_requires_explicit_choice():
    from app.agent.profile_validation import intensity_choice
    assert intensity_choice("Je veux que les gens se retournent sur mon passage") is None
    assert intensity_choice("plutôt intense") == "puissant"
    assert intensity_choice("léger") == "frais"
    assert intensity_choice("un mix des deux") == "mix"
    assert intensity_choice("oui", "Dans ce cas, je vous conseille plutôt l'intense. Ça vous va ?") == "puissant"
    assert intensity_choice("oui", "Vous préférez léger, mix ou intense ?") is None


def test_extractor_never_keeps_age_and_leisure_waits_for_pending():
    from app.agent.free_chat_extractor import clean
    from app.agent.free_chat_topics import STEPS, step_done
    out = clean([{"topic": "other", "note": "Dwain a 24 ans.", "implication": ""}], [], [])
    assert out["notes"] == []
    leisure = next(s for s in STEPS if s.key == "leisure")
    assert not step_done(leisure, {}, {"leisure": 2, "pending": 1})
    assert step_done(leisure, {}, {"leisure": 2, "pending": 0})
