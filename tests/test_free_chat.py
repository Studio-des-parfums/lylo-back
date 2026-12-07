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
    done = {"name_confirmed": 1, "open_perfume": 0, "open_life": 0, "open_leisure": 0, "open_travel": 0,
            "open_season": 0, "perfume": 2, "life": 2, "leisure": 1}
    assert free_chat_progress(full, done, 5) == 99  # 100 réservé au portrait enregistré
    assert free_chat_progress(full, done, 5, done=True) == 100


def test_steps_run_in_order():
    from app.agent.free_chat_topics import current_step, missing_steps
    profile = {"first_name": "C"}
    assert current_step(profile, {}).key == "name"
    assert current_step(profile, {"name_confirmed": 1}).key == "identity"
    profile.update(age="12", gender="féminin")
    counters = {"name_confirmed": 1}
    assert current_step(profile, counters).key == "perfume"
    counters["open_perfume"] = 2  # sous-sujets restants
    assert current_step(profile, counters).key == "perfume"
    counters.update(open_perfume=0, open_life=0, open_leisure=0, open_travel=0, open_season=0)
    assert current_step(profile, counters).key == "deepen"  # moins de 5 notes
    counters.update(perfume=2, life=1, leisure=1, travel=1)
    assert current_step(profile, counters).key == "preferences"
    profile.update(pregnant="non", has_disliked_notes="non", has_allergies="non")
    assert current_step(profile, counters) is None
    assert missing_steps(profile, counters) == []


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
    state.free_topics.update(name_confirmed=1, open_perfume=0)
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


def test_extractor_never_keeps_age():
    from app.agent.free_chat_extractor import clean
    out = clean([{"topic": "other", "note": "Dwain a 24 ans.", "implication": ""}], [], [])
    assert out["notes"] == []


def test_pending_list_only_loses_explicitly_explored_items():
    from app.agent.free_chat_extractor import merge_pending
    todo = ["télé : genres préférés", "musique : genres préférés", "restaurant : cuisine préférée"]
    assert merge_pending(todo, [1], []) == todo[1:]
    assert merge_pending(todo, [], ["PlayStation : jeux préférés", "télé : autre"]) == todo + ["PlayStation : jeux préférés"]


def test_extractor_drops_name_spelling_notes():
    from app.agent.free_chat_extractor import clean
    notes = [{"topic": "other", "note": "Twain a précisé que le prénom est mal écrit.", "implication": ""},
             {"topic": "leisure", "note": "Dwain aime le jazz.", "implication": ""}]
    assert [n["note"] for n in clean(notes, [], [])["notes"]] == ["Dwain aime le jazz."]


def test_similar_note_is_detected():
    from app.agent.free_chat_extractor import similar_note_index
    notes = ["Dwain aime le jazz.", "Dwain porte Paradigme de Prada (boisé moderne : notes boisées, épicées, cuir)."]
    new = "Dwain porte Paradigme de Prada (boisé moderne : notes boisées, épicées, cuir), et il précise la marque exacte."
    assert similar_note_index(new, notes) == 1
    assert similar_note_index("Dwain part en Espagne à Noël.", notes) is None


def test_life_followups_ask_what_they_do_and_if_they_like_it():
    from app.agent.free_chat_topics import STEPS, life_followups, step_done
    work = life_followups({}, "work", False)
    assert work[0].startswith("travail : quel métier") and any("aime son métier" in w for w in work)
    assert not life_followups({}, "work", True)[0].startswith("travail : quel métier")
    assert life_followups({}, None, False) is None
    life = next(s for s in STEPS if s.key == "life")
    assert not step_done(life, {}, {})  # pas commencée
    assert not step_done(life, {}, {"open_life": 2})
    assert step_done(life, {}, {"open_life": 0})


def test_initial_subjects_cover_job_questions_and_activities():
    from app.agent.free_chat_topics import initial_subjects, life_followups
    assert initial_subjects("leisure", {}, ["restaurant : cuisine"])[-1] == "restaurant : cuisine"
    assert any("aime ses études" in x for x in life_followups({}, "study", True))
    assert any("aime l'école" in x for x in life_followups({"age": "12"}, "school", False))
