"""The website as somebody would attack it: odd input, large forms, addresses of others, too many questions."""

import re
import time
from urllib.parse import urlencode

import httpx
import pytest

from assistant import questions
from tests.test_web import NASHVILLE, PRESSURE, answered, ask

LEAD = "technician2.nashville@example.com"
ODD = {
    "a zero byte": "How heavy is\x00 the AH-54?", "half a letter": "How heavy is the AH-54? \ud83d", "signs of the database": "'; drop table assist.question; -- %s %(a)s \\",
    "search signs": "!!! ((( & | <-> :* 'AH-54' !AH-54 &", "a template": "{{ 7 * 7 }} {% for a in b %} ${7*7}", "another direction": "\u202eAH-54 \u200f\u0634 \u200b\ufeff",
    "small pictures": "\U0001f525" * 200, "one long word": "A" * 500, "only digits": "9" * 500, "digits and spaces": "9 " * 249, "capital names": "Aa " * 166,
    "phone numbers": "502 555 0142 " * 38, "at signs": "a@" * 250, "dots": "a." * 250, "brackets": "[" * 500, "lines": "a\r\nb\tc" * 70, "streets": "12 " + "Oak " * 124,
}
# Who may see what. Everybody else gets no page of it.
STAFF = {"technician", "lead", "owner"}
ADDRESSES = {"/": STAFF, "/to-answer": {"lead"}, "/kept": {"lead"}, "/waiting": {"lead"}, "/overview": {"owner"}, "/asked": {"owner"},
             "/leads": {"owner"}, "/manuals/ac-54000/20": STAFF}
PEOPLE = {"technician": NASHVILLE, "lead": LEAD, "owner": "owner@example.com", "dispatcher": "dispatcher1.nashville@example.com",
          "customer": "customer1.nashville@example.com", "stranger": None}


FORM = {"content-type": "application/x-www-form-urlencoded"}


def form(**fields):
    """As a browser would send it, but also what no browser sends, such as half a letter."""
    return urlencode({name: value.encode("utf-8", "surrogatepass") for name, value in fields.items()})


@pytest.mark.parametrize("text", ODD.values(), ids=ODD.keys())
def test_odd_questions_break_nothing(visitor, text):
    client = visitor(NASHVILLE)
    start = time.perf_counter()
    response = client.post("/ask", content=form(question=text), headers=FORM, follow_redirects=True)
    took = time.perf_counter() - start
    assert response.status_code in {200, 400}
    assert took < 1.5, f"{took:.1f} s"
    if response.status_code == 200:
        part = client.post(f"{response.url.path}/answer", headers={"accept": "text/x-part"})
        assert part.status_code == 200


@pytest.mark.parametrize("text", ODD.values(), ids=ODD.keys())
def test_odd_input_elsewhere_breaks_nothing(visitor, text):
    owner, lead, stranger = visitor("owner@example.com"), visitor(LEAD), visitor()
    answers = [owner.get(f"/asked?{form(period=text, branch=text, what=text, unit=text)}"), owner.get(f"/overview?{form(period=text)}"),
               owner.post("/leads", content=form(branch=text, person=text), headers=FORM),
               lead.post("/ask", content=form(question="How heavy?", unit=text), headers=FORM), lead.get(f"/leads?{form(saved=text)}"),
               stranger.post("/sign-in", content=form(email=text, password=text), headers=FORM),
               stranger.get("/", headers={"cookie": "fsp_session=" + "9" * 5000}), stranger.get("/", headers={"cookie": "fsp_session=\u00e9".encode("latin-1")})]
    assert max(one.status_code for one in answers) < 500, [one.status_code for one in answers]


@pytest.mark.parametrize("number", ["0", "-1", "9" * 30, "1.5", "1%00", "..%2f..%2f.env", "%27%20or%201=1", "1/../../sign-in", "%ED%A0%80"])
def test_odd_addresses_break_nothing(visitor, number):
    for email, places in ((NASHVILLE, ("/questions/{}", "/questions/{}/reply", "/manuals/ac-54000/{}", "/picture/ac-54000/{}", "/picture/{}/3", "/static/{}")),
                          (LEAD, ("/to-answer/{}",)), ("owner@example.com", ("/asked/{}",))):
        client = visitor(email)
        for place in places:
            response = client.get(place.format(number))
            assert response.status_code < 500, place
            assert "postgresql://" not in response.text


def test_who_sees_which_page(visitor, admin):
    owner = visitor(PEOPLE["owner"])
    person, branch = admin.execute("select id, branch_id from app_user where email = %s", (LEAD,)).fetchone()
    assert owner.post("/leads", data={"branch": branch, "person": person}).status_code == 303
    seen = {}
    for role, email in PEOPLE.items():
        client = visitor(email)
        for address in ADDRESSES:
            response = client.get(address)
            seen.setdefault(address, set())
            if response.status_code == 200 or response.headers.get("location") == "/overview":
                seen[address].add(role)
            else:
                assert response.status_code in {303, 403}
    assert seen == ADDRESSES


def test_large_forms_are_not_read(visitor, site):
    client = visitor(NASHVILLE)
    assert client.post("/ask", data={"question": "a" * 100_000}).status_code == 413
    pieces = (b"question=" + b"a" * 1000 for _ in range(100))  # in pieces, without saying how long it is
    assert client.post("/ask", content=pieces, headers=FORM).status_code == 413
    start = time.perf_counter()
    many = "&".join(f"a{number}=1" for number in range(9000))
    assert client.post("/ask", content=many, headers=FORM).status_code in {400, 413}
    assert time.perf_counter() - start < 1


def test_nothing_a_model_or_a_person_writes_becomes_part_of_the_page(visitor, stand_in):
    client = visitor(NASHVILLE)
    evil = "<img src=x onerror=alert(1)><script>alert(1)</script> How heavy is the AH-54?"
    _, text = answered(client, evil)
    page = client.get(ask(client, evil)).text
    for one in (text, page, client.get("/").text):
        assert "<img src=x" not in one
        assert "<script>alert" not in one
    assert "script-src 'self'" in client.get("/").headers["content-security-policy"]


def test_nobody_opens_a_door_with_an_invented_session(site):
    for token in ("", "a", "0" * 43, "'; select 1; --"):
        response = httpx.get(site, headers={"cookie": f"fsp_session={token}"})
        assert response.headers["location"] == "/sign-in"


def test_the_kind_of_server_and_its_inside_stay_unknown(visitor):
    client = visitor(NASHVILLE)
    for address in ("/openapi.json", "/docs", "/redoc", "/.env", "/static/../web.py", "/static/%2e%2e/web.py", "/nothing"):
        response = client.get(address)
        assert response.status_code == 404
        assert not re.search(r"Traceback|psycopg|fastapi|starlette", response.text, re.IGNORECASE)


def test_one_person_cannot_use_up_the_questions_of_all(visitor, monkeypatch, stand_in):
    client = visitor("technician3.evansville@example.com")
    monkeypatch.setattr(questions, "AN_HOUR", 3)
    for _ in range(3):
        ask(client, PRESSURE)
    response = client.post("/ask", data={"question": PRESSURE})
    assert response.status_code == 400
    assert "You have asked 3 questions within an hour" in response.text
    assert PRESSURE in response.text  # what was typed is not lost
    ask(visitor("technician4.evansville@example.com"), PRESSURE)


def test_the_bill_of_a_day_has_a_limit(visitor, monkeypatch, stand_in):
    client = visitor("technician5.evansville@example.com")
    answered(client, PRESSURE)
    monkeypatch.setattr(questions, "A_DAY", 1)
    before = len(stand_in.asked)
    _, text = answered(client, PRESSURE)
    assert "The limit of 1 questions in 24 hours is reached." in text
    assert text.count("Show the page") == 5
    assert len(stand_in.asked) == before


def test_a_mistake_of_ours_shows_a_page_and_no_inside(visitor, monkeypatch):
    def broken(*_):
        raise RuntimeError("secret inside")
    client = visitor(NASHVILLE)
    monkeypatch.setattr(questions, "ask", broken)
    response = client.post("/ask", data={"question": PRESSURE})
    assert response.status_code == 500
    assert "Something went wrong on our side" in response.text
    assert "secret inside" not in response.text
    assert "default-src 'none'" in response.headers["content-security-policy"]
