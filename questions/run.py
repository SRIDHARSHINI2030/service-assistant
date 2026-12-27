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
import time
from collections import Counter

import psycopg

from assistant import model
from assistant.check import Refused, check
from assistant.search import find, read
from assistant.settings import ROOT, setting


def rows_of(name):
    with open(ROOT / "questions" / f"{name}.csv", encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def ask_all(db, rows, path, per_minute):
    done = {json.loads(line)["id"] for line in path.read_text(encoding="utf-8").splitlines()} if path.exists() else set()
    path.parent.mkdir(exist_ok=True)
    for row in rows:
        if row["id"] in done:
            continue
        pages = find(db, row["question"])
        for wait in (15, 30, 60, 60, 60, None):  # busy servers and the limit for a minute pass by
            start = time.monotonic()
            try:
                reply = model.ask(row["question"], pages, seconds=60)
                break
            except model.NoModel as reason:
                if wait is None:
                    print(f"Stopped at {row['id']}: {reason} Start again later, it goes on from here.")
                    return False
                time.sleep(wait)
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps({"id": row["id"], "found": [[page.manual_id, page.sheet] for page in pages], "answer": reply.answer, "model": reply.model,
                                   "tokens_in": reply.tokens_in, "tokens_out": reply.tokens_out, "ms": reply.milliseconds}, ensure_ascii=False) + "\n")
        time.sleep(max(0, 60 / per_minute - (time.monotonic() - start)))
    return True


def holds(text, facts):
    """facts: "470; hand or manual" needs 470 and one of the two words."""
    text = text.lower().replace("\u00b0", " ")
    return all(any(re.search(rf"(?<![\w.]){re.escape(one.strip().lower())}(?!\d)", text) for one in fact.split(" or ")) for fact in facts.split(";"))


def mark(db, rows, path):
    replies = {one["id"]: one for one in map(json.loads, path.read_text(encoding="utf-8").splitlines())}
    ids = {key: short for short, key in db.execute("select short, id from assist.manual").fetchall()}
    marks, by_kind, why_held, rows = Counter(), Counter(), [], [row for row in rows if row["id"] in replies]
    for row in rows:
        reply = replies[row["id"]]
        pages, text, used = read(db, reply["found"]), "I do not know.", []
        if reply["answer"].get("answered") and reply["answer"].get("sentences"):
            try:
                checked = check(reply["answer"], pages, row["question"])
                used = list(dict.fromkeys(f"{ids[pages[one.page - 1].manual_id]} {pages[one.page - 1].label}" for one in checked))
                text = f"{' '.join(one.text for one in checked)} [{', '.join(used)}]"
            except Refused as reason:
                why_held.append(f"{row['id']} {reason}")
        right_page = {f"{row['about']} {label}" for label in row["source"].split(", ")}.intersection(used)
        if not used:
            result = "right" if row["kind"] == "none" else "says it does not know"
        else:
            result = "right" if row["kind"] != "none" and right_page and holds(text, row["facts"]) else "to be read"
        marks[result] += 1
        by_kind[row["kind"], result] += 1
        print(f"{row['id']} {row['kind']:6} {result:22} {row['question']}\n     {text}")
    seconds, cost = sorted(one["ms"] / 1000 for one in replies.values()), Counter()
    for one in replies.values():
        cost["in"] += one["tokens_in"]
        cost["out"] += one["tokens_out"]
    print(f"\n{len(rows)} questions, model {', '.join({one['model'] for one in replies.values()})}")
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
    with psycopg.connect(setting("DATABASE_ADMIN_URL")) as connection:
        if options.only_mark or ask_all(connection, rows_of(options.name), target, options.per_minute):
            mark(connection, rows_of(options.name), target)
