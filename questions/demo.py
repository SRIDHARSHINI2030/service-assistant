"""Puts questions of the last four weeks into the database, for the demo and to look at the owner's page.

    python -m questions.demo

The answers are real: they are those that the model gave in a saved run of the 50 open questions. Who asked, when, the
opinions of the technicians and the replies of the lead technicians are made up. Questions that are there already stay.
"""

import csv
import random
from datetime import UTC, datetime, timedelta

import psycopg
from psycopg.types.json import Jsonb

from assistant import meaning
from assistant.model import Reply
from assistant.questions import decide, for_the_model
from assistant.search import about
from assistant.settings import ROOT, setting
from questions.run import replies_in

RUN = "open_gemini-3.5-flash-lite_8"
REPLIES = {  # to questions that neither a manual nor a past job answers. kept or not
    "O041": ("None. The UH-68G is a heater and has no refrigerant in it.", True),
    "O045": ("It does not run on natural gas. It burns gasoline or diesel fuel only, see page 1-4.", True),
    "O005": ("Smelled that once. Turn it off, take the front off and look at the heater elements. Something may lie on them.", True),
    "O015": ("I am not the weather service. Look out of the window.", False),
}


def fill(db, seed=7):
    chance = random.Random(seed)
    with open(ROOT / "questions" / "open.csv", encoding="utf-8", newline="") as file:
        rows = {row["id"]: row for row in csv.DictReader(file)}
    people = {}
    for branch, person in db.execute("select branch_id, id from app_user where role = 'technician' and active order by id"):
        people.setdefault(branch, []).append(person)
    for branch, technicians in people.items():
        db.execute("insert into assist.lead (branch_id, user_id) values (%s, %s) on conflict do nothing", (branch, technicians[0]))
    now, count = datetime.now(UTC), 0
    for n, (name, (raw, sources)) in enumerate(replies_in(db, ROOT / "questions" / "runs" / f"{RUN}.jsonl").items()):
        row = rows[name]
        branch = int(row["branch"] or n % 5 + 1)
        asked_by = chance.choice(people[branch][1:])
        asked_at = (now - timedelta(days=chance.randint(1, 26))).replace(hour=chance.randint(14, 21), minute=chance.randint(0, 59))  # in the daytime there
        reply = Reply(raw["answer"], raw["model"], raw["tokens_in"], raw["tokens_out"], raw["ms"])
        outcome, sentences, why, _ = decide(row["question"], sources, reply=reply)
        verdict = "wrong" if name == "O028" else "helped" if outcome == "answered" and chance.random() < 0.6 else None
        passed = outcome != "answered" or verdict == "wrong"
        units = about(db, row["question"])
        keys = {kind: [key[1:] for key in (source.key for source in sources) if key[0] == kind] for kind in ("page", "job")}
        number, = db.execute(
            """insert into assist.question (branch_id, asked_by, asked_at, body, found, jobs, units, outcome, sentences, why, answered_at, model, tokens_in,
                 tokens_out, search_ms, model_ms, cost_usd, verdict, verdict_at, passed_at)
               values (%s, %s, %s, %s, %s::smallint[], %s::bigint[], %s::text[], %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id""",
            (branch, asked_by, asked_at, row["question"], [list(key) for key in keys["page"]], [key for (key,) in keys["job"]], units, outcome,
             Jsonb(sentences) if sentences else None, why, asked_at + timedelta(seconds=3), reply.model, reply.tokens_in, reply.tokens_out,
             chance.randint(30, 90), reply.milliseconds, reply.cost, verdict, verdict and asked_at + timedelta(minutes=20),
             asked_at + timedelta(seconds=3) if passed else None)).fetchone()
        if name in REPLIES:
            body, keep = REPLIES[name]
            cleaned = for_the_model(db, body)
            db.execute(
                """insert into assist.reply (question_id, branch_id, replied_by, replied_at, body, kept, asked, answer, units, meaning)
                   values (%s, %s, %s, %s, %s, %s, %s, %s, %s::text[], %s::halfvec)""",
                (number, branch, people[branch][0], asked_at + timedelta(minutes=chance.randint(8, 90)), body, keep, for_the_model(db, row["question"]), cleaned,
                 units, meaning.as_text(meaning.of_question(f"{row['question']}\n{cleaned}"))))
        count += 1
    return count


if __name__ == "__main__":
    with psycopg.connect(setting("DATABASE_ADMIN_URL")) as connection:
        print(f"{fill(connection)} questions of the last four weeks")
