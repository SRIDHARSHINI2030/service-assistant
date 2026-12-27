"""Puts the pages of the manuals into the database. Can be run again: a manual is replaced as a whole.

    python -m manuals.load
"""

import csv
import json
from itertools import groupby

import psycopg
from psycopg.types.json import Jsonb

from assistant.meaning import as_text
from assistant.settings import ROOT, setting
from manuals.vectors import passages, vectors


def text_of(page):
    """The text of a page, line by line. Columns are separated by " | "."""
    return "\n".join(" | ".join(piece[4] for piece in line) for _, line in groupby(page["lines"], key=lambda piece: piece[6]))


def load(db):
    with open(ROOT / "manuals" / "list.csv", encoding="utf-8", newline="") as file:
        manuals = list(csv.DictReader(file))
    count = 0
    for manual in manuals:
        (key,) = db.execute(
            """insert into assist.manual (short, number, title, unit, names)
               values (%(short)s, %(number)s, %(title)s, %(unit)s, string_to_array(%(names)s, '; '))
               on conflict (short) do update
                 set number = excluded.number, title = excluded.title, unit = excluded.unit, names = excluded.names
               returning id""", manual).fetchone()
        db.execute("delete from assist.page where manual_id = %s", (key,))
        text = (ROOT / "manuals" / "pages" / f"{manual['short']}.jsonl").read_text(encoding="utf-8")
        with db.cursor().copy("copy assist.page (manual_id, sheet, label, width, height, lines, body) from stdin") as copy:
            for page in map(json.loads, text.splitlines()):
                copy.write_row((key, page["sheet"], page["label"], *page["size"], Jsonb(page["lines"]), text_of(page)))
                count += 1
        found = passages(manual["short"])
        with db.cursor().copy("copy assist.passage (manual_id, sheet, first_line, last_line, heading, body, meaning) from stdin") as copy:
            for passage, vector in zip(found, vectors(manual["short"], found), strict=True):
                copy.write_row((key, passage.sheet, passage.first, passage.last, passage.heading, passage.text, as_text(vector)))
    return len(manuals), count


if __name__ == "__main__":
    with psycopg.connect(setting("DATABASE_ADMIN_URL")) as connection:
        print("{} manuals, {} pages".format(*load(connection)))
