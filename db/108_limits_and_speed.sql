-- How much one person and the whole company may ask. Without this, one account could use up the questions of a day,
-- or run up a bill with a paid key. The numbers are settings: QUESTIONS_AN_HOUR and QUESTIONS_A_DAY.
create index question_asked_at on assist.question (asked_at);

create function assist.limits_reached(an_hour integer, a_day integer) returns table (hour boolean, day boolean)
language sql stable security definer set search_path = pg_catalog, pg_temp
as $$
  select (select count(*) from assist.question q
          where q.asked_by = (select m.user_id from app.me() m) and q.asked_at > now() - interval '1 hour') >= an_hour,
         (select count(*) from assist.question q
          where q.asked_at > now() - interval '24 hours' and q.model is not null) >= a_day
$$;
revoke execute on function assist.limits_reached(integer, integer) from public;
grant execute on function assist.limits_reached(integer, integer) to fsp_technician;

-- Reading the jobs of one branch through the index takes half as long as reading all of them. The planner does not
-- see it by itself, because it learns the branch only when the row rule runs. 1.1 is the usual value for an SSD.
alter function assist.find_jobs(text, halfvec, smallint[], text[], integer) set random_page_cost = 1.1;
