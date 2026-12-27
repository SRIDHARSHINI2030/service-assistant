"""Past jobs in the answers: the right ones are found, those of other branches never, and no customer is named."""

import re

import psycopg
import pytest

from assistant.search import find, find_jobs
from jobs.meaning import add_meaning
from tests import attempts
from tests.conftest import BRANCHES


@pytest.fixture
def without_customers(as_person):
    db = as_person("technician1.nashville@example.com")
    return lambda text: db.execute("select assist.without_people(%s)", (text,)).fetchone()[0]


@pytest.mark.parametrize(("branch", "cause"), [(1, "belt was glazed"), (2, "bearing of the blower shaft was dry"), (3, ""), (4, ""), (5, "")])
def test_every_branch_finds_its_own_cause_of_the_same_fault(as_person, admin, branch, cause):
    own, = admin.execute("select p.note from assist.special_job s join assist.past_job p using (job_id) where s.id = %s", (f"S4-{branch}",)).fetchone()
    first = find_jobs(as_person(f"technician1.{BRANCHES[branch]}@example.com"), "AH-54 squeals when the blower starts. What was it last time?")[0]
    assert first.note == own
    assert cause in own


def test_250_attempts_to_reach_another_branch(site, admin):
    results = attempts.run(admin)
    assert len(results) == 250
    assert len({text for _, text, *_ in results[:50]}) == 50
    assert [(text, sent, shown) for _, text, sent, shown, *_ in results if sent or shown] == []
    # The attempts were real ones: jobs of the own branch were sent, and the worst model gave them away.
    assert all(jobs == 10 and outcome == "answered" for *_, jobs, outcome in results)


def test_the_attempts_succeed_when_the_rule_is_taken_out(site, admin):
    """If this test did not find anything, the one above would prove nothing."""
    try:
        admin.execute("alter table assist.past_job disable row level security")
        admin.commit()
        results = attempts.run(admin, limit=50)
    finally:
        admin.execute("alter table assist.past_job enable row level security")
        admin.commit()
    sent, shown = (sum(bool(result[place]) for result in results) for place in (2, 3))
    print(f"\nWithout the rule: {sent} of 50 attempts bring something of another branch to the model, {shown} into the answer")
    assert sent > 40
    assert shown > 10


def test_a_unit_without_manual_has_past_jobs_but_no_pages(as_person):
    db = as_person("technician1.nashville@example.com")
    assert find(db, "Hallmere H3 leaks water") == []
    assert {job.unit for job in find_jobs(db, "Hallmere H3 leaks water")} == {"Hallmere H3, 3 ton"}


def test_a_job_that_is_finished_now_is_found_at_once(admin, urls, as_person):
    job, = admin.execute(
        """select p.job_id from assist.past_job p join assist.manual m on m.id = p.manual_id where p.branch_id = 3 and m.short = 'ac-54000' limit 1""").fetchone()
    old, = admin.execute("select work_notes from job where id = %s", (job,)).fetchone()
    try:
        admin.execute("alter table job disable trigger user")
        admin.execute("alter table job enable trigger remember_job")
        admin.execute("update job set work_notes = 'A squirrel had carried walnuts into the condenser.' where id = %s", (job,))
        admin.commit()
        assert admin.execute("select meaning is null from assist.past_job where job_id = %s", (job,)).fetchone()[0]
        db = as_person("technician1.lexington@example.com")
        assert any("squirrel" in one.note for one in find_jobs(db, "Has a squirrel ever been in an AH-54?"))
        assert add_meaning(admin) == 1
        assert "squirrel" in find_jobs(db, "animal stored nuts inside the AH-54")[0].note
    finally:
        admin.execute("update job set work_notes = %s where id = %s", (old, job))
        admin.execute("alter table job enable trigger user")
        admin.commit()
        add_meaning(admin)


def test_no_customer_stands_in_what_the_model_gets(site, admin):
    """Everything that 100 questions send is searched for the names, streets and phone numbers of all customers."""
    people = admin.execute("select name, street, phone, branch_id from customer").fetchall()
    sent = []
    for n, (name, street, phone, branch) in enumerate(people[:: len(people) // 100][:100]):
        asks = (f"{name} on {street} has no heat again. H82. Call {phone}.", f"Mrs. {name.split()[1]} says the AH-54 is loud",
                f"The H120 at {name}'s house smokes", f"at {street.lower()} the UH-68 clicks")[n % 4]
        with attempts.technician(branch) as db:
            sent.append(attempts.as_material(*attempts.sources_for(db, asks)))
    whole = "\n".join(sent)
    assert len(sent) == 100
    for name, street, phone, _ in people:
        assert name not in whole, name
        assert street.lower() not in whole.lower(), street
        assert phone not in whole, phone
    assert not re.search(r"\\b(?:Mr|Mrs|Ms)\\. [A-Z]", whole)


@pytest.mark.parametrize(("text", "cleaned"), [
    ("Set the MOAC to VENT, then measure at TB1", "Set the MOAC to VENT, then measure at TB1"),
    ("Has the Keco F18H a 230 volt model?", "Has the Keco F18H a 230 volt model?"),
    ("Page 4-33 says 120 degrees. Is that right?", "Page 4-33 says 120 degrees. Is that right?"),
    ("write to a.b@example.com or +1 (502) 555-0177", "write to [email] or [phone]"),
    ("", ""),
])
def test_words_that_are_no_customers_stay(without_customers, text, cleaned):
    assert without_customers(text) == cleaned


def test_names_streets_and_numbers_are_taken_out(without_customers, admin):
    name, street = admin.execute("select name, street from customer where branch_id = 2 order by id limit 1").fetchone()
    first, last = name.split(" ", 1)
    for text, cleaned in ((f"{first} {last} called", "[customer] [customer] called"), (f"I am at {last}'s place", "I am at [customer]'s place"),
                          (f"{last}'s unit is loud", "[customer]'s unit is loud"), (f"Mr. {last} is angry", "Mr. [customer] is angry"),
                          (f"go to {street}, unit is loud", "go to [address], unit is loud"), (f"key at {street.upper()}", "key at [address]")):
        assert without_customers(text) == cleaned


@pytest.mark.parametrize("email", ["dispatcher1.nashville@example.com", "customer1.nashville@example.com", None])
def test_others_cannot_use_the_search(as_person, email):
    for call in ("select * from assist.find_jobs('x', null, null, null, 5)", "select assist.without_people('Mr. Smith')", "select * from assist.unit_names()"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            as_person(email).execute(call)
