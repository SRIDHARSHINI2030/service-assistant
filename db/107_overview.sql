-- The owner's figures. Everything is counted from the stored questions, nothing is written down twice. A day is the day
-- at the branch, so a question asked in Nashville at 11 PM belongs to that evening.

create view assist.asked with (security_invoker = true) as
  select q.id, q.branch_id, (q.asked_at at time zone b.time_zone)::date as day, q.outcome, q.verdict, q.passed_at is not null as passed_on,
         r.id is not null as replied, coalesce(r.kept, false) as kept, q.units, coalesce(q.cost_usd, 0) as cost_usd,
         q.search_ms, q.model_ms, q.sentences
  from assist.question q
  join branch b on b.id = q.branch_id
  left join assist.reply r on r.question_id = q.id;

create view assist.overview with (security_invoker = true) as
  select a.branch_id, a.day,
         count(*) as asked,
         count(*) filter (where a.outcome = 'answered') as answered,
         count(*) filter (where a.replied) as replied,
         count(*) filter (where a.passed_on and not a.replied) as waiting,
         count(*) filter (where a.outcome <> 'answered' and not a.passed_on) as left_open,
         count(*) filter (where a.verdict = 'wrong') as wrong,
         count(*) filter (where a.verdict = 'helped') as helped,
         sum(a.cost_usd) as cost_usd
  from assist.asked a
  group by a.branch_id, a.day;

grant select on assist.asked, assist.overview to fsp_owner;
