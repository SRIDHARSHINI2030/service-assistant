"""The owner's figures, compared with a separate sum over all stored questions."""

import random
import re
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from psycopg.types.json import Jsonb

from assistant import overview


@pytest.fixture(scope="module")
def asked(urls):
    """600 questions of the last 60 days at all hours, many of them close to midnight. They are deleted afterwards."""
    import psycopg
    chance = random.Random(3)
    with psycopg.connect(urls["admin"]) as db:
        people = {}
        for branch, person in db.execute("select branch_id, id from app_user where role = 'technician' order by id"):
            people.setdefault(branch, []).append(person)
        units = [title for (title,) in db.execute("select title from assist.manual order by id")] + ["Hallmere H3, 3 ton", "Mini split, 12,000 BTU"]
        for _ in range(600):
            branch = chance.randint(1, 5)
            outcome = chance.choice(["answered"] * 6 + ["unknown", "unknown", "held back", "no model", "open"])
            at = datetime.now(UTC) - timedelta(days=chance.randint(0, 60), seconds=chance.randint(0, 86_400))
            if chance.random() < 0.4:
                at = at.replace(hour=chance.choice([4, 5, 6]), minute=chance.randint(0, 59))  # around midnight in the five cities
            verdict = chance.choice([None, "helped", "wrong"]) if outcome == "answered" else None
            passed = verdict == "wrong" or outcome in ("unknown", "held back") and chance.random() < 0.9
            pages = [("page", chance.randint(1, 8), 3)] * chance.randint(1, 3)
            number, = db.execute(
                """insert into assist.question (branch_id, asked_by, asked_at, body, units, outcome, sentences, answered_at, verdict, verdict_at, passed_at, cost_usd)
                   values (%s, %s, %s, 'What is it?', %s::text[], %s, %s, %s, %s, %s, %s, %s) returning id""",
                (branch, chance.choice(people[branch]), at, chance.sample(units, chance.choice([0, 1, 1, 2])), outcome,
                 Jsonb([{"text": "It is.", "source": page, "marks": [], "heading": ""} for page in pages]) if outcome == "answered" else None,
                 at if outcome != "open" else None, verdict, verdict and at, at if passed else None, chance.choice([None, round(chance.random() / 100, 6)]))).fetchone()
            if passed and chance.random() < 0.6:
                db.execute("""insert into assist.reply (question_id, branch_id, replied_by, body, kept, asked, answer) values (%s, %s, %s, 'So.', %s, 'x', 'x')""",
                           (number, branch, people[branch][0], chance.random() < 0.5))
        db.commit()
        yield
        db.execute("delete from assist.question")
        db.commit()


def separate_sum(db, first, last):
    """The same figures, counted in Python from the plain rows. Nothing of db/107_overview.sql is used."""
    zones = {key: ZoneInfo(zone) for key, zone in db.execute("select id, time_zone from branch")}
    replied = {number for (number,) in db.execute("select question_id from assist.reply")}
    figures, gaps, helped = {branch: Counter() for branch in zones}, Counter(), Counter()
    titles = dict(db.execute("select id, title from assist.manual").fetchall())
    for number, branch, at, outcome, verdict, passed, cost, units, sentences in db.execute(
            "select id, branch_id, asked_at, outcome::text, verdict, passed_at, cost_usd, units, sentences from assist.question"):
        if not first <= at.astimezone(zones[branch]).date() <= last:
            continue
        count = figures[branch]
        count["asked"] += 1
        count["cost_usd"] += cost or 0
        count["answered"] += outcome == "answered"
        count["replied"] += number in replied
        count["waiting"] += bool(passed) and number not in replied
        count["left_open"] += outcome != "answered" and not passed
        count["wrong"] += verdict == "wrong"
        count["helped"] += verdict == "helped"
        if outcome in ("unknown", "held back"):
            gaps.update(units or [""])
        helped.update({titles[one["source"][1]] for one in sentences or []})
    return figures, gaps, helped


@pytest.mark.parametrize("days", [(0, 0), (1, 1), (6, 0), (30, 0), (45, 15), (9999, 0), (-1, -5)])
def test_the_figures_agree_with_a_separate_sum(asked, as_person, admin, days):
    today = datetime.now(UTC).date()
    first, last = today - timedelta(days=days[0]), today - timedelta(days=days[1])
    shown = overview.figures(as_person("owner@example.com"), first, last)
    figures, gaps, helped = separate_sum(admin, first, last)
    for branch, count in zip(shown["branches"], figures.values(), strict=True):
        assert {name: branch[name] for name in overview.SUMS} == {name: count[name] for name in overview.SUMS}, branch["name"]
    assert shown["total"] == {name: sum(count[name] for count in figures.values()) for name in overview.SUMS}
    assert {unit: count for unit, count, _ in shown["gaps"]} == dict(gaps)
    assert {unit for unit, _, without in shown["gaps"] if without and unit} <= {"Hallmere H3, 3 ton", "Mini split, 12,000 BTU"}
    assert {title: count for _, title, count in shown["helped"] if count} == dict(helped)


def test_the_lists_behind_the_numbers_have_as_many_questions(asked, as_person):
    db = as_person("owner@example.com")
    first, last = date(2000, 1, 1), date(2100, 1, 1)
    figures = overview.figures(db, first, last)
    for place, branch in enumerate(figures["branches"], 1):
        for what, name in (("", "asked"), ("answered", "answered"), ("replied", "replied"), ("waiting", "waiting"), ("open", "left_open"), ("wrong", "wrong")):
            assert len(overview.asked(db, first, last, place, what)) == branch[name], (branch["name"], what)


def test_the_page_shows_the_same_numbers(asked, visitor, as_person):
    client = visitor("owner@example.com")
    text = " ".join(re.sub(r"<[^>]+>", " ", client.get("/overview?period=all").text).split())
    total = overview.figures(as_person("owner@example.com"), date(2000, 1, 1), date(2100, 1, 1))["total"]
    assert total["asked"] == 600
    assert (f"All {total['asked']} {total['answered']} {total['replied']} {total['waiting']} {total['left_open']} {total['wrong']} {total['helped']} "
            f"${total['cost_usd']:.2f}") in text
    assert f"{round(100 * total['answered'] / 600)}% answered by the assistant" in text or f"answered by the assistant {round(100 * total['answered'] / 600)}%" in text
    for path in ("/asked?period=all&what=wrong", "/asked?period=nothing&branch=x&what=y&unit=z", "/leads"):
        assert client.get(path).status_code == 200


@pytest.mark.parametrize("email", ["technician1.nashville@example.com", "dispatcher1.nashville@example.com"])
def test_nobody_else_sees_the_figures(visitor, email):
    client = visitor(email)
    for path in ("/overview", "/asked", "/asked/1", "/leads"):
        assert client.get(path).status_code == 403
