"""The questions are only worth something if their answers are really on the pages they name."""

import csv
import json
import pathlib
import re
from collections import Counter, defaultdict

import pytest

from questions.run import holds

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORDS = {"two": "2", "three": "3", "four": "4", "five": "5", "eight": "8", "ten": "10", "one": "1"}


def read(path):
    with open(ROOT / path, encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


OPEN, CLOSED = read("questions/open.csv"), read("questions/closed.csv")
JOBS = {row["id"]: row for row in read("jobs/special.csv")}


def plain(text):
    text = re.sub(r"[|\s]+", " ", text.lower().replace("-", " ").replace(",", ""))
    text = re.sub(r"(\d) (?=°)", r"\1", text)
    return " ".join(WORDS.get(word, word) for word in text.split(" "))


def has(fact, text):
    """A fact is a word or a number. 6 must not be found in 65."""
    fact, text = plain(fact), plain(text)
    return re.search(rf"(?<![\d.]){re.escape(fact)}(?!\d)" if fact[0].isdigit() else re.escape(fact), text) is not None


def facts(row):
    return [part.split(" or ") for part in row["facts"].split("; ")]


@pytest.fixture(scope="module")
def pages():
    found = defaultdict(lambda: defaultdict(str))
    for path in (ROOT / "manuals" / "pages").glob("*.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            page = json.loads(line)
            found[path.stem][page["label"]] += " ".join(part[4] for part in page["lines"]) + " "
    return found


def test_numbers():
    assert Counter(row["kind"] for row in OPEN) == {"manual": 35, "job": 5, "none": 10}
    assert Counter(row["kind"] for row in CLOSED) == {"manual": 70, "job": 10, "none": 20}
    assert len({row["question"] for row in OPEN + CLOSED}) == 150


@pytest.mark.parametrize("row", [row for row in OPEN + CLOSED if row["kind"] != "none"], ids=lambda row: row["id"])
def test_answer_has_its_facts(row):
    for ways in facts(row):
        assert any(has(way, row["answer"]) for way in ways), ways


@pytest.mark.parametrize("row", [row for row in OPEN + CLOSED if row["kind"] == "manual"], ids=lambda row: row["id"])
def test_facts_are_on_the_pages(row, pages):
    named = row["source"].split(", ")
    assert all(label in pages[row["about"]] for label in named)
    together = " ".join(pages[row["about"]][label] for label in named)
    for ways in facts(row):
        if any(char.isdigit() for char in "".join(ways)):
            assert any(has(way, together) for way in ways), ways


@pytest.mark.parametrize("row", [row for row in OPEN + CLOSED if row["kind"] == "job"], ids=lambda row: row["id"])
def test_facts_are_in_the_job(row):
    job = JOBS[row["source"]]
    assert job["branch"] == row["branch"]
    for ways in facts(row):
        assert any(has(way, job["note"]) for way in ways), ways


@pytest.mark.parametrize(("text", "facts", "right"), [
    ("It opens at 470 to 490 psig and is reset by hand.", "470; 490; hand or manual", True),
    ("It opens at 470 to 490 psig.", "470; 490; hand or manual", False),
    ("The charge is 60 pounds.", "6", False), ("Above 70\u00b0F for 10 minutes.", "10 minutes or ten minutes", True),
    ("A kinked line.", "kink or block", True), ("It takes 12.8 pounds.", "2.8", False),
])
def test_an_answer_is_marked_by_its_facts(text, facts, right):
    assert holds(text, facts) == right
