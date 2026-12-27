"""What comes back from the model is not trusted, not even its shape."""

import json

import pytest

from assistant.model import RULES, as_material, proposal
from assistant.search import Page


def reply(text):
    return {"candidates": [{"content": {"parts": [{"text": "thinking aloud", "thought": True}, {"text": text}]}}]}


def test_the_answer_is_read_from_the_reply():
    answer = {"answered": True, "sentences": [{"text": "Set it.", "source": 1, "quotes": ["set"]}], "missing": ""}
    assert proposal(reply(json.dumps(answer))) == answer


def test_an_empty_character_becomes_the_degree_sign_or_a_space():
    answer = proposal(reply('{"sentences": [{"text": "Above 70\\u0000F, not\\u0000more."}]}'))
    assert answer["sentences"][0]["text"] == "Above 70\u00b0F, not more."


@pytest.mark.parametrize("data", [{}, [], {"candidates": []}, {"candidates": [{"finishReason": "SAFETY"}]}, reply(""), reply("It is 42."),
                                  reply("[]"), reply("null"), reply("{}"), reply('{"sentences": "all"}'), reply('{"sentences": [')])
def test_a_reply_without_the_right_shape_is_an_error_that_is_caught(data):
    with pytest.raises((ValueError, KeyError, IndexError, TypeError, AttributeError)):
        proposal(data)


def test_the_model_reads_which_unit_a_page_belongs_to():
    page = Page(1, 10, "1-5", "TM 9-4120-400-14", "Air conditioner, 9,000 BTU/hr", "F9000H", [[1, "1-8. LOCATION"]], [], "This switch", 610, 792, "ac-9000")
    text = as_material("How heavy is it?", [page])
    assert "SOURCE 1, manual page. Air conditioner, 9,000 BTU/hr. Units: F9000H. Page 1-5. Section: 1-8. LOCATION\nThis switch" in text
    assert text.endswith("QUESTION OF THE TECHNICIAN\nHow heavy is it?")
    assert "TM 9-4120" not in RULES
