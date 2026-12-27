"""Plain keyword search on the questions, as the yardstick for the assistant.

    python -m questions.keywords            the 50 open questions
    python -m questions.keywords closed     the 100 closed ones, only for the final report

The words of the question are looked up in all pages with the text search of PostgreSQL, which knows that
"trips" and "tripped" belong together. Pages with more and rarer words come first. Two ways are measured:
in all manuals, and in the right manual only, as if the technician had opened it before searching.

Thirteen rankings were tried on the open questions, among them BM25. The one used here was the best.
"""

import csv
import sys

import psycopg

from assistant.settings import ROOT, setting

QUERY = """
with q as (select replace(plainto_tsquery('english', %(question)s)::text, '&', '|')::tsquery as words)
select m.short, coalesce(p.label, 'sheet ' || p.sheet)
from assist.page p join assist.manual m on m.id = p.manual_id, q
where p.words @@ q.words and (%(manual)s::text is null or m.short = %(manual)s)
order by ts_rank(p.words, q.words) desc, m.id, p.sheet
limit 20"""


def place(db, row, manual):
    """Where the first right page stands in the list, or None when it is not among the first 20."""
    right = {(row["about"], label) for label in row["source"].split(", ")}
    found = db.execute(QUERY, {"question": row["question"], "manual": manual}).fetchall()
    return next((n for n, page in enumerate(found, 1) if tuple(page) in right), None)


def main(name):
    with open(ROOT / "questions" / f"{name}.csv", encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    with psycopg.connect(setting("DATABASE_ADMIN_URL")) as db:
        asked = [row for row in rows if row["kind"] == "manual"]
        for what, manual in (("In all manuals", lambda _: None), ("In the right manual only", lambda row: row["about"])):
            places = [place(db, row, manual(row)) for row in asked]
            print(f"{what}: {len(asked)} questions with an answer in a manual")
            for limit in (1, 5, 20):
                count = sum(n is not None and n <= limit for n in places)
                print(f"  right page among the first {limit:<3} {count:3}   {count / len(asked):.0%}")
        silent = sum(not db.execute(QUERY, {"question": row["question"], "manual": None}).fetchall() for row in rows if row["kind"] == "none")
        without = sum(row["kind"] == "none" for row in rows)
        print(f"Questions without an answer: {without}. The search shows pages for {without - silent} of them and never says that it does not know.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "open")
