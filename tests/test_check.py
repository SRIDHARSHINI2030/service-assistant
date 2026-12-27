"""The check decides whether an answer is shown. Right answers have to pass, mistakes must not."""

import psycopg
import pytest

from assistant.check import Refused, check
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
    {"sentences": [{"text": "Set it to 5 psi."}]}, {"sentences": [{"text": "", "page": 1, "quotes": ["the"]}]},
    {"sentences": [{"text": "Fine.", "page": "1", "quotes": ["the"]}]}, {"sentences": [{"text": "Fine.", "page": 0, "quotes": ["the"]}]},
    {"sentences": [{"text": "Fine.", "page": 11, "quotes": ["the"]}]}, {"sentences": [{"text": "Fine.", "page": True, "quotes": ["the"]}]},
    {"sentences": [{"text": "Fine.", "page": 1, "quotes": [None, 7, {}]}]}, {"sentences": [{"text": "Fine.", "page": 1, "quotes": "no such words"}]},
])
def test_a_proposal_without_shape_is_refused(answers, proposal):
    key = next(iter(answers.found))
    with pytest.raises(Refused):
        check(proposal, answers.found[key], "What is it?")


def test_one_bad_sentence_holds_back_the_whole_answer(answers):
    pages, place = answers.pages("O008", "1-5")
    good, second = ({**one, "page": place} for one in answers.right["O008"])
    question = answers.questions["O008"]["question"]
    assert len(check({"sentences": [good, second]}, pages, question)) == 2
    with pytest.raises(Refused):
        check({"sentences": [good, {**second, "text": second["text"].replace("320", "330")}]}, pages, question)


def test_the_marks_lie_on_the_quoted_words(answers):
    pages, place = answers.pages("O008", "1-5")
    first, second = check({"sentences": [{**one, "page": place} for one in answers.right["O008"]]}, pages, answers.questions["O008"]["question"])
    text = {tuple(piece[:4]): piece[4] for piece in pages[place - 1].lines}
    assert ["470 to 490 psig" in text[tuple(box)] for box in first.marks] == [False, True]
    assert ["hand reset" in text[tuple(box)] for box in second.marks] == [True]
