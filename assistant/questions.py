"""One question from start to finish: search, model, check, save."""

import time
from dataclasses import dataclass
from threading import Lock

from psycopg.rows import class_row
from psycopg.types.json import Jsonb

from assistant import model
from assistant.check import Refused, check
from assistant.database import work
from assistant.search import find, find_jobs, read, read_jobs


@dataclass
class Question:
    id: int
    body: str
    asked_at: object
    found: list
    jobs: list
    outcome: str
    sentences: list | None
    why: str | None


def for_the_model(db, body):
    """The question without names, streets, phone numbers and email addresses of customers."""
    return db.execute("select assist.without_people(%s)", (body,)).fetchone()[0]


def ask(db, person, body, manual=None):
    """Searches and saves the question. The model is asked later, so that the sources can be shown at once."""
    start = time.perf_counter()
    cleaned = for_the_model(db, body)
    pages = [[page.manual_id, page.sheet] for page in find(db, cleaned, manual)]
    jobs = [job.id for job in find_jobs(db, cleaned, manual)]
    took = round((time.perf_counter() - start) * 1000)
    return db.execute(
        """insert into assist.question (branch_id, asked_by, body, manual_id, found, jobs, search_ms)
           values (%s, %s, %s, %s, %s::smallint[], %s::bigint[], %s) returning id""",
        (person.branch_id, person.user_id, body, manual, pages, jobs, took)).fetchone()[0]


def one(db, number):
    with db.cursor(row_factory=class_row(Question)) as cursor:
        return cursor.execute("select id, body, asked_at, found, jobs, outcome::text, sentences, why from assist.question where id = %s", (number,)).fetchone()


def latest(db, how_many=10):
    with db.cursor(row_factory=class_row(Question)) as cursor:
        return cursor.execute("""select id, body, asked_at, found, jobs, outcome::text, sentences, why from assist.question
                                 order by id desc limit %s""", (how_many,)).fetchall()


def decide(question, sources, seconds=20, reply=None):
    """What becomes of a question: (outcome, sentences or None, why or None, reply of the model or None).

    A reply that is there already is only checked. The measurements use that to go on with a run that stopped.
    """
    if not sources:
        return "unknown", None, "No manual page and no past job fits this question.", None
    try:
        reply = reply or model.ask(question, sources, seconds)
    except model.NoModel as reason:
        return "no model", None, str(reason), None
    if not reply.answer.get("answered") or not reply.answer["sentences"]:
        return "unknown", None, str(reply.answer.get("missing") or "")[:500] or None, reply
    try:
        checked = check(reply.answer, sources, question)
    except Refused as reason:
        return "held back", None, str(reason)[:500], reply
    sentences = [{"text": one.text, "source": one.source.key, "marks": one.marks, "heading": one.heading} for one in checked]
    return "answered", sentences, None, reply


_busy, _lock = set(), Lock()


def answer(session_key, number):
    """Asks the model and saves what comes of it. No connection is held while the model thinks.

    False when the question does not exist for this person. Two presses on the button ask the model once.
    """
    with work(session_key) as (db, person):
        question = person and one(db, number)
        if not question:
            return False
        if question.outcome != "open":
            return True
        cleaned, sources = for_the_model(db, question.body), [*read(db, question.found), *read_jobs(db, question.jobs)]
    with _lock:
        first = number not in _busy
        _busy.add(number)
    if not first:
        for _ in range(100):
            time.sleep(0.25)
            if number not in _busy:
                break
        return True
    try:
        outcome, sentences, why, reply = decide(cleaned, sources)
        with work(session_key) as (db, _):
            db.execute(
                """update assist.question set outcome = %s, sentences = %s, why = %s, answered_at = now(), model = %s, tokens_in = %s, tokens_out = %s,
                   model_ms = %s where id = %s and outcome = 'open'""",
                (outcome, Jsonb(sentences) if sentences else None, why, *((reply.model, reply.tokens_in, reply.tokens_out, reply.milliseconds)
                                                                         if reply else (None,) * 4), number))
    finally:
        with _lock:
            _busy.discard(number)
    return True
