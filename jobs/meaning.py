"""Works out the meaning of notes that have none yet, for the search by meaning.

    python -m jobs.meaning

Run it after the past jobs were loaded, and then every few minutes. Until it has seen a new note, the job is found by
its words only. The same note is worked out once, however many jobs have it.
"""

import psycopg

from assistant import meaning
from assistant.settings import setting


def add_meaning(db, at_once=2000):
    count = 0
    while notes := [note for (note,) in db.execute(
            "select distinct note from assist.past_job where meaning is null limit %s", (at_once,))]:
        db.execute("create temp table if not exists new_meaning (note text, meaning halfvec(384)) on commit delete rows")
        with db.cursor().copy("copy new_meaning (note, meaning) from stdin") as copy:
            for note, vector in zip(notes, meaning.of_passages(notes), strict=True):
                copy.write_row((note, meaning.as_text(vector)))
        count += db.execute("update assist.past_job p set meaning = n.meaning from new_meaning n where n.note = p.note and p.meaning is null").rowcount
        db.commit()
    if count > 10_000:  # after loading: puts the jobs of a branch next to each other, which halves the time of a search
        db.execute("cluster assist.past_job using past_job_branch")
        db.execute("analyze assist.past_job")
        db.commit()
    return count


if __name__ == "__main__":
    with psycopg.connect(setting("DATABASE_ADMIN_URL")) as connection:
        print(f"{add_meaning(connection)} past jobs")
