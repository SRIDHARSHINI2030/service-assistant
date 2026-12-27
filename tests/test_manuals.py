"""The pages as they were read."""

import json
import re

import pytest

from assistant.settings import ROOT

FILES = sorted((ROOT / "manuals" / "pages").glob("*.jsonl"))


def pages(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_all_pages_are_there(admin):
    assert sum(len(pages(path)) for path in FILES) == 2452
    assert admin.execute("select count(*), count(distinct manual_id) from assist.page").fetchone() == (2452, 8)


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_page_numbers_run_in_order(path):
    """A technician who opens page 4-31 in the paper manual has to find the same thing there."""
    before, jumps = None, []
    for page in pages(path):
        match = re.fullmatch(r"(\w+)-(\d+)(\.\d+)?", page["label"] or "")
        if match and before and match[1] == before[0] and not 0 <= int(match[2]) - before[1] <= 2:
            jumps.append((before, page["label"]))
        if match:
            before = (match[1], int(match[2]))
    # Pages 3-18 to 3-23 were taken out of one manual by its publisher, and one page of another is out of order.
    assert len(jumps) <= 1


@pytest.mark.parametrize("short, label, words", [
    ("ac-9000", "3-2", ["Table 3-1.", "CAUTION", "Reset circuit breaker(s)."]),
    ("ac-9000", "4-23", ["WARNING", "Disconnect input power before disassembly"]),
    ("ac-18000", "4-31", ["CONDENSER FAN FAILS TO OPERATE.", "performing"]),
    ("heater-60000", "2-4", ["WARNING", "carbon monoxide"]),
    # These boxes were missed at first: one is white on black, the other stands beside a column of text.
    ("ac-36000", "5-53", ["WARNING", "Do not attempt any disassembly of solenoid valve"]),
    ("ac-9000", "4-99", ["WARNING", "Evaporator Fan Motor"]),
])
def test_known_pages(short, label, words):
    page = next(page for page in pages(ROOT / "manuals" / "pages" / f"{short}.jsonl") if page["label"] == label)
    text = " ".join(line[4] for line in page["lines"])
    assert all(word in text for word in words)


def test_number_of_warning_signs():
    """On 27 December 2026 all small pictures without a sign were looked at by eye, and no sign was among them.
    If a change to the reader loses one, this number falls."""
    found = {path.stem: sum(piece[4] == "WARNING" for page in pages(path) for piece in page["lines"]) for path in FILES}
    assert found == {"ac-9000": 64, "ac-18000": 82, "ac-24000": 148, "ac-36000": 68, "ac-54000": 70,
                     "heater-60000": 100, "heater-120000-duct": 82, "heater-120000-space": 74}
