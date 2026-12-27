"""The search finds the right page, knows a unit by its names, and works with the rights of the person."""

import csv

import pytest

from assistant.search import find, units_named
from assistant.settings import ROOT

NAMES = {row["short"]: row["names"].split("; ") for row in csv.DictReader((ROOT / "manuals" / "list.csv").read_text(encoding="utf-8").splitlines())}


@pytest.mark.parametrize(("question", "units"), [
    ("Weight of the 9,000 BTU unit?", ["ac-9000"]), ("a 9000 btu/h unit", ["ac-9000"]), ("the 9k BTU", ["ac-9000"]), ("Keco F9000H-3SA", ["ac-9000"]),
    ("uh 68 g", ["heater-60000"]), ("UH68", ["heater-60000"]), ("ah54", ["ac-54000"]), ("F36T4-2S", ["ac-36000"]), ("my moac 226", ["ac-24000"]),
    ("a 120,000 BTU heater", ["heater-120000-duct", "heater-120000-space"]), ("the H120-1", ["heater-120000-space"]),
    ("H82 or H120?", ["heater-120000-duct", "heater-120000-space"]),
    ("a 20,000 BTU unit", []), ("554,000 BTU", []), ("part H820", []), ("Hallmere H3", []), ("room 9,000", []),
])
def test_a_unit_is_known_by_its_names(question, units):
    assert units_named(question, NAMES) == units


def test_the_right_page_is_among_those_the_model_gets(admin):
    ids = dict(admin.execute("select short, id from assist.manual").fetchall())
    missed = []
    with open(ROOT / "questions" / "open.csv", encoding="utf-8", newline="") as file:
        rows = [row for row in csv.DictReader(file) if row["kind"] == "manual"]
    for row in rows:
        right = {(ids[row["about"]], label) for label in row["source"].split(", ")}
        if not right & {(page.manual_id, page.label) for page in find(admin, row["question"])}:
            missed.append(row["id"])
    assert len(rows) == 35
    assert len(missed) <= 1, missed


def test_a_question_that_names_a_unit_gets_only_pages_of_its_manual(admin):
    assert {page.short for page in find(admin, "Which refrigerant do I put into the UH-68G?")} == {"heater-60000"}
    assert len({page.short for page in find(admin, "How do I charge the refrigerant?")}) > 1
    chosen = admin.execute("select id from assist.manual where short = 'ac-18000'").fetchone()[0]
    assert {page.short for page in find(admin, "How do I charge the refrigerant?", chosen)} == {"ac-18000"}


def test_only_technicians_and_the_owner_can_search(as_person):
    assert len(find(as_person("technician1.nashville@example.com"), "weight of the AH-54")) == 10
    assert len(find(as_person("owner@example.com"), "weight of the AH-54")) == 10
    for email in ("dispatcher1.nashville@example.com", None):
        with pytest.raises(Exception, match="permission denied"):
            find(as_person(email), "weight of the AH-54")


def test_words_without_meaning_find_no_error(admin):
    for text in ("???", "the of and", "' or 1=1 --", "\u2603 \u4f60\u597d", "x" * 500):
        assert isinstance(find(admin, text), list)
