"""The figures for the owner. They are counted by the database from the stored questions, see db/107_overview.sql."""

from assistant import questions

MOST = 200  # questions on one page
KINDS = {"": "All", "answered": "Answered by the assistant", "replied": "Answered by the lead technician", "waiting": "Waiting for the lead technician",
         "open": "Left without an answer", "unanswered": "Not answered by the assistant", "wrong": "Marked as wrong"}
CONDITIONS = {
    "": "true", "answered": "q.outcome = 'answered'", "replied": "r.id is not null", "waiting": "q.passed_at is not null and r.id is null",
    "open": "q.outcome <> 'answered' and q.passed_at is null", "unanswered": "q.outcome in ('unknown', 'held back')", "wrong": "q.verdict = 'wrong'"}
SUMS = "asked", "answered", "replied", "waiting", "left_open", "wrong", "helped", "cost_usd"


def today(db):
    """The latest day it is at any branch."""
    return db.execute("select max((now() at time zone time_zone)::date) from branch").fetchone()[0]


def figures(db, first, last):
    rows = db.execute(
        f"""select b.name, {', '.join(f'coalesce(sum(o.{name}), 0) as {name}' for name in SUMS)}
            from branch b left join assist.overview o on o.branch_id = b.id and o.day between %s and %s
            group by b.id, b.name order by b.id""", (first, last)).fetchall()
    branches = [{"name": name, **dict(zip(SUMS, values, strict=True))} for name, *values in rows]
    total = {name: sum(branch[name] for branch in branches) for name in SUMS}
    # Questions without an answer from the assistant, by the unit they name.
    gaps = db.execute(
        """select coalesce(u.unit, '') as unit, count(*), not exists (select from assist.manual m where m.title = u.unit)
           from assist.asked a left join lateral unnest(a.units) as u (unit) on true
           where a.outcome in ('unknown', 'held back') and a.day between %s and %s
           group by u.unit order by 2 desc, 1 limit 20""", (first, last)).fetchall()
    helped = db.execute(
        """select m.number, m.title, count(distinct a.id)
           from assist.manual m
           left join (select a.id, (s.one -> 'source' ->> 1)::smallint as manual_id
                      from assist.asked a cross join lateral jsonb_array_elements(a.sentences) as s (one)
                      where s.one -> 'source' ->> 0 = 'page' and a.day between %s and %s) a on a.manual_id = m.id
           group by m.id order by 3 desc, m.title""", (first, last)).fetchall()
    return {"branches": branches, "total": total, "gaps": gaps, "helped": helped}


def asked(db, first, last, branch=None, what="", unit=""):
    return questions.select(db, f"""join branch b on b.id = q.branch_id
        where (q.asked_at at time zone b.time_zone)::date between %s and %s and (%s::smallint is null or q.branch_id = %s) and {CONDITIONS[what]}
          and (%s = '' or %s = any (q.units)) order by q.asked_at desc, q.id desc limit {MOST}""", (first, last, branch, branch, unit, unit))
