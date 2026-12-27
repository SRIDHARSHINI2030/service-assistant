"""Who may read, ask and answer a question. The rules are in the database, so no page can forget them."""

import psycopg
import pytest

NASHVILLE = "technician1.nashville@example.com"


@pytest.fixture
def ask(as_person):
    """Asks as somebody and gives the open connection of that person and the number of the question."""
    def one(email):
        db = as_person(email)
        person = db.execute("select user_id, branch_id from app.me()").fetchone()
        number = db.execute("insert into assist.question (asked_by, branch_id, body) values (%s, %s, 'How heavy is it?') returning id", person).fetchone()[0]
        return db, number
    return one


def visible(db, number):
    return db.execute("select count(*) from assist.question where id = %s", (number,)).fetchone()[0]


def test_a_question_belongs_to_the_person_who_asked(ask, as_person):
    db, number = ask(NASHVILLE)
    assert visible(db, number) == 1
    db.commit()
    for email, count in (("technician2.nashville@example.com", 0), ("technician1.louisville@example.com", 0), ("owner@example.com", 1)):
        assert visible(as_person(email), number) == count, email


def test_nobody_asks_in_the_name_of_others(as_person):
    db = as_person(NASHVILLE)
    me, branch = db.execute("select user_id, branch_id from app.me()").fetchone()
    for person in ((me + 1, branch), (me, branch + 1)):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
            db.execute("insert into assist.question (asked_by, branch_id, body) values (%s, %s, 'How heavy is it?')", person)


def test_an_answer_is_written_once(ask):
    db, number = ask(NASHVILLE)
    write = "update assist.question set outcome = 'unknown', answered_at = now(), why = %s where id = %s"
    assert db.execute(write, ("not in the manual", number)).rowcount == 1
    assert db.execute(write, ("something else", number)).rowcount == 0


def test_an_answer_needs_its_sentences(ask):
    db, number = ask(NASHVILLE)
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("update assist.question set outcome = 'answered', answered_at = now() where id = %s", (number,))


def test_the_question_itself_cannot_be_changed(ask):
    db, number = ask(NASHVILLE)
    for change in ("body = 'Something else?'", "branch_id = 1", "found = '{}'"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
            db.execute(f"update assist.question set {change} where id = %s", (number,))


@pytest.mark.parametrize("email", ["dispatcher1.nashville@example.com", "customer1.nashville@example.com", None])
def test_others_have_no_access(as_person, email):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        as_person(email).execute("select * from assist.question")
