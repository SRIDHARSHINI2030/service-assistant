"""The pages of the assistant.

    uvicorn assistant.web:app --port 8400
"""

import hashlib
import logging
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from psycopg.errors import NumericValueOutOfRange

from assistant import passwords, questions
from assistant.database import work
from assistant.picture import draw
from assistant.search import read, read_jobs
from assistant.settings import setting

HERE = Path(__file__).parent
SAFE = setting("SECURE_COOKIE", "yes") != "no"  # "no" is for work on one's own computer, without https
COOKIE = "__Host-fsp_session" if SAFE else "fsp_session"  # the cookie of the platform: signed in there is signed in here
HOURS = 12
RULES = ("default-src 'none'; img-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; form-action 'self'; "
         "frame-ancestors 'none'; base-uri 'none'")

log = logging.getLogger("assistant")
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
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


@app.middleware("http")
async def every_request(request: Request, call_next):
    # A form on another website must not be able to send something in the name of the person signed in.
    if request.method == "POST":
        origin = request.headers.get("origin")
        if not origin or urlsplit(origin).netloc != request.headers.get("host"):
            return Response("This form was sent from another website.", 403, media_type="text/plain")
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = RULES
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    if not request.url.path.startswith(("/static/", "/picture/")):
        response.headers["Cache-Control"] = "no-store"
    return response


def technician(person):
    if not person:
        raise SignInFirst
    if person.role != "technician":
        raise HTTPException(403, "This page is for technicians.")
    return person


def manuals(db):
    return db.execute("select id, title, unit from assist.manual order by title").fetchall()


def day(moment):
    return f"{moment:%b} {moment.day}, {moment.year}"


pages.env.filters["day"] = day


@app.get("/", response_class=HTMLResponse)
def start(request: Request):
    with work(session_key(request)) as (db, person):
        technician(person)
        return pages.TemplateResponse(request, "ask.html", {"person": person, "manuals": manuals(db), "latest": questions.latest(db)})


@app.post("/ask")
def ask(request: Request, question: str = Form(""), unit: str = Form("")):
    body = " ".join(question.split())
    with work(session_key(request)) as (db, person):
        technician(person)
        known = manuals(db)
        fault = "Please write your question." if len(body) < 3 else "Please keep it under 500 characters." if len(body) > 500 else None
        if fault:
            return pages.TemplateResponse(request, "ask.html", {
                "person": person, "manuals": known, "latest": questions.latest(db), "body": question, "unit": unit, "fault": fault}, status_code=400)
        chosen = int(unit) if unit in {str(key) for key, *_ in known} else None
        number = questions.ask(db, person, body, chosen)
    return RedirectResponse(f"/questions/{number}", 303)


def shown(request, db, number, template="question.html"):
    """The page of a question, or only the part with the answer."""
    try:
        question = questions.one(db, number)
    except NumericValueOutOfRange:
        question = None
    if not question:
        raise HTTPException(404)
    found = {source.key: source for source in [*read(db, question.found), *read_jobs(db, question.jobs)]}
    used = list(dict.fromkeys(tuple(one["source"]) for one in question.sentences or []))
    others = [source for key, source in found.items() if key not in used and key[0] == "page"][:3 if used else 5]
    return pages.TemplateResponse(request, template, {
        "question": question, "others": others, "sources": [found.get(key) for key in used],
        "source_of": lambda one: used.index(tuple(one["source"])) + 1,
        "heading_of": lambda source: next(one["heading"] for one in question.sentences if tuple(one["source"]) == source.key)})


@app.get("/questions/{number}", response_class=HTMLResponse)
def question_page(request: Request, number: int):
    with work(session_key(request)) as (db, person):
        technician(person)
        return shown(request, db, number)


@app.post("/questions/{number}/answer")
def answer(request: Request, number: int):
    """Asks the model. The page calls this by itself. Without scripts, a button does it."""
    key = session_key(request)
    if not questions.answer(key, number):
        raise HTTPException(404)
    if request.headers.get("accept") != "text/x-part":
        return RedirectResponse(f"/questions/{number}", 303)
    with work(key) as (db, person):
        technician(person)
        return shown(request, db, number, "answer.html")


def manual_page(db, short, sheet):
    place = db.execute("select p.manual_id, p.sheet from assist.page p join assist.manual m on m.id = p.manual_id where m.short = %s and p.sheet = %s",
                       (short, sheet)).fetchall() if 0 < sheet < 10_000 else []
    if not place:
        raise HTTPException(404)
    return read(db, place)[0]


@app.get("/manuals/{short}/{sheet}", response_class=HTMLResponse)
def show_page(request: Request, short: str, sheet: int, question: int = 0, large: bool = False):
    with work(session_key(request)) as (db, person):
        technician(person)
        page = manual_page(db, short, sheet)
        asked = questions.one(db, question) if 0 < question < 2**62 else None
        marks = [box for one in (asked.sentences or [] if asked else []) if tuple(one["source"]) == page.key for box in one["marks"]]
        last = db.execute("select max(sheet) from assist.page where manual_id = %s", (page.manual_id,)).fetchone()[0]
    return pages.TemplateResponse(request, "manual.html", {"page": page, "marks": marks, "question": asked, "large": large, "last": last})


@app.get("/picture/{short}/{sheet}")
def picture(request: Request, short: str, sheet: int):
    with work(session_key(request)) as (db, person):
        technician(person)
        page = manual_page(db, short, sheet)
    try:
        return Response(draw(page.number, sheet), media_type="image/webp", headers={"Cache-Control": "private, max-age=604800"})
    except FileNotFoundError:
        log.error("The file of %s is missing. Run python -m manuals.fetch", page.number)
        raise HTTPException(404) from None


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
    elif not passwords.right(password[:200], login and login[1]):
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
    return response


@app.get("/health")
def health():
    with work(None) as (db, _):
        db.execute("select 1")
    return {"works": True}
