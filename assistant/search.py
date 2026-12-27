"""Finds the pages of the manuals that fit a question."""

import re
from dataclasses import dataclass
from functools import lru_cache

from assistant import meaning

HOW_MANY = 10


@dataclass
class Page:
    manual_id: int
    sheet: int
    label: str      # the number printed on it, or its place in the file
    number: str     # of the manual, such as TM 9-4120-400-14
    title: str
    unit: str
    headings: list  # [first line, heading] of the sections and faults that begin on it or go on from the page before
    lines: list
    text: str
    width: int
    height: int
    short: str      # names the manual in an address

    @property
    def heading(self):
        return " / ".join(dict.fromkeys(heading for _, heading in self.headings))


@lru_cache
def pattern(name):
    """Finds "9,000 BTU" also as "9000 btu/h" and "9k BTU", and "UH-68" as "uh 68"."""
    pieces = re.findall(r"[a-z]+|\d+", name.lower().replace(",", ""))
    spelled = [re.sub(r"000$", r"(?:[, ]?000| ?k)", piece) if piece.isdigit() else piece for piece in pieces]
    end = r"(?!\d)" if pieces[-1].isdigit() else ""  # H82 is not H820, but F36T is also F36T4-2S
    return re.compile(r"(?<![a-z0-9,])" + r"[\s-]*".join(spelled) + end, re.IGNORECASE)


def units_named(question, names):
    """The manuals whose unit the question names. names: {manual id: ["9,000 BTU", "F9000H"]}"""
    return [key for key, all_names in names.items() if any(pattern(name).search(question) for name in all_names)]


def find(db, question, manual=None, how_many=HOW_MANY):
    """The best pages first. Without a chosen manual, the question is searched for the name of a unit."""
    names = dict(db.execute("select id, names from assist.manual").fetchall())
    manuals = [manual] if manual else units_named(question, names)
    places = db.execute("select manual_id, sheet from assist.find_pages(%s, %s::halfvec, %s::smallint[], %s)",
                        (question, meaning.as_text(meaning.of_question(question)), manuals or None, how_many)).fetchall()
    return read(db, places)


def read(db, places):
    """The pages at these places, (manual, sheet), in the same order."""
    rows = db.execute(
        """select p.manual_id, p.sheet, coalesce(p.label, 'sheet ' || p.sheet), m.number, m.title, m.unit,
                  (select coalesce(jsonb_agg(jsonb_build_array(a.first_line, a.heading) order by a.first_line), '[]') from assist.passage a
                   where a.manual_id = p.manual_id and a.sheet = p.sheet and a.heading <> ''),
                  p.lines, p.body, p.width, p.height, m.short
           from unnest(%s::smallint[], %s::smallint[]) with ordinality as wanted (manual_id, sheet, place)
           join assist.page p using (manual_id, sheet)
           join assist.manual m on m.id = p.manual_id
           order by wanted.place""", ([one for one, _ in places], [other for _, other in places])).fetchall()
    return [Page(*row) for row in rows]
