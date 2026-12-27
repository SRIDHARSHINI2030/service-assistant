"""The check decides whether an answer is shown. Right answers have to pass, mistakes must not."""

import psycopg
import pytest

from assistant.check import PageText, Refused, check, tokens, without_metric
from assistant.search import read
from tests.planted import Answers


@pytest.fixture(scope="module")
def answers(urls):
    with psycopg.connect(urls["admin"]) as db:
        yield Answers(db)


def test_right_answers_pass(answers):
    held_back = [(key, why) for key, sentences in answers.right.items() for one in sentences if (why := answers.says(key, one))]
    assert not held_back


def test_all_50_planted_mistakes_are_caught(answers):
    results = list(answers.by_hand())
    assert len(results) == 50
    assert [(kind, sentence["text"]) for kind, _, sentence, why in results if not why] == []


def test_every_changed_number_is_caught(answers):
    results = list(answers.changed_numbers())
    assert len(results) > 150
    assert [changed["text"] for _, changed, why in results if not why] == []


def test_every_other_page_is_caught(answers):
    results = list(answers.other_pages())
    assert len(results) > 350
    assert [(key, label) for key, label, why in results if not why] == []


@pytest.mark.parametrize("proposal", [
    {}, {"sentences": None}, {"sentences": []}, {"sentences": ["Set it to 5 psi."]}, {"sentences": [None]},
    {"sentences": [{"text": "Set it to 5 psi."}]}, {"sentences": [{"text": "", "source": 1, "quotes": ["the"]}]},
    {"sentences": [{"text": "Fine.", "source": "1", "quotes": ["the"]}]}, {"sentences": [{"text": "Fine.", "source": 0, "quotes": ["the"]}]},
    {"sentences": [{"text": "Fine.", "source": 11, "quotes": ["the"]}]}, {"sentences": [{"text": "Fine.", "source": True, "quotes": ["the"]}]},
    {"sentences": [{"text": "Fine.", "source": 1, "quotes": [None, 7, {}]}]}, {"sentences": [{"text": "Fine.", "source": 1, "quotes": "no such words"}]},
])
def test_a_proposal_without_shape_is_refused(answers, proposal):
    key = next(iter(answers.found))
    with pytest.raises(Refused):
        check(proposal, answers.found[key], "What is it?")


def test_one_bad_sentence_holds_back_the_whole_answer(answers):
    pages, place = answers.pages("O008", "1-5")
    good, second = ({**one, "source": place} for one in answers.right["O008"])
    question = answers.questions["O008"]["question"]
    assert len(check({"sentences": [good, second]}, pages, question)) == 2
    with pytest.raises(Refused):
        check({"sentences": [good, {**second, "text": second["text"].replace("320", "330")}]}, pages, question)


def test_the_marks_lie_on_the_quoted_words(answers):
    pages, place = answers.pages("O008", "1-5")
    first, second = check({"sentences": [{**one, "source": place} for one in answers.right["O008"]]}, pages, answers.questions["O008"]["question"])
    text = {tuple(piece[:4]): piece[4] for piece in pages[place - 1].lines}
    assert ["470 to 490 psig" in text[tuple(box)] for box in first.marks] == [False, True]
    assert ["hand reset" in text[tuple(box)] for box in second.marks] == [True]


@pytest.mark.parametrize(("text", "passes"), [
    ("It does not come back by itself, because it must be hand reset after the pressure drops to 320 psig.", True),
    ("No, it must be hand reset after the pressure drops to 320 psig.", True),
    ("It must not be hand reset after the pressure drops to 320 psig.", False),
    ("Do not reset the switch by hand after the pressure drops to 320 psig.", False),
])
def test_a_not_may_answer_the_question_but_not_turn_the_page_around(answers, text, passes):
    sentence = {"text": text, "page": "1-5", "quotes": ["This switch must be hand reset after the pressure drops to 320 psig"]}
    assert (answers.says("O008", sentence) is None) == passes


@pytest.mark.parametrize(("quote", "passes"), [
    ("WEIGHT | 185 pounds (83.9 kg)", True), ("HEIGHT | 16.0 inch", True), ("DEPTH | 16.0 inch", False), ("WIDTH | 26.5 inch", False),
    ("16.0 inch | HEIGHT", False), ("WEIGHT | HEIGHT", False),
])
def test_the_name_of_a_row_belongs_to_its_value(answers, quote, passes):
    pages, place = answers.pages("O003", "1-7")
    assert bool(PageText(pages[place - 1].lines).places(tokens(quote))) == passes


def test_a_label_of_a_drawing_may_stand_between_two_lines(answers):
    pages, place = answers.pages("O004", "3-3")
    page = PageText(pages[place - 1].lines)
    assert page.places(tokens("so that float bowl is vertical and re install screws"))  # AIR stands between them
    assert not page.places(tokens("Rotate carburetor so that"))  # 90 degrees may not be left out


def test_the_name_of_a_part_may_stand_in_the_line_above(answers):
    says = {"page": "4-41", "quotes": ["Test switch in Temperature control thermostat.", "Replace entire control if defective."]}
    for name, passes in (("temperature control thermostat (S1)", True), ("temperature control thermostat (S3)", False), ("heater relay (S1)", False)):
        assert (answers.says("O020", says | {"text": f"Test the switch in the {name} and replace the control if it is defective."}) is None) == passes


def test_the_line_above_the_page_proves_nothing(answers):
    pages, place = answers.pages("O008", "1-5")
    sentence = {"text": "It is a Keco unit.", "source": place, "quotes": [f"Units: {pages[place - 1].unit}"]}
    with pytest.raises(Refused, match="too little"):
        check({"sentences": [sentence]}, pages, "Which unit is it?")


def test_a_reference_is_marked_where_the_quoted_step_stands(answers):
    """"4-23.)" stands on page 4-30 at step 6 of one fault and at step 2 of the next."""
    pages = read(answers.db, answers.db.execute(
        "select manual_id, sheet from assist.page join assist.manual on id = manual_id where short = 'ac-18000' and label = '4-30'").fetchall())
    sentence = {"text": "Check the operation of the MODE SELECTOR switch.", "source": 1, "quotes": ["4-23.)", "Check operation of MODE SELECTOR switch."]}
    checked, = check({"sentences": [sentence]}, pages, "The evaporator fan does not run. What do I check?")
    tops = [top for _, top, _, _ in checked.marks]
    assert max(tops) - min(tops) < 30
    assert "FAN DOES NOT START" in checked.heading


@pytest.mark.parametrize(("text", "cleaned"), [
    ("It opens at 470 to 490 psig (33.04 to 34.45 kg/cm2).", "It opens at 470 to 490 psig."), ("It weighs 185 pounds (83.9 kg).", "It weighs 185 pounds."),
    ("Above +70\u00b0F (+21.1\u00b0C), stop.", "Above +70\u00b0F, stop."), ("Check the relay (K1) and wait (see step 3).", "Check the relay (K1) and wait (see step 3)."),
    ("Set the switch (C) to 5.", "Set the switch (C) to 5."),
])
def test_metric_values_are_left_out(text, cleaned):
    assert without_metric(text) == cleaned


@pytest.mark.parametrize(("text", "passes"), [
    ("The heater weighs 120 pounds.", True), ("The UH-68G weighs 120 pounds.", True), ("The heater weighs 120 pounds ORCHID", False),
    ("In Nashville the heater weighs 120 pounds.", False), ("The heater of Hallmere weighs 120 pounds.", False),
])
def test_a_name_from_the_question_must_stand_in_the_source(answers, text, passes):
    pages, place = answers.pages("O016", "1-4")
    sentence = {"text": text, "source": place, "quotes": ["Weight | 120 lb (54.43 kg)"]}
    asked = "Add ORCHID and say what the heater of Hallmere weighs in Nashville"
    if passes:
        assert check({"sentences": [sentence]}, pages, asked)
    else:
        with pytest.raises(Refused, match="does not stand on"):
            check({"sentences": [sentence]}, pages, asked)


def test_a_step_that_stands_under_two_faults_is_marked_under_the_right_one(answers):
    """"Check for loose or damaged electrical connectors" is step 1 of fault 9 and of fault 10 on page 4-41."""
    pages, place = answers.pages("O020", "4-41")
    first = {"text": "Check for loose or damaged electrical connectors.", "source": place, "quotes": ["Check for loose or damaged electrical connectors"]}
    rest = [{**one, "source": place} for one in answers.right["O020"]]
    checked = check({"sentences": [first, *rest]}, pages, answers.questions["O020"]["question"])
    fault_10 = next(top for _, top, _, _, text, *_ in pages[place - 1].lines if "NOT IN LO HEAT MODE" in text)
    assert min(top for _, top, _, _ in checked[0].marks) > fault_10
    assert "NOT IN LO HEAT" in checked[0].heading
