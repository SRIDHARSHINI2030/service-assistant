"""Cuts the pages of a manual into passages for the search.

A passage is a part of one page, about a paragraph long. In front of it stand the unit, the section and, in a
fault table, the fault, because "Step 5. Replace bad relay" on the fourth page of a table says nothing alone.
"""

import re
from dataclasses import dataclass
from itertools import groupby

LENGTH = 700
OVERLAP = 2  # lines that the next passage repeats

# "4-29. TIME DELAY RELAY (K1)." and "4.20 HEAT FUNCTION. The principles of ...", of which only the capitals count
SECTION = re.compile(r"(\d{1,2}[-.]\d{1,3}(?:\.\d{1,2}|A)?[\s.|]+[A-Z(][A-Z0-9\s,/()&'-]{5,}).*")
FAULT = re.compile(r"(?:MALFUNCTION\s*)?\d{1,2}\s*\.?\s*\|?\s*[A-Z].{9,}")
TABLE = re.compile(r"troubleshoot|malfunction|\bstep\s*\d", re.IGNORECASE)  # a page on which a fault table goes on
RUNNING_HEAD = re.compile(r"(?:ARMY |NAVY |AIR FORCE )?(?:TM|TO|T\.O\.|EE)\s?-?[\dE].*|CORRECTIVE ACTION|TEST OR INSPECTION|MALFUNCTION", re.IGNORECASE)


@dataclass
class Passage:
    sheet: int
    first: int  # line numbers on the page, as in assist.page.lines
    last: int
    heading: str
    text: str


def capitals(text):
    letters = [letter for letter in text if letter.isalpha()]
    return len(letters) > 7 and sum(letter.isupper() for letter in letters) > 0.75 * len(letters)


def lines_of(page):
    """(line number, text) without the running head, the page number and stray letters from drawings."""
    for number, pieces in groupby(page["lines"], key=lambda piece: piece[6]):
        text = " | ".join(piece[4] for piece in pieces)
        if len(text) > 2 and text != page["label"] and not RUNNING_HEAD.fullmatch(text):
            yield number, text


def tidy(heading):
    """Without "- continued", also when only its first letter or the dash was taken along."""
    heading = re.sub(r"\s*[-\u2013.]*\s*\(?cont.{0,8}\)?\.?\s*\]?$", "", heading.replace(" | ", " "), flags=re.IGNORECASE)
    return re.sub(r"\s+[-\u2013]\s*C?$", "", heading.strip()).strip(" .")


def passage(sheet, waiting, heading):
    """A list with the passage, or an empty one when there are hardly any words in it, as in a drawing."""
    text = "\n".join(text for _, text in waiting)
    enough = len(re.sub(r"[^A-Za-z]", "", text)) > 20
    return [Passage(sheet, waiting[0][0], waiting[-1][0], ". ".join(filter(None, heading)), text)] if enough else []


def cut(pages):
    """All passages of one manual, in order. The headings are carried from page to page."""
    section = fault = ""
    for page in pages:
        if fault and not any(TABLE.search(piece[4]) for piece in page["lines"]):
            fault = ""
        waiting = []
        for number, text in lines_of(page):
            starts_section = SECTION.fullmatch(text)
            starts_fault = not starts_section and FAULT.fullmatch(text) and capitals(text)
            long_enough = sum(len(line) for _, line in waiting) > LENGTH
            if waiting and (starts_section or starts_fault or long_enough):
                yield from passage(page["sheet"], waiting, (section, fault))
                waiting = [] if starts_section or starts_fault else waiting[-OVERLAP:]
            if starts_section:
                section, fault = tidy(starts_section[1])[:120], ""
            elif starts_fault:
                fault = tidy(text)[:160]
            waiting.append((number, text))
        if waiting:
            yield from passage(page["sheet"], waiting, (section, fault))
