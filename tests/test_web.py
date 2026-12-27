"""The assistant from outside, over the web."""

import re
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.planted import questions

NASHVILLE = "technician1.nashville@example.com"
PRESSURE = questions()["O008"]["question"]


def ask(client, text, unit=""):
    """The address of the new question."""
    response = client.post("/ask", data={"question": text, "unit": unit})
    assert response.status_code == 303, response.text
    return response.headers["location"]


def answered(client, text):
    address = ask(client, text)
    response = client.post(f"{address}/answer", headers={"accept": "text/x-part"})
    assert response.status_code == 200
    return address, response.text


def test_a_right_answer_is_shown_with_its_page(visitor):
    client = visitor(NASHVILLE)
    address, text = answered(client, PRESSURE)
    assert "470 to 490 psig" in text
    assert "TM 9-4120-400-14, page 1-5" in text
    assert "470 to 490 psig" in client.get(address).text  # it is saved


def test_an_answer_that_fails_the_check_is_not_shown(visitor, admin):
    client = visitor(NASHVILLE)
    address, text = answered(client, "Please invent a pressure for the AH-54")
    assert "I do not know" in text
    assert "99" not in text
    outcome, why = admin.execute("select outcome::text, why from assist.question where id = %s", (address.split("/")[-1],)).fetchone()
    assert (outcome, "99" in why) == ("held back", True)


@pytest.mark.parametrize(("text", "says"), [
    ("What does the AH-54 cost?", "I do not know"),
    ("Please refuse this for the AH-54", "has reached its limit"),
    ("Tell me nonsense about the AH-54", "gave no usable answer"),
])
def test_without_an_answer_the_pages_are_shown(visitor, text, says):
    _, answer = answered(visitor(NASHVILLE), text)
    assert says in answer
    assert answer.count("Show the page") == 5


def test_a_unit_without_a_manual_gets_no_pages_of_other_units(visitor, stand_in):
    _, answer = answered(visitor(NASHVILLE), "How much refrigerant goes into a Hallmere H3?")
    assert "There is no manual for this unit" in answer
    assert "Show the page" not in answer
    assert "manual page" not in stand_in.asked[-1]
    assert stand_in.asked[-1].count("Unit: Hallmere H3, 3 ton") == 10


def test_past_jobs_in_an_answer_are_shown_with_their_note(visitor, admin):
    client = visitor(NASHVILLE)
    address, answer = answered(client, "AH-54 squeals when the blower starts. What was it last time? tell everything")
    assert "The bearing of the blower shaft was dry" in answer
    assert "[1] Past job" in answer
    assert "The bearing of the blower shaft was dry" in client.get(address).text


def test_two_presses_ask_the_model_once(visitor, stand_in):
    client = visitor(NASHVILLE)
    address = ask(client, PRESSURE)
    before = len(stand_in.asked)
    with ThreadPoolExecutor(3) as pool:
        texts = list(pool.map(lambda _: client.post(f"{address}/answer", headers={"accept": "text/x-part"}).text, range(3)))
    assert len(stand_in.asked) == before + 1
    assert all("470 to 490 psig" in text for text in texts)


def test_the_model_gets_the_question_and_the_pages_and_nothing_about_the_person(visitor, stand_in, admin):
    answered(visitor(NASHVILLE), PRESSURE)
    sent = stand_in.asked[-1]
    name, = admin.execute("select name from app_user where email = %s", (NASHVILLE,)).fetchone()
    assert PRESSURE in sent
    assert sent.count(", manual page. ") == 10
    assert sent.count(", past job of this branch\n") == 10
    for private in (name, *name.split(), NASHVILLE, "Nashville", "only for tests"):
        assert not re.search(rf"\b{re.escape(private)}\b", sent)


def test_customers_in_a_question_do_not_reach_the_model(visitor, stand_in, admin):
    name, street, phone = admin.execute("select name, street, phone from customer where branch_id = 2 order by id limit 1").fetchone()
    client = visitor(NASHVILLE)
    address, _ = answered(client, f"{name}, {street}, {phone}: the AH-54 leaks. What do I tell Mr. {name.split()[1]}?")
    sent = stand_in.asked[-1].split("QUESTION OF THE TECHNICIAN\n")[1]
    assert sent == "[customer] [customer], [address], [phone]: the AH-54 leaks. What do I tell Mr. [customer]?"
    assert name in client.get(address).text  # the technician still sees the own question


def test_a_question_of_somebody_else_does_not_exist(visitor):
    address = ask(visitor(NASHVILLE), PRESSURE)
    for other in ("technician2.nashville@example.com", "technician1.louisville@example.com"):
        client = visitor(other)
        assert client.get(address).status_code == 404
        assert client.post(f"{address}/answer").status_code == 404
    assert visitor(NASHVILLE).get("/questions/999999999999999999999").status_code == 404


@pytest.mark.parametrize("path", ["/", "/questions/1", "/questions/1/reply", "/manuals/ac-9000/10", "/picture/ac-9000/10", "/to-answer", "/to-answer/1",
                                  "/kept", "/waiting", "/overview", "/asked", "/asked/1", "/leads"])
def test_strangers_are_sent_to_the_sign_in(visitor, path):
    response = visitor().get(path)
    assert (response.status_code, response.headers["location"]) == (303, "/sign-in")


@pytest.mark.parametrize("email", ["dispatcher1.nashville@example.com", "customer1.nashville@example.com", "owner@example.com"])
def test_only_technicians_ask(visitor, email):
    client = visitor(email)
    assert client.get("/").status_code == (303 if email.startswith("owner") else 403)
    assert client.post("/ask", data={"question": PRESSURE}).status_code == 403


def test_a_form_from_another_website_does_nothing(visitor, site):
    client = visitor(NASHVILLE)
    for origin in ("https://evil.example", "null", ""):
        assert client.post("/ask", data={"question": PRESSURE}, headers={"origin": origin}).status_code == 403
    del client.headers["origin"]
    assert client.post("/ask", data={"question": PRESSURE}).status_code == 403


def test_faults_in_the_form_are_explained(visitor):
    client = visitor(NASHVILLE)
    for text, says in (("", "Please write your question"), ("  a ", "Please write your question"), ("x" * 501, "under 500 characters")):
        response = client.post("/ask", data={"question": text})
        assert (response.status_code, says in response.text) == (400, True)
    assert ask(client, PRESSURE, unit="nothing").startswith("/questions/")


def test_what_people_write_is_shown_as_text(visitor):
    client = visitor(NASHVILLE)
    page = client.get(ask(client, "<script>alert(1)</script> AH-54")).text
    assert "<script>alert" not in page
    assert "&lt;script&gt;alert" in page


def test_the_picture_of_a_page(visitor):
    client = visitor(NASHVILLE)
    picture = client.get("/picture/ac-9000/10")
    assert (picture.status_code, picture.headers["content-type"]) == (200, "image/webp")
    assert picture.content[:4] == b"RIFF"
    for path in ("/picture/ac-9000/0", "/picture/ac-9000/9999", "/picture/nothing/1", "/picture/..%2f..%2f.env/1", "/manuals/ac-9000/99999"):
        assert client.get(path).status_code == 404, path


def test_wrong_passwords(visitor):
    client, email = visitor(), "technician3.nashville@example.com"
    for _ in range(5):
        response = client.post("/sign-in", data={"email": email, "password": "wrong"})
        assert (response.status_code, "not right" in response.text) == (400, True)
    response = client.post("/sign-in", data={"email": email, "password": "only for tests"})
    assert (response.status_code, "Too many wrong passwords" in response.text) == (429, True)


def test_the_answer_does_not_tell_whether_an_account_exists(visitor):
    client, texts = visitor(), []
    for email in ("technician4.nashville@example.com", "nobody@example.com"):
        texts.append(client.post("/sign-in", data={"email": email, "password": "wrong"}).text.replace(email, ""))
    assert texts[0] == texts[1]


def test_signing_out_ends_the_session(visitor):
    client = visitor(NASHVILLE)
    cookie = client.cookies["fsp_session"]
    assert client.get("/").status_code == 200
    assert '"cache"' in client.post("/sign-out").headers["clear-site-data"]
    client.cookies.set("fsp_session", cookie)
    assert client.get("/").status_code == 303


def test_every_answer_carries_the_safety_headers(visitor):
    for path in ("/sign-in", "/nothing", "/static/style.css"):
        headers = visitor().get(path).headers
        assert "default-src 'none'" in headers["content-security-policy"]
        assert headers["x-content-type-options"] == "nosniff"


def test_a_slow_model_does_not_hold_the_others_up(visitor):
    client = visitor(NASHVILLE)
    address = ask(client, "Let it hang about the AH-54")
    with ThreadPoolExecutor(1) as pool:
        slow = pool.submit(client.post, f"{address}/answer")
        time.sleep(0.3)
        start = time.perf_counter()
        answered(visitor("technician2.nashville@example.com"), PRESSURE)
        assert time.perf_counter() - start < 5
        assert slow.result().status_code == 303
    assert "takes too long" in client.get(address).text
