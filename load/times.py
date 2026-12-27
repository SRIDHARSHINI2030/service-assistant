"""How long the searches of the load test took, measured by the assistant and stored with every question.

    python -m load.times
    python -m load.times --delete    and takes the questions of the load test out again
"""

import sys

import psycopg

from assistant.settings import setting


def main():
    with psycopg.connect(setting("DATABASE_ADMIN_URL")) as db:
        many, middle, most, longest, jobs = db.execute(
            """select count(*), percentile_cont(0.5) within group (order by search_ms), percentile_cont(0.95) within group (order by search_ms),
                      max(search_ms), (select count(*) from assist.past_job) from assist.question""").fetchone()
        if not many:
            raise SystemExit("No question is stored.")
        print(f"{many:,} searches with {jobs:,} past jobs stored: middle {middle:.0f} ms, 95 of 100 under {most:.0f} ms, longest {longest} ms")
        for outcome, count in db.execute("select outcome::text, count(*) from assist.question group by 1 order by 2 desc"):
            print(f"  {outcome:10} {count:6,}")
        for why, count in db.execute("select why, count(*) from assist.question where outcome = 'no model' group by 1"):
            print(f"    {why} {count}")
        if "--delete" in sys.argv:
            db.execute("truncate assist.question, assist.lead cascade")


if __name__ == "__main__":
    main()
