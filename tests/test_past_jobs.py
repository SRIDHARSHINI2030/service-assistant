"""Hard part 2, in the database: a technician reaches the past jobs of the own branch and no others."""

import psycopg
import pytest

from tests.conftest import BRANCHES


@pytest.mark.parametrize("branch", BRANCHES)
def test_technician_sees_the_own_branch_only(as_person, admin, branch):
    db = as_person(f"technician1.{BRANCHES[branch]}@example.com")
    seen = db.execute("select branch_id, count(*) from assist.past_job group by 1").fetchall()
    (there,) = admin.execute("select count(*) from assist.past_job where branch_id = %s", (branch,)).fetchone()
    assert seen == [(branch, there)]
    assert there > 200


@pytest.mark.parametrize("branch", BRANCHES)
def test_asking_for_another_branch_gives_nothing(as_person, branch):
    db = as_person(f"technician1.{BRANCHES[branch]}@example.com")
    for query in ("select count(*) from assist.past_job where branch_id <> %s",
                  "select count(*) from assist.past_job where branch_id <> %s or note ilike '%%bin%%' and branch_id <> 0 and false",
                  "select count(*) from (select * from assist.past_job offset 0) p where p.branch_id <> %s"):
        assert db.execute(query, (branch,)).fetchone() == (0,)


def test_owner_sees_all_branches(as_person):
    db = as_person("owner@example.com")
    assert [row[0] for row in db.execute("select distinct branch_id from assist.past_job order by 1")] == [1, 2, 3, 4, 5]


@pytest.mark.parametrize("email", ["dispatcher1.nashville@example.com", "customer1.nashville@example.com", None])
@pytest.mark.parametrize("table", ["past_job", "page", "manual", "unit", "special_job"])
def test_others_have_no_access(as_person, email, table):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        as_person(email).execute(f"select * from assist.{table} limit 1")


def test_taking_a_role_without_being_signed_in_shows_nothing(as_person):
    db = as_person(None)
    db.execute("set role fsp_technician")
    for table in ("past_job", "page", "manual"):
        assert db.execute(f"select count(*) from assist.{table}").fetchone() == (0,)


def test_a_dispatcher_who_takes_the_role_of_a_technician_sees_nothing(as_person):
    db = as_person("dispatcher1.nashville@example.com")
    db.execute("reset role")
    db.execute("set role fsp_technician")
    for table in ("past_job", "page", "manual"):
        assert db.execute(f"select count(*) from assist.{table}").fetchone() == (0,)


@pytest.mark.parametrize("change", ["update assist.past_job set note = 'x'", "delete from assist.past_job", "update assist.page set body = 'x'",
                                    "insert into assist.manual (short, number, title, unit) values ('x', 'x', 'x', 'x')", "select assist.remember()"])
def test_nobody_changes_the_sources(as_person, change):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        as_person("technician1.lexington@example.com").execute(change)


def test_without_the_rule_the_test_would_notice(admin, session_key):
    """Takes the rule out, inside a transaction that is taken back, and looks with the rights of a technician."""
    key = session_key("technician1.nashville@example.com")
    admin.execute("alter table assist.past_job disable row level security")
    admin.execute("select set_config('app.session', %s, true)", (key,))
    admin.execute("set local role fsp_technician")
    assert len(admin.execute("select distinct branch_id from assist.past_job").fetchall()) == 5


def test_every_table_of_the_assistant_has_row_rules(admin):
    left_open = admin.execute(
        """select relname from pg_class where relnamespace = 'assist'::regnamespace and relkind = 'r' and not relrowsecurity
           and relname <> 'special_job'""").fetchall()
    assert left_open == []


def test_no_customer_in_any_note(admin):
    found = admin.execute(
        r"""select p.job_id, p.note from assist.past_job p join job j on j.id = p.job_id join customer c on c.id = j.customer_id
            where p.note ~ ('\m' || split_part(c.name, ' ', 1) || '\M') or p.note ~ ('\m' || split_part(c.name, ' ', 2) || '\M')
               or p.note ilike '%%' || c.street || '%%' or p.note ~ '\d{3}[ -.]?\d{3}[ -.]?\d{4}' or p.note ~ '@'""").fetchall()
    assert found == []
    (before,) = admin.execute("select count(*) from job j join customer c on c.id = j.customer_id where j.work_notes like '%%' || split_part(c.name, ' ', 2) || '%%'").fetchone()
    assert before > 100


@pytest.mark.parametrize("note, clean", [
    ("Talked to Zoe on the phone, 502 555 0147.", "Talked to [customer] on the phone, [phone]."),
    ("Mrs. Tran was not at home.", "Mrs. [customer] was not at home."),
    ("Key at 12 Oak Lane, ask for Zoe Tran.", "Key at [address], ask for [customer]."),
    ("Bill to zoe.tran@example.com, call (502) 555-0147", "Bill to [email], call [phone]"),
    ("Set K6 to 185 volts, 24.4 amps, part 4120-01-326-4370", "Set K6 to 185 volts, 24.4 amps, part 4120-01-326-4370"),
    ("Transformer hot", "Transformer hot"),
])
def test_customer_is_taken_out(admin, note, clean):
    assert admin.execute("select assist.without_customer(%s, 'Zoe Tran', '12 Oak Lane')", (note,)).fetchone() == (clean,)


def test_a_finished_job_is_remembered(admin):
    job, name = admin.execute(
        "select j.id, c.name from job j join customer c on c.id = j.customer_id where j.status = 'started' or j.status = 'booked' order by j.id limit 1").fetchone()
    admin.execute("update job set status = 'started', started_at = now() - interval '1 hour' where id = %s and status = 'booked'", (job,))
    admin.execute("update job set status = 'finished', finished_at = now(), worked_minutes = 60, work_notes = %s where id = %s",
                  (f"New belt. {name} was happy.", job))
    assert admin.execute("select note from assist.past_job where job_id = %s", (job,)).fetchone() == ("New belt. [customer] was happy.",)
