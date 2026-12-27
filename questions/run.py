"""Asks the model the questions and marks the answers.

    python -m questions.run open --per-minute 10
    python -m questions.run open --run 2 --only-mark

What the model says is saved as it came, one line for each question, in questions/runs/. A run that stops at the
limit of the free version goes on where it stopped when it is started again. The check and the marking work on the
saved lines, so both can be repeated without asking the model.

An answer is marked right when it holds all the facts that were written down before the assistant existed and names
a right page. "I do not know" is right when the sources hold no answer. The list has to be read by a person as well.
"""

import argparse
import csv
import json
import re
import secrets
import time
from collections import Counter
from contextlib import contextmanager

import psycopg

from assistant import model
from assistant.check import Refused, check
from assistant.database import work
from assistant.questions import for_the_model
from assistant.search import find, find_jobs, find_replies, read, read_jobs, read_replies
from assistant.settings import ROOT, setting

BRANCHES = {1: "louisville", 2: "nashville", 3: "lexington", 4: "evansville", 5: "bowlinggreen"}


def rows_of(name):
    with open(ROOT / "questions" / f"{name}.csv", encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


@contextmanager
def technician(branch):
    """The database with the rights of a technician of this branch, as the website would have it."""
    key = secrets.token_hex(32)
    with work(None) as (db, _):
        user, _ = db.execute("select * from app.find_login(%s)", (f"technician1.{BRANCHES[int(branch or 1)]}@example.com",)).fetchone()
        db.execute("select app.open_session(%s::bigint, %s, 1, null)", (user, key))
    with work(key) as (db, _):
        yield db
    with work(None) as (db, _):
        db.execute("select app.close_session(%s)", (key,))


def sources_for(db, text):
    """What the model gets: the question without customers, and the sources in their order."""
    question = for_the_model(db, text)
    return question, [*find(db, question), *find_jobs(db, question), *find_replies(db, question)]


def patiently(question, sources):
    """Waits when the servers are busy or the limit for a minute is reached. None when it does not help."""
    for wait in (15, 30, 60, 60, 60, None):
        try:
            return model.ask(question, sources, seconds=60)
        except model.NoModel as reason:
            if wait is None:
                print(f"Stopped: {reason} Start again later, it goes on from here.")
                return None
            time.sleep(wait)


def ask_all(rows, path, per_minute):
    with psycopg.connect(setting("DATABASE_ADMIN_URL")) as db:
        if db.execute("select exists (select from assist.reply where kept)").fetchone()[0]:
            raise SystemExit("There are kept replies of lead technicians. They would answer questions that are meant to have no answer. Delete them first.")
    done = {json.loads(line)["id"] for line in path.read_text(encoding="utf-8").splitlines()} if path.exists() else set()
    path.parent.mkdir(exist_ok=True)
    for row in rows:
        if row["id"] in done:
            continue
        start = time.monotonic()
        with technician(row["branch"]) as db:
            question, sources = sources_for(db, row["question"])
        reply = patiently(question, sources)
        if not reply:
            return False
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps({"id": row["id"], "found": [source.key for source in sources], "answer": reply.answer, "model": reply.model,
                                   "thinking": setting("MODEL_THINKING", model.THINKING),
                                   "tokens_in": reply.tokens_in, "tokens_out": reply.tokens_out, "ms": reply.milliseconds}, ensure_ascii=False) + "\n")
        time.sleep(max(0, 60 / per_minute - (time.monotonic() - start)))
    return True


def replies_in(db, path):
    """{id: (reply, its sources)}. The runs 1 to 3 are older than the past jobs and wrote "page" for the source."""
    replies = {}
    for reply in map(json.loads, path.read_text(encoding="utf-8").splitlines()):
        for one in reply["answer"].get("sentences") or []:
            if "page" in one:
                one["source"] = one.pop("page")
        keys = [("page", *key) if isinstance(key[0], int) else key for key in reply["found"]]
        sources = [*read(db, [key[1:] for key in keys if key[0] == "page"]), *read_jobs(db, [key[1] for key in keys if key[0] == "job"]),
                   *read_replies(db, [key[1] for key in keys if key[0] == "reply"])]
        replies[reply["id"]] = (reply, sources)
    return replies


def holds(text, facts):
    """facts: "470; hand or manual" needs 470 and one of the two words."""
    text = text.lower().replace("\u00b0", " ")
    return all(any(re.search(rf"(?<![\w.]){re.escape(one.strip().lower())}(?!\d)", text) for one in fact.split(" or ")) for fact in facts.split(";"))


def mark(db, rows, path):
    replies = replies_in(db, path)
    shorts = {key: short for short, key in db.execute("select short, id from assist.manual").fetchall()}
    special = {job: name for name, job in db.execute("select id, job_id from assist.special_job").fetchall()}
    marks, by_kind, why_held, rows = Counter(), Counter(), [], [row for row in rows if row["id"] in replies]
    for row in rows:
        reply, sources = replies[row["id"]]
        text, used = "I do not know.", []
        if reply["answer"].get("answered") and reply["answer"].get("sentences"):
            try:
                checked = check(reply["answer"], sources, row["question"])
                used = list(dict.fromkeys(f"{shorts[one.source.manual_id]} {one.source.label}" if one.source.key[0] == "page"
                                          else special.get(one.source.id, one.source.label) for one in checked))
                text = f"{' '.join(one.text for one in checked)} [{', '.join(used)}]"
            except Refused as reason:
                why_held.append(f"{row['id']} {reason}")
        right = {row["source"]} if row["kind"] == "job" else {f"{row['about']} {label}" for label in row["source"].split(", ")}
        if not used:
            result = "right" if row["kind"] == "none" else "says it does not know"
        else:
            result = "right" if row["kind"] != "none" and right & set(used) and holds(text, row["facts"]) else "to be read"
        marks[result] += 1
        by_kind[row["kind"], result] += 1
        print(f"{row['id']} {row['kind']:6} {result:22} {row['question']}\n     {text}")
    replies = [reply for reply, _ in replies.values()]
    seconds, cost = sorted(one["ms"] / 1000 for one in replies), Counter()
    for one in replies:
        cost["in"] += one["tokens_in"]
        cost["out"] += one["tokens_out"]
    print(f"\n{len(rows)} questions, model {', '.join({one['model'] for one in replies})}")
    for (kind, result), count in sorted(by_kind.items()):
        print(f"  {kind:6} {result:22} {count}")
    print(f"Held back by the check: {len(why_held)}", *why_held, sep="\n  ")
    print(f"Tokens for one question: {cost['in'] / len(replies):.0f} in, {cost['out'] / len(replies):.0f} out")
    print(f"Time of the model: middle {seconds[len(seconds) // 2]:.1f} s, 95 of 100 under {seconds[int(len(seconds) * 0.95) - 1]:.1f} s")


if __name__ == "__main__":
    options = argparse.ArgumentParser()
    options.add_argument("name", choices=["open", "closed"])
    options.add_argument("--run", type=int, default=1, help="a new number for a run after a change")
    options.add_argument("--per-minute", type=float, default=10)
    options.add_argument("--only-mark", action="store_true")
    options = options.parse_args()
    target = ROOT / "questions" / "runs" / f"{options.name}_{setting('MODEL_NAME', model.MODEL)}_{options.run}.jsonl"
    if options.only_mark or ask_all(rows_of(options.name), target, options.per_minute):
        with psycopg.connect(setting("DATABASE_ADMIN_URL")) as connection:
            mark(connection, rows_of(options.name), target)
