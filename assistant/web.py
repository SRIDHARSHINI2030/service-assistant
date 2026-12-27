"""The pages of the assistant.

    uvicorn assistant.web:app --port 8400
"""

import hashlib
import logging
import secrets
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import psycopg
from fastapi import FastAPI, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from assistant import meaning, overview, passwords, questions, warnings
from assistant.database import work
from assistant.picture import draw
from assistant.search import read
from assistant.settings import setting

HERE = Path(__file__).parent
SAFE = setting("SECURE_COOKIE", "yes") != "no"  # "no" is for work on one's own computer, without https
COOKIE = "__Host-fsp_session" if SAFE else "fsp_session"  # the cookie of the platform: signed in there is signed in here
HOURS = 12
LARGEST = 64 * 1024  # bytes of a form. The longest reply has 2,000 characters
RULES = ("default-src 'none'; img-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; form-action 'self'; "
         "frame-ancestors 'none'; base-uri 'none'")

log = logging.getLogger("assistant")
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, max_body_size=LARGEST)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
pages = Jinja2Templates(directory=HERE / "pages")
pages.env.trim_blocks = pages.env.lstrip_blocks = True


def key_of(token):
    """The database keeps only this hash, so a stolen copy of it cannot be used to sign in."""
    return hashlib.sha256(token.encode()).hexdigest()


def session_key(request):
    token = request.cookies.get(COOKIE)
    return key_of(token) if token else None


class SignInFirst(Exception):
    pass


@app.exception_handler(SignInFirst)
def to_sign_in(request, _):
    return RedirectResponse("/sign-in", 303)


@app.exception_handler(HTTPException)
@app.exception_handler(404)
def not_there(request, fault):
    text = fault.detail if fault.status_code != 404 else "This page does not exist, or it is not yours to see."
    return pages.TemplateResponse(request, "fault.html", {"text": text}, status_code=fault.status_code)


@app.exception_handler(psycopg.DataError)
def not_readable(request, fault):
    """Input that the database cannot store, such as a zero byte. No person types that."""
    log.warning("Input refused by the database: %s", fault)
    return pages.TemplateResponse(request, "fault.html", {"text": "The assistant cannot read this input."}, status_code=400)


@app.exception_handler(Exception)
def our_mistake(request, _):
    """The server writes the reason into its log. The page only says that it did not work."""
    return with_safety_headers(request, pages.TemplateResponse(
        request, "fault.html", {"text": "Something went wrong on our side. Please try again in a moment, or ask a colleague."}, status_code=500))


@app.middleware("http")
async def every_request(request: Request, call_next):
    # A form on another website must not be able to send something in the name of the person signed in.
    if request.method == "POST":
        origin = request.headers.get("origin")
        if not origin or urlsplit(origin).netloc != request.headers.get("host"):
            return Response("This form was sent from another website.", 403, media_type="text/plain")
    return with_safety_headers(request, await call_next(request))


def with_safety_headers(request, response):
    response.headers["Content-Security-Policy"] = RULES
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    if SAFE:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if not request.url.path.startswith(("/static/", "/picture/")):
        response.headers["Cache-Control"] = "no-store"
    return response


def technician(person):
    if not person:
        raise SignInFirst
    if person.role != "technician":
        raise HTTPException(403, "This page is for technicians.")
    return person


def owner(person):
    if not person:
        raise SignInFirst
    if person.role != "owner":
        raise HTTPException(403, "This page is for the owner.")
    return person


def staff(person):
    if not person:
        raise SignInFirst
    if person.role not in {"technician", "owner"}:
        raise HTTPException(403, "The assistant is for technicians and the owner.")
    return person


def lead(db, person):
    """The branch of the lead technician who is signed in."""
    technician(person)
    if not (branch := db.execute("select assist.my_lead_branch()").fetchone()[0]):
        raise HTTPException(403, "This page is for the lead technician of a branch.")
    return branch


def page_of(request, db, person, template, status=200, **more):
    """A page with the menu that belongs to the person."""
    if person.role == "owner":
        menu = [("/overview", "Overview"), ("/asked", "Questions"), ("/leads", "Lead technicians")]
    else:
        menu = []
        if db.execute("select assist.my_lead_branch()").fetchone()[0]:
            menu = [("/", "Ask"), ("/to-answer", "To answer"), ("/kept", "Kept replies")]
            more["waiting"] = waiting(db)
    return pages.TemplateResponse(request, template, {"person": person, "menu": menu, "here": request.url.path, **more}, status_code=status)


def waiting(db):
    """How many questions wait for the lead technician who is signed in."""
    return db.execute("""select count(*) from assist.question q
                         where q.passed_at is not null and q.branch_id = assist.my_lead_branch()
                           and not exists (select from assist.reply r where r.question_id = q.id)""").fetchone()[0]


def manuals(db):
    return db.execute("select id, title, unit from assist.manual order by title").fetchall()


def day(moment):
    return f"{moment:%b} {moment.day}, {moment.year}"


def clock(moment, zone=None):
    moment = moment.astimezone(zone) if zone else moment
    return f"{day(moment)}, {moment.hour % 12 or 12}:{moment:%M %p}"


pages.env.filters |= {"day": day, "clock": clock, "beginning": warnings.beginning}


def names_of(db, people):
    return dict(db.execute("select * from assist.names(%s)", (list({one for one in people if one}),)).fetchall())


def zone_of(db, branch):
    return ZoneInfo(db.execute("select time_zone from branch where id = %s", (branch,)).fetchone()[0])


def content_of(db, question):
    """All that the pages of a question show, whoever looks at it."""
    found = {source.key: source for source in questions.sources_of(db, question)}
    sentences = question.sentences or []
    used = list(dict.fromkeys(tuple(one["source"]) for one in sentences))
    used_pages = [(found[key], [one["heading"] for one in sentences if tuple(one["source"]) == key]) for key in used if key[0] == "page"]
    others = [source for key, source in found.items() if key not in used and key[0] == "page"][:3 if used else 5]
    writers = [source.replied_by for key, source in found.items() if key[0] == "reply"]
    return {
        "question": question, "others": others, "sources": [found.get(key) for key in used], "warnings": warnings.for_answer(db, used_pages),
        "source_of": lambda one: used.index(tuple(one["source"])) + 1,
        "heading_of": lambda source: next(one["heading"] for one in sentences if tuple(one["source"]) == source.key),
        "names": names_of(db, [question.asked_by, question.replied_by, *writers]), "zone": zone_of(db, question.branch_id)}


# The technician who asks


@app.get("/", response_class=HTMLResponse)
def start(request: Request):
    with work(session_key(request)) as (db, person):
        if staff(person).role == "owner":
            return RedirectResponse("/overview", 303)
        return page_of(request, db, person, "ask.html", manuals=manuals(db), latest=questions.latest(db, person))


@app.post("/ask")
def ask(request: Request, question: str = Form(""), unit: str = Form("")):
    body = " ".join(question.split())
    with work(session_key(request)) as (db, person):
        technician(person)
        known = manuals(db)
        fault = "Please write your question." if len(body) < 3 else "Please keep it under 500 characters." if len(body) > 500 else None
        if not fault and questions.limits_reached(db)[0]:
            fault = f"You have asked {questions.AN_HOUR} questions within an hour. Please wait a little, or ask a colleague."
        if fault:
            return page_of(request, db, person, "ask.html", 400, manuals=known, latest=questions.latest(db, person), body=question, unit=unit, fault=fault)
        chosen = int(unit) if unit in {str(key) for key, *_ in known} else None
        number = questions.ask(db, person, body, chosen)
    return RedirectResponse(f"/questions/{number}", 303)


def own_question(db, person, number):
    question = questions.one(db, number, technician(person))
    if not question:
        raise HTTPException(404)
    return question


def result(request, db, person, number, template):
    technician(person)
    lead_person = db.execute("select * from assist.my_lead()").fetchone()
    phone = db.execute("select phone from branch where id = %s", (person.branch_id,)).fetchone()[0]
    return page_of(request, db, person, template, **content_of(db, own_question(db, person, number)), lead_person=lead_person, phone=phone)


@app.get("/questions/{number}", response_class=HTMLResponse)
def question_page(request: Request, number: int):
    with work(session_key(request)) as (db, person):
        return result(request, db, person, number, "question.html")


def part_or_page(request, key, number):
    """After a button: the part of the page that changes, when a script asked. Otherwise the whole page again."""
    if request.headers.get("accept") != "text/x-part":
        return RedirectResponse(f"/questions/{number}", 303)
    with work(key) as (db, person):
        return result(request, db, person, number, "answer.html")


@app.post("/questions/{number}/answer")
def answer(request: Request, number: int):
    """Asks the model. The page calls this by itself. Without scripts, a button does it."""
    key = session_key(request)
    if not questions.answer(key, number):
        raise HTTPException(404)
    return part_or_page(request, key, number)


@app.get("/questions/{number}/reply")
def reply_yet(request: Request, number: int):
    """What the page asks every few seconds while the question is with the lead technician."""
    key = session_key(request)
    with work(key) as (db, person):
        if not own_question(db, person, number).reply:
            return Response(status_code=204)
    return part_or_page(request, key, number)


@app.post("/questions/{number}/{what}")
def after_the_answer(request: Request, number: int, what: str):
    calls = {"helped": "select assist.judge(%s, 'helped')", "wrong": "select assist.judge(%s, 'wrong')", "pass-on": "select assist.pass_on(%s)",
             "again": "select assist.ask_again(%s)"}
    if what not in calls:
        raise HTTPException(404)
    key = session_key(request)
    with work(key) as (db, person):
        own_question(db, person, number)
        db.execute(calls[what], (number,))
    return part_or_page(request, key, number)


# The lead technician


@app.get("/waiting")
def how_many_wait(request: Request):
    with work(session_key(request)) as (db, person):
        lead(db, person)
        return JSONResponse({"waiting": waiting(db)})


@app.get("/to-answer", response_class=HTMLResponse)
def to_answer(request: Request):
    with work(session_key(request)) as (db, person):
        branch = lead(db, person)
        open_ones = questions.select(db, "where q.passed_at is not null and q.branch_id = %s and r.id is null order by q.passed_at, q.id", (branch,))
        done = questions.select(db, "where q.passed_at is not null and q.branch_id = %s and r.id is not null order by r.replied_at desc limit 10", (branch,))
        return page_of(request, db, person, "to-answer.html", open_ones=open_ones, done=done, zone=zone_of(db, branch),
                       names=names_of(db, [one.asked_by for one in [*open_ones, *done]]))


def for_the_lead(db, person, number):
    branch = lead(db, person)
    question = questions.one(db, number)
    if not question or question.branch_id != branch or not question.passed_at:
        raise HTTPException(404)
    return question


@app.get("/to-answer/{number}", response_class=HTMLResponse)
def one_to_answer(request: Request, number: int):
    with work(session_key(request)) as (db, person):
        return page_of(request, db, person, "reply.html", **content_of(db, for_the_lead(db, person, number)))


@app.post("/to-answer/{number}")
def send_reply(request: Request, number: int, reply: str = Form(""), keep: str = Form("")):
    body = "\n".join(" ".join(line.split()) for line in reply.strip().splitlines())
    with work(session_key(request)) as (db, person):
        question = for_the_lead(db, person, number)
        fault = "Please write your reply." if len(body) < 2 else "Please keep it under 2,000 characters." if len(body) > 2000 else None
        if fault:
            return page_of(request, db, person, "reply.html", 400, **content_of(db, question), written=reply, keep=keep, fault=fault)
        cleaned = questions.for_the_model(db, f"{question.body}\n{body}")
        db.execute("select assist.reply_to(%s, %s, %s, %s::halfvec)", (number, body, bool(keep), meaning.as_text(meaning.of_question(cleaned))))
    return RedirectResponse("/to-answer", 303)


@app.get("/kept", response_class=HTMLResponse)
def kept(request: Request):
    with work(session_key(request)) as (db, person):
        branch = lead(db, person)
        replies = questions.select(db, "where r.kept and q.branch_id = %s order by r.replied_at desc", (branch,))
        return page_of(request, db, person, "kept.html", replies=replies, zone=zone_of(db, branch))


@app.post("/kept/{number}/stop")
def stop_keeping(request: Request, number: int):
    with work(session_key(request)) as (db, person):
        lead(db, person)
        if not 0 < number < 2**62 or not db.execute("select assist.stop_keeping(%s)", (number,)).fetchone()[0]:
            raise HTTPException(404)
    return RedirectResponse("/kept", 303)


# The owner


PERIODS = {"month": "This month", "before": "Last month", "week": "Last 7 days", "all": "All"}


def span(period, today):
    """(first day, last day) of a period."""
    first = today.replace(day=1)
    if period == "before":
        last = first - timedelta(days=1)
        return last.replace(day=1), last
    return {"month": first, "week": today - timedelta(days=6)}.get(period, date(2000, 1, 1)), today


@app.get("/overview", response_class=HTMLResponse)
def overview_page(request: Request, period: str = "month"):
    with work(session_key(request)) as (db, person):
        owner(person)
        period = period if period in PERIODS else "month"
        first, last = span(period, overview.today(db))
        return page_of(request, db, person, "overview.html", periods=PERIODS, period=period, first=first, last=last, **overview.figures(db, first, last))


@app.get("/asked", response_class=HTMLResponse)
def asked(request: Request, period: str = "month", branch: str = "", what: str = "", unit: str = ""):
    with work(session_key(request)) as (db, person):
        owner(person)
        period = period if period in PERIODS else "month"
        what = what if what in overview.KINDS else ""
        first, last = span(period, overview.today(db))
        branches = db.execute("select id, name, time_zone from branch order by id").fetchall()
        chosen = int(branch) if branch in {str(key) for key, *_ in branches} else None
        rows = overview.asked(db, first, last, chosen, what, unit)
        return page_of(request, db, person, "asked.html", periods=PERIODS, period=period, branches=branches, branch=chosen, what=what, unit=unit,
                       kinds=overview.KINDS, questions=rows, most=overview.MOST, names=names_of(db, [one.asked_by for one in rows]),
                       zones={key: ZoneInfo(zone) for key, _, zone in branches}, branch_names={key: name for key, name, _ in branches})


@app.get("/asked/{number}", response_class=HTMLResponse)
def one_asked(request: Request, number: int):
    with work(session_key(request)) as (db, person):
        owner(person)
        question = questions.one(db, number)
        if not question:
            raise HTTPException(404)
        more = db.execute("""select b.name as branch, q.model, q.tokens_in, q.tokens_out, q.cost_usd, q.search_ms, q.model_ms
                             from assist.question q join branch b on b.id = q.branch_id where q.id = %s""", (number,)).fetchone()
        return page_of(request, db, person, "one-asked.html", **content_of(db, question), more=more)


@app.get("/leads", response_class=HTMLResponse)
def leads(request: Request, saved: str = ""):
    with work(session_key(request)) as (db, person):
        owner(person)
        rows = db.execute("""select b.id, b.name, l.user_id,
                                    (select jsonb_agg(jsonb_build_array(u.id, u.name) order by u.name) from app_user u
                                     where u.branch_id = b.id and u.role = 'technician' and u.active)
                             from branch b left join assist.lead l on l.branch_id = b.id order by b.id""").fetchall()
        return page_of(request, db, person, "leads.html", branches=rows, saved=saved)


@app.post("/leads")
def name_lead(request: Request, branch: int = Form(0), person_id: int = Form(0, alias="person")):
    with work(session_key(request)) as (db, person):
        owner(person)
        if not (0 < branch < 1000 and 0 < person_id < 2**62 and db.execute("select assist.name_lead(%s::smallint, %s)", (branch, person_id)).fetchone()[0]):
            raise HTTPException(400, "Please choose a technician of this branch.")
    return RedirectResponse(f"/leads?saved={branch}", 303)


# The manuals


def manual_page(db, short, sheet):
    place = db.execute("select p.manual_id, p.sheet from assist.page p join assist.manual m on m.id = p.manual_id where m.short = %s and p.sheet = %s",
                       (short, sheet)).fetchall() if 0 < sheet < 10_000 else []
    if not place:
        raise HTTPException(404)
    return read(db, place)[0]


@app.get("/manuals/{short}/{sheet}", response_class=HTMLResponse)
def show_page(request: Request, short: str, sheet: int, question: int = 0, large: bool = False):
    with work(session_key(request)) as (db, person):
        staff(person)
        page = manual_page(db, short, sheet)
        asked = questions.one(db, question)
        marks = [box for one in (asked.sentences or [] if asked else []) if tuple(one["source"]) == page.key for box in one["marks"]]
        last = db.execute("select max(sheet) from assist.page where manual_id = %s", (page.manual_id,)).fetchone()[0]
        back = None
        if asked:
            back = f"/questions/{asked.id}" if asked.asked_by == person.user_id else f"/{'asked' if person.role == 'owner' else 'to-answer'}/{asked.id}"
        return page_of(request, db, person, "manual.html", page=page, marks=marks, question=asked, back=back, large=large, last=last)


@app.get("/picture/{short}/{sheet}")
def picture(request: Request, short: str, sheet: int):
    with work(session_key(request)) as (db, person):
        staff(person)
        page = manual_page(db, short, sheet)
    try:
        return Response(draw(page.number, sheet), media_type="image/webp", headers={"Cache-Control": "private, max-age=604800"})
    except FileNotFoundError:
        log.error("The file of %s is missing. Run python -m manuals.fetch", page.number)
        raise HTTPException(404) from None


# Signing in and out


@app.get("/sign-in", response_class=HTMLResponse)
def sign_in_page(request: Request):
    with work(session_key(request)) as (_, person):
        if person:
            return RedirectResponse("/", 303)
    return pages.TemplateResponse(request, "sign-in.html", {})


@app.post("/sign-in")
def sign_in(request: Request, email: str = Form(""), password: str = Form("")):
    """The accounts, the hashes and the limit of tries are those of the platform."""
    email, address = email.strip().lower()[:200], request.client.host if request.client else ""
    with work(None) as (db, _):
        wait = db.execute("select app.may_try(%s, %s::inet)", (email, address)).fetchone()[0]
        login = db.execute("select user_id, password_hash from app.find_login(%s)", (email,)).fetchone()
    if wait:
        fault = f"Too many wrong passwords. Please wait {wait} {'minute' if wait == 1 else 'minutes'}."
    elif not passwords.right(password if len(password) <= 200 else "", login and login[1]):
        fault = "The email or the password is not right."
    else:
        token = secrets.token_urlsafe(32)
        with work(None) as (db, _):
            db.execute("select app.try_was_right(%s, %s::inet)", (email, address))
            db.execute("select app.open_session(%s::bigint, %s, %s, %s)", (login[0], key_of(token), HOURS, session_key(request)))
        response = RedirectResponse("/", 303)
        response.set_cookie(COOKIE, token, max_age=HOURS * 3600, httponly=True, samesite="lax", secure=SAFE, path="/")
        return response
    return pages.TemplateResponse(request, "sign-in.html", {"email": email, "fault": fault}, status_code=429 if wait else 400)


@app.post("/sign-out")
def sign_out(request: Request):
    if key := session_key(request):
        with work(None) as (db, _):
            db.execute("select app.close_session(%s)", (key,))
    response = RedirectResponse("/sign-in", 303)
    response.delete_cookie(COOKIE, path="/", secure=SAFE, httponly=True, samesite="lax")
    response.headers["Clear-Site-Data"] = '"cache", "storage"'  # the next person at this phone finds nothing
    return response


@app.get("/health")
def health():
    with work(None) as (db, _):
        db.execute("select 1")
    return {"works": True}
