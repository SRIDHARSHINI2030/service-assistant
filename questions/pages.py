"""The search of the assistant on the questions, to set beside plain keyword search.

    python -m questions.pages            the open questions with an answer in a manual
    python -m questions.pages closed     the closed ones, only for the final report
"""

import csv
import sys
import time

import psycopg

from assistant.search import find
from assistant.settings import ROOT, setting


def main(name):
    with open(ROOT / "questions" / f"{name}.csv", encoding="utf-8", newline="") as file:
        rows = [row for row in csv.DictReader(file) if row["kind"] == "manual"]
    with psycopg.connect(setting("DATABASE_ADMIN_URL")) as db:
        ids = dict(db.execute("select short, id from assist.manual").fetchall())
        find(db, "warm up")
        places, times, later = [], [], []
        for row in rows:
            right = {(ids[row["about"]], label) for label in row["source"].split(", ")}
            start = time.perf_counter()
            found = find(db, row["question"], how_many=20)
            times.append((time.perf_counter() - start) * 1000)
            places.append(next((n for n, page in enumerate(found, 1) if (page.manual_id, page.label) in right), None))
            if not places[-1] or places[-1] > 8:
                later.append(f"{row['id']} at {places[-1] or 'none'}")
    print(f"{len(rows)} questions with an answer in a manual, each names its unit")
    for limit in (1, 3, 5, 8, 20):
        count = sum(n is not None and n <= limit for n in places)
        print(f"  right page among the first {limit:<3} {count:3}   {count / len(rows):.0%}")
    print(f"Not among the first 8: {', '.join(later) or 'none'}")
    print(f"Time for one search: middle {sorted(times)[len(times) // 2]:.0f} ms, slowest {max(times):.0f} ms")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "open")
