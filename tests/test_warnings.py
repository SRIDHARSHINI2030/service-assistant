"""If a page that an answer uses carries a WARNING, the warning stands above the answer. Tested over all pages."""

import html
import json
import re

import pytest
from psycopg.types.json import Jsonb

from assistant.search import read
from assistant.warnings import SIGN, beginning, for_answer, warnings_on


@pytest.fixture(scope="module")
def pages():
    from assistant.settings import ROOT
    return [(path.stem, page) for path in sorted((ROOT / "manuals" / "pages").glob("*.jsonl")) for page in map(json.loads, path.read_text().splitlines())]


def test_every_sign_has_its_text(pages):
    signs = [(short, page["label"], text) for short, page in pages for _, text in warnings_on(page["lines"])]
    assert len(signs) == 702
    assert sum(bool(SIGN.fullmatch(piece[4])) for _, page in pages for piece in page["lines"]) == 702
    assert [sign for sign in signs if len(sign[2]) < 20] == []


# Compared with the pictures of the pages by eye.
@pytest.mark.parametrize(("short", "label", "text"), [
    ("ac-36000", "4-10", "Be sure input power is disconnected before doing any work inside the alr condi tioner cabinet. Voltages used can kill."),
    ("ac-24000", "4-21", "Disconnect input power before performing internal electrical troubleshooting. Voltages used can KILL."),
    ("ac-9000", "4-40", ("Dry cleaning solvent used to clean parts is potentially dangerous to personnel and property. Do not use near open flame or excessive "
                        "heat. Use in well ventilated area.")),
    ("ac-54000", "5-44", ("Voltages used can kill. Always disconnect power cord to air conditioner before performing any internal maintenance. Shutting unit "
                         "off at its control panel does not disconnect unit power.")),  # the right one of two columns
    ("ac-36000", "4-127", ("Compressed air used for cleaning purposes will not exceed 30 psi (2.1 kg/cm2 ). Do not direct compressed air against the skin. "
                          "Use goggles or full face shield.")),
    ("heater-120000-duct", "3-60", ("Cleaning solvent, Federal specification P-D-680, is toxic and flammable. Use only in a well ventilated area. Avoid prolonged "
                                   "breathing of fumes. Keep solvent away from flames. Do not use in excessive amounts. Avoid skin contact.")),
    ("heater-120000-duct", "4-14", ("Discharge capacitors using a flat tip plastic handle screwdriver across terminals prior to disconnecting wires. Failure to "
                                   "do so can cause an electrical shock.")),
])
def test_the_text_of_a_warning_is_complete_and_ends_before_the_next_step(pages, short, label, text):
    page = next(page for name, page in pages if (name, page["label"]) == (short, label))
    assert text in [found for _, found in warnings_on(page["lines"])]


def test_above_every_answer_stand_the_warnings_of_its_pages(visitor, admin):
    """One made-up answer for each of the manual pages with a warning, looked at through the website."""
    client = visitor("technician5.evansville@example.com")
    person, branch = admin.execute("select id, branch_id from app_user where email = 'technician5.evansville@example.com'").fetchone()
    with_sign = [page for page in read(admin, admin.execute("select manual_id, sheet from assist.page order by 1, 2").fetchall()) if warnings_on(page.lines)]
    assert len(with_sign) > 550
    numbers = [admin.execute(
        """insert into assist.question (branch_id, asked_by, body, found, outcome, answered_at, sentences)
           values (%s, %s, 'What does this page say?', %s::smallint[], 'answered', now(), %s) returning id""",
        (branch, person, [[page.manual_id, page.sheet]],
         Jsonb([{"text": "This is the answer.", "source": page.key, "marks": [], "heading": ""}]))).fetchone()[0] for page in with_sign]
    admin.commit()
    try:
        for page, number in zip(with_sign, numbers, strict=True):
            text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get(f"/questions/{number}").text)).split())
            above = re.sub(r"\W", "", text[: text.index("This is the answer.")])
            for _, warning in warnings_on(page.lines):
                assert re.sub(r"\W", "", warning)[:60].lower() in above.lower(), (page.short, page.name)
                assert re.sub(r"\W", "", warning)[-25:].lower() in above.lower() or len(warnings_on(page.lines)) > 1, (page.short, page.name)
    finally:
        admin.execute("delete from assist.question where id = any(%s)", (numbers,))
        admin.commit()


def test_a_warning_at_the_beginning_of_a_fault_counts_on_its_next_pages_too(admin):
    """Fault 5 of the 24,000 BTU unit begins on page 4-23 with "Disconnect input power" and goes on to page 4-24."""
    found = admin.execute(
        """select a.manual_id, a.sheet, a.heading from assist.passage a join assist.passage b using (manual_id, heading)
           where a.sheet = b.sheet + 1 and a.heading like '%%. %%. %%' order by 1, 2""").fetchall()
    carried = 0
    for manual, sheet, heading in dict.fromkeys(found):
        page, before = read(admin, [(manual, sheet), (manual, sheet - 1)])
        if not warnings_on(page.lines) and warnings_on(before.lines) and any(one.manual_id for one, _ in for_answer(admin, [(page, [heading])])):
            carried += 1
            assert for_answer(admin, [(page, [""])]) == []
    assert carried >= 5


def test_a_long_warning_is_split_and_nothing_is_lost(pages):
    for _, page in pages:
        for _, text in warnings_on(page["lines"]):
            first, rest = beginning(text)
            assert re.sub(r"\s", "", first + rest) == re.sub(r"\s", "", text)
            assert len(first) <= 360
