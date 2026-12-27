"""When the assistant does not know: to the lead technician, and back."""

import re

import pytest
from psycopg.errors import InsufficientPrivilege

LEAD, OTHER_LEAD = "technician1.lexington@example.com", "technician1.nashville@example.com"
ASKER, COLLEAGUE = "technician3.lexington@example.com", "technician4.lexington@example.com"
UNKNOWN = "How much refrigerant goes into a Hallmere H3?"


@pytest.fixture(autouse=True)
def leads(admin):
    """Technician 1 of every branch is the lead technician."""
    admin.execute("""insert into assist.lead (branch_id, user_id) select branch_id, id from app_user where email like 'technician1.%'
                     on conflict (branch_id) do update set user_id = excluded.user_id""")
    admin.commit()
    yield
    admin.rollback()
    admin.execute("delete from assist.question")
    admin.execute("delete from assist.lead")
    admin.commit()


def ask(client, text):
    address = client.post("/ask", data={"question": text}).headers["location"]
    return address, client.post(f"{address}/answer", headers={"accept": "text/x-part"}).text


def number_of(address):
    return address.split("/")[-1]


def reply(client, address, text, keep=True):
    return client.post(f"/to-answer/{number_of(address)}", data={"reply": text} | ({"keep": "yes"} if keep else {}))


def test_an_unanswered_question_reaches_the_lead_and_the_reply_comes_back(visitor):
    asker, lead = visitor(ASKER), visitor(LEAD)
    before = lead.get("/waiting").json()["waiting"]
    address, answer = ask(asker, UNKNOWN)
    assert "Your question is with" in answer
    assert asker.get(f"{address}/reply").status_code == 204
    assert lead.get("/waiting").json()["waiting"] == before + 1
    assert UNKNOWN in lead.get("/to-answer").text
    assert reply(lead, address, "5 lb 6 oz of R-410A. It is on the plate behind the service panel.").status_code == 303
    assert lead.get("/waiting").json()["waiting"] == before
    part = asker.get(f"{address}/reply", headers={"accept": "text/x-part"})
    assert (part.status_code, "5 lb 6 oz of R-410A" in part.text) == (200, True)
    assert "Your question is with" not in asker.get(address).text


def test_only_the_lead_of_the_own_branch_sees_and_answers_it(visitor):
    address, _ = ask(visitor(ASKER), UNKNOWN)
    other = visitor(OTHER_LEAD)
    assert UNKNOWN not in other.get("/to-answer").text
    assert other.get(f"/to-answer/{number_of(address)}").status_code == 404
    assert reply(other, address, "Something else.").status_code == 404
    for email in (ASKER, COLLEAGUE):
        client = visitor(email)
        for path in ("/to-answer", f"/to-answer/{number_of(address)}", "/kept", "/waiting"):
            assert client.get(path).status_code == 403
        assert reply(client, address, "I know it myself.").status_code == 403


def test_a_kept_reply_is_found_the_next_time_in_this_branch_only(visitor, stand_in):
    address, _ = ask(visitor(ASKER), UNKNOWN)
    reply(visitor(LEAD), address, "5 lb 6 oz of R-410A. It is on the plate behind the service panel.")
    _, answer = ask(visitor(COLLEAGUE), UNKNOWN)
    assert "5 lb 6 oz of R-410A" in answer
    assert "kept reply of the lead technician of this branch" in stand_in.asked[-1]
    _, elsewhere = ask(visitor("technician3.nashville@example.com"), UNKNOWN)
    assert "R-410A" not in elsewhere
    assert "R-410A" not in stand_in.asked[-1]


def test_a_reply_that_is_not_kept_is_not_used(visitor, stand_in, admin):
    address, _ = ask(visitor(ASKER), UNKNOWN)
    lead = visitor(LEAD)
    reply(lead, address, "Ask me on Monday.", keep=False)
    ask(visitor(COLLEAGUE), UNKNOWN)
    assert "Monday" not in stand_in.asked[-1]
    reply(lead, address, "It takes 5 lb 6 oz.", keep=True)  # a correction
    ask(visitor(COLLEAGUE), UNKNOWN)
    assert "5 lb 6 oz" in stand_in.asked[-1]
    assert "Monday" not in stand_in.asked[-1]
    kept, = re.findall(r"/kept/(\d+)/stop", lead.get("/kept").text)
    assert visitor(OTHER_LEAD).post(f"/kept/{kept}/stop").status_code == 404
    assert lead.post(f"/kept/{kept}/stop").status_code == 303
    ask(visitor(COLLEAGUE), UNKNOWN)
    assert "5 lb 6 oz" not in stand_in.asked[-1]


def test_no_customer_stays_in_a_kept_reply(visitor, stand_in, admin):
    name, street, phone = admin.execute("select name, street, phone from customer where branch_id = 3 order by id limit 1").fetchone()
    address, _ = ask(visitor(ASKER), f"What is the code of the gate at {street}? The Hallmere H3 of {name} is behind it.")
    reply(visitor(LEAD), address, f"{name} opens it, call {phone}.")
    colleague = visitor(COLLEAGUE)
    _, page = ask(colleague, "What is the code of the gate? Hallmere H3")
    for private in (name, street, phone):
        assert private not in stand_in.asked[-1]
        assert private not in page
    assert "[customer] opens it, call [phone]." in stand_in.asked[-1].replace("[customer] [customer]", "[customer]")


def test_a_wrong_answer_goes_to_the_lead_until_somebody_replies(visitor):
    pressure = "At what pressure does the high pressure switch on the F9000H cut out, and does it come back by itself?"
    asker, lead = visitor(ASKER), visitor(LEAD)
    address, answer = ask(asker, pressure)
    assert "It is wrong" in answer
    assert pressure not in lead.get("/to-answer").text
    assert asker.post(f"{address}/wrong").status_code == 303
    assert "Marked as wrong" in lead.get("/to-answer").text
    assert "470 to 490 psig" in lead.get(f"/to-answer/{number_of(address)}").text
    asker.post(f"{address}/helped")
    assert "Marked as wrong" not in lead.get("/to-answer").text
    asker.post(f"{address}/wrong")
    reply(lead, address, "It is right, I looked at the unit.")
    asker.post(f"{address}/helped")  # too late
    assert "marked as wrong by you" in asker.get(address).text
    assert visitor(COLLEAGUE).post(f"{address}/wrong").status_code == 404


def test_without_the_model_the_person_decides(visitor):
    asker, lead = visitor(ASKER), visitor(LEAD)
    address, answer = ask(asker, "Please refuse this for the AH-54")
    assert "Try again" in answer
    assert "Please refuse" not in lead.get("/to-answer").text
    assert asker.post(f"{address}/again").status_code == 303
    assert 'data-ask="' in asker.get(address).text  # the page asks the model once more
    asker.post(f"{address}/answer")
    asker.post(f"{address}/pass-on")
    assert "Please refuse" in lead.get("/to-answer").text
    asker.post(f"{address}/again")
    assert "Your question is with" in asker.get(address).text


def test_the_question_of_the_lead_goes_to_nobody(visitor):
    _, answer = ask(visitor(LEAD), UNKNOWN)
    assert "You are the lead technician of your branch" in answer


def test_faults_in_the_reply_are_explained(visitor):
    address, _ = ask(visitor(ASKER), UNKNOWN)
    lead = visitor(LEAD)
    for text, says in (("", "Please write your reply"), ("x" * 2001, "under 2,000 characters")):
        response = reply(lead, address, text)
        assert (response.status_code, says in response.text) == (400, True)
    reply(lead, address, "<b>Look</b>\nat the plate")
    assert "&lt;b&gt;Look&lt;/b&gt;\nat the plate" in visitor(ASKER).get(address).text


def test_only_the_owner_names_the_lead_and_only_from_the_branch(visitor, admin):
    own, other = (admin.execute("select id from app_user where email = %s", (email,)).fetchone()[0] for email in (COLLEAGUE, "technician4.nashville@example.com"))
    owner = visitor("owner@example.com")
    assert owner.post("/leads", data={"branch": 3, "person": other}).status_code == 400
    assert owner.post("/leads", data={"branch": 3, "person": own}).status_code == 303
    assert visitor(COLLEAGUE).get("/to-answer").status_code == 200
    assert visitor(LEAD).get("/to-answer").status_code == 403
    for email in (LEAD, "dispatcher1.lexington@example.com", "customer1.lexington@example.com"):
        assert visitor(email).post("/leads", data={"branch": 3, "person": own}).status_code == 403


def test_the_rules_hold_in_the_database_too(visitor, as_person):
    address, _ = ask(visitor(ASKER), UNKNOWN)
    number = int(number_of(address))
    write = "select assist.reply_to(%s, 'mine', true, null)"
    for email in (OTHER_LEAD, COLLEAGUE, ASKER):
        assert as_person(email).execute(write, (number,)).fetchone()[0] is False, email
    for email in ("owner@example.com", "dispatcher1.lexington@example.com", None):
        with pytest.raises(InsufficientPrivilege):
            as_person(email).execute(write, (number,))
    db = as_person(OTHER_LEAD)
    assert db.execute("select count(*) from assist.question where id = %s", (number,)).fetchone()[0] == 0
    reply(visitor(LEAD), address, "On the plate.")
    assert db.execute("select count(*) from assist.reply where question_id = %s", (number,)).fetchone()[0] == 0
    assert as_person(COLLEAGUE).execute("select body from assist.reply where question_id = %s", (number,)).fetchone() == ("On the plate.",)
