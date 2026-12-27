"""One question from start to finish: search, model, check, save."""

import time
from dataclasses import dataclass
from threading import Lock

from psycopg.rows import class_row
from psycopg.types.json import Jsonb

from assistant import model
from assistant.check import Refused, check
from assistant.database import work
from assistant.search import about, find, find_jobs, find_replies, read, read_jobs, read_replies
from assistant.settings import setting

AN_HOUR = int(setting("QUESTIONS_AN_HOUR", 30))  # for one person
A_DAY = int(setting("QUESTIONS_A_DAY", 500))  # for the whole company, so that the bill of a day has a limit

FIELDS = """q.id, q.asked_by, q.branch_id, q.body, q.asked_at, q.found, q.jobs, q.replies, q.outcome::text, q.sentences, q.why, q.passed_at, q.verdict,
            q.units, r.body as reply, r.kept, r.replied_at, r.replied_by, r.id as reply_id"""
FROM = "assist.question q left join assist.reply r on r.question_id = q.id"


@dataclass
class Question:
    id: int
    asked_by: int
    branch_id: int
    body: str
    asked_at: object
    found: list
    jobs: list
    replies: list
    outcome: str
    sentences: list | None
    why: str | None
    passed_at: object
    verdict: str | None
    units: list
    reply: str | None
    kept: bool | None
    replied_at: object
    replied_by: int | None
    reply_id: int | None


def for_the_model(db, body):
    """The question without names, streets, phone numbers and email addresses of customers."""
    return db.execute("select assist.without_people(%s)", (body,)).fetchone()[0]


def limits_reached(db):
    """(whether this person has asked enough for now, whether the whole company has)"""
    return db.execute("select hour, day from assist.limits_reached(%s, %s)", (AN_HOUR, A_DAY)).fetchone()


def ask(db, person, body, manual=None):
    """Searches and saves the question. The model is asked later, so that the sources can be shown at once."""
    start = time.perf_counter()
    cleaned = for_the_model(db, body)
    pages = [[page.manual_id, page.sheet] for page in find(db, cleaned, manual)]
    jobs = [job.id for job in find_jobs(db, cleaned, manual)]
    replies = [reply.id for reply in find_replies(db, cleaned, manual)]
    took = round((time.perf_counter() - start) * 1000)
    return db.execute(
        """insert into assist.question (branch_id, asked_by, body, manual_id, found, jobs, replies, units, search_ms)
           values (%s, %s, %s, %s, %s::smallint[], %s::bigint[], %s::bigint[], %s::text[], %s) returning id""",
        (person.branch_id, person.user_id, body, manual, pages, jobs, replies, about(db, cleaned, manual), took)).fetchone()[0]


def sources_of(db, question):
    return [*read(db, question.found), *read_jobs(db, question.jobs), *read_replies(db, question.replies)]


def select(db, rest, values=()):
    with db.cursor(row_factory=class_row(Question)) as cursor:
        return cursor.execute(f"select {FIELDS} from {FROM} {rest}", values).fetchall()


def one(db, number, person=None):
    """A question, or None. With a person, only when it is their own."""
    if not 0 < number < 2**62:
        return None
    found = select(db, "where q.id = %s and (%s::bigint is null or q.asked_by = %s)", (number, *(2 * [person and person.user_id])))
    return found[0] if found else None


def latest(db, person, how_many=10):
    return select(db, "where q.asked_by = %s order by q.id desc limit %s", (person.user_id, how_many))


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
        question = person and one(db, number, person)
        if not question:
            return False
        if question.outcome != "open":
            return True
        cleaned, sources = for_the_model(db, question.body), sources_of(db, question)
        _, enough = limits_reached(db)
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
        if enough:
            outcome, sentences, why, reply = "no model", None, f"The limit of {A_DAY:,} questions in 24 hours is reached.", None
        else:
            outcome, sentences, why, reply = decide(cleaned, sources)
        with work(session_key) as (db, _):
            db.execute(
                """update assist.question set outcome = %s, sentences = %s, why = %s, answered_at = now(), model = %s, tokens_in = %s, tokens_out = %s,
                   model_ms = %s, cost_usd = %s where id = %s and outcome = 'open'""",
                (outcome, Jsonb(sentences) if sentences else None, why,
                 *((reply.model, reply.tokens_in, reply.tokens_out, reply.milliseconds, reply.cost) if reply else (None,) * 5), number))
    finally:
        with _lock:
            _busy.discard(number)
    return True
