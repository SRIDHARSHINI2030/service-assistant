"""Finds the manual pages, past jobs and kept replies of the lead technician that fit a question."""

import re
import time
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from itertools import chain

from assistant import meaning

HOW_MANY = 10  # pages
HOW_MANY_JOBS = 10
HOW_MANY_REPLIES = 3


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

    @property
    def name(self):
        return self.label if self.label.startswith("sheet") else f"page {self.label}"

    @property
    def key(self):
        return ("page", self.manual_id, self.sheet)


@dataclass
class Job:
    """A past job as a source, with the same names as a page, so that the check treats both alike."""
    id: int
    number: int
    unit: str
    kind: str
    finished_on: date
    note: str

    headings = ()
    heading = ""

    @property
    def name(self):
        return f"job {self.number}"

    label = name

    @property
    def title(self):
        return self.unit

    @property
    def text(self):
        day = self.finished_on
        return f"Finished on {day:%B} {day.day}, {day.year}\nUnit: {self.unit}\nKind of job: {self.kind}\nNote: {self.note}"

    @property
    def lines(self):
        return [[0, n, 0, n, line, 0, n] for n, line in enumerate(self.text.split("\n"))]

    @property
    def key(self):
        return ("job", self.id)


@dataclass
class Kept:
    """A reply of the lead technician that was kept, without the names of customers."""
    id: int
    asked: str
    answer: str
    units: list
    replied_by: int
    replied_on: date

    headings = ()
    heading = ""
    number = ""

    @property
    def name(self):
        return f"kept reply {self.id}"

    label = name

    @property
    def unit(self):
        return ", ".join(self.units)

    title = unit

    @property
    def text(self):
        return f"Question: {self.asked}\nReply: {self.answer}" + (f"\nUnit: {self.unit}" if self.units else "")

    @property
    def lines(self):
        return [[0, n, 0, n, line, 0, n] for n, line in enumerate(self.text.split("\n"))]

    @property
    def key(self):
        return ("reply", self.id)


@dataclass
class Units:
    """What the question names. Units without a manual have only past jobs."""
    manuals: list
    others: list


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


_names = {"until": 0.0, "manuals": {}, "titles": {}, "others": {}}  # the same for everybody, looked up again every few minutes


def units_in(db, question):
    if time.monotonic() > _names["until"]:
        rows = db.execute("select id, names, title from assist.manual").fetchall()
        without = [name for name, manual in db.execute("select name, manual_id from assist.unit_names()") if not manual]
        _names.update(until=time.monotonic() + 300, manuals={key: names for key, names, _ in rows}, titles={key: title for key, _, title in rows},
                      others={name: [name.split(",")[0]] for name in without})
    return Units(units_named(question, _names["manuals"]), units_named(question, _names["others"]))


def about(db, question, manual=None):
    """The units of a question by their names, for the replies and for the owner's page."""
    found = units_in(db, question)
    return [_names["titles"][key] for key in ([manual] if manual else found.manuals)] + ([] if manual else found.others)


def find(db, question, manual=None, how_many=HOW_MANY):
    """The best pages first. Without a chosen manual, the question is searched for the name of a unit. When it names
    only a unit that has no manual, there is no page: the pages of other units would only lead to a wrong answer."""
    named = Units([manual], []) if manual else units_in(db, question)
    if named.others and not named.manuals:
        return []
    places = db.execute("select manual_id, sheet from assist.find_pages(%s, %s::halfvec, %s::smallint[], %s)",
                        (question, meaning.as_text(meaning.of_question(question)), named.manuals or None, how_many)).fetchall()
    return read(db, places)


def find_jobs(db, question, manual=None, how_many=HOW_MANY_JOBS):
    """Past jobs that the person who is signed in may see. This function knows nothing about branches. The row rule
    in the database does."""
    found = units_in(db, question)
    named = Units([manual], []) if manual else found
    # The unit is a condition already. In the words, its name would count more than "squirrel".
    words = question
    for name in [*chain(*(_names["manuals"][key] for key in named.manuals)), *chain(*(_names["others"][name] for name in named.others))]:
        words = pattern(name).sub(" ", words)
    units = named.others and named.others + [name for name, key in db.execute("select name, manual_id from assist.unit_names()") if key in named.manuals]
    ids = db.execute("select job_id from assist.find_jobs(%s, %s::halfvec, %s::smallint[], %s::text[], %s)",
                     (words, meaning.as_text(meaning.of_question(question)), None if units else named.manuals or None, units or None, how_many)).fetchall()
    return read_jobs(db, [key for (key,) in ids])


def read_jobs(db, ids):
    rows = db.execute(
        """select p.job_id, p.number, coalesce(p.unit, 'unit not known'), p.kind, p.finished_on, p.note
           from unnest(%s::bigint[]) with ordinality as wanted (job_id, place) join assist.past_job p using (job_id)
           order by wanted.place""", (ids,)).fetchall()
    return [Job(*row) for row in rows]


def find_replies(db, question, manual=None, how_many=HOW_MANY_REPLIES):
    """Kept replies of the own branch, which the row rule sees to."""
    ids = db.execute("select reply_id from assist.find_replies(%s, %s::halfvec, %s::text[], %s)",
                     (question, meaning.as_text(meaning.of_question(question)), about(db, question, manual), how_many)).fetchall()
    return read_replies(db, [key for (key,) in ids])


def read_replies(db, ids):
    rows = db.execute(
        """select r.id, r.asked, r.answer, r.units, r.replied_by, r.replied_at::date
           from unnest(%s::bigint[]) with ordinality as wanted (id, place) join assist.reply r using (id)
           order by wanted.place""", (ids,)).fetchall()
    return [Kept(*row) for row in rows]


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
