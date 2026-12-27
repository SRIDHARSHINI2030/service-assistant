-- When the assistant does not know: the question goes to the lead technician of the branch, and the reply comes back.
-- A reply that is kept becomes a source for the next question. It stays in the branch, like the past jobs.

create table assist.lead (
  branch_id smallint primary key references branch,
  user_id   bigint not null,
  named_at  timestamptz not null default now(),
  foreign key (branch_id, user_id) references app_user (branch_id, id)
);

alter table assist.question
  add column units      text[] not null default '{}',   -- what the question names: manuals by their title, other units by their name
  add column passed_at  timestamptz,                    -- when it went to the lead technician
  add column verdict    text check (verdict in ('helped', 'wrong')),
  add column verdict_at timestamptz,
  add column cost_usd   numeric(12, 6),
  add check ((verdict is null) = (verdict_at is null));
create index question_waiting on assist.question (branch_id, passed_at) where passed_at is not null;

create table assist.reply (
  id          bigint generated always as identity primary key,
  question_id bigint not null unique references assist.question on delete cascade,
  branch_id   smallint not null references branch,
  replied_by  bigint not null references app_user,
  replied_at  timestamptz not null default now(),
  body        text not null check (length(body) between 2 and 2000),
  kept        boolean not null,
  -- What other technicians and the model get: the question and the reply without customers, and the unit.
  asked       text not null,
  answer      text not null,
  units       text[] not null default '{}',
  words       tsvector generated always as (to_tsvector('english', asked || ' ' || answer)) stored,
  meaning     halfvec(384)
);
create index reply_kept on assist.reply (branch_id) where kept;

create function assist.my_lead_branch() returns smallint
language sql stable security definer set search_path = public, app, pg_temp
as $$ select l.branch_id from assist.lead l join app.me() m on m.user_id = l.user_id and m.branch_id = l.branch_id where m.role = 'technician' $$;

create function assist.my_lead() returns table (user_id bigint, name text, is_me boolean)
language sql stable security definer set search_path = public, app, pg_temp
as $$
  select u.id, u.name, u.id = m.user_id
  from app.me() m join assist.lead l on l.branch_id = m.branch_id join app_user u on u.id = l.user_id and u.active
$$;

-- Names of colleagues in the own branch. The owner gets those of all branches.
create function assist.names(people bigint[]) returns table (user_id bigint, name text)
language sql stable security definer set search_path = public, app, pg_temp
as $$
  select u.id, u.name from app_user u, app.me() m
  where u.id = any (people) and (m.role = 'owner' or m.role = 'technician' and u.branch_id = m.branch_id)
$$;

create function assist.name_lead(for_branch smallint, person bigint) returns boolean
language plpgsql security definer set search_path = public, app, pg_temp
as $$
begin
  if not exists (select from app.me() where role = 'owner') then
    return false;
  end if;
  if not exists (select from app_user where id = person and branch_id = for_branch and role = 'technician' and active) then
    return false;
  end if;
  insert into assist.lead (branch_id, user_id) values (for_branch, person)
  on conflict (branch_id) do update set user_id = excluded.user_id, named_at = now() where lead.user_id <> excluded.user_id;
  return true;
end $$;

-- An answer that is missing or was held back goes to the lead technician by itself, except when the lead technician asked.
create function assist.pass_on_unanswered() returns trigger
language plpgsql security definer set search_path = public, app, pg_temp
as $$
begin
  if exists (select from assist.lead l join app_user u on u.id = l.user_id and u.active
             where l.branch_id = new.branch_id and l.user_id <> new.asked_by) then
    new.passed_at := now();
  end if;
  return new;
end $$;
create trigger pass_on before update of outcome on assist.question
  for each row when (old.outcome = 'open' and new.outcome in ('unknown', 'held back')) execute function assist.pass_on_unanswered();

-- What the person who asked can do afterwards. Each gives false when it is not allowed or not possible any more.
create function assist.judge(number bigint, says text) returns boolean
language plpgsql security definer set search_path = public, app, pg_temp
as $$
declare
  me record;
  other_lead boolean;
begin
  select * into me from app.me();
  other_lead := exists (select from assist.lead l join app_user u on u.id = l.user_id and u.active
                        where l.branch_id = me.branch_id and l.user_id <> me.user_id);
  update assist.question q set
    verdict = says, verdict_at = now(),
    -- A wrong answer is looked at by the lead technician. "It helped" takes that back, as long as nobody has replied.
    passed_at = case when says = 'wrong' and other_lead then coalesce(q.passed_at, now()) else null end
  where q.id = number and q.asked_by = me.user_id and me.role = 'technician' and q.outcome = 'answered' and says in ('helped', 'wrong')
    and not exists (select from assist.reply r where r.question_id = q.id);
  return found;
end $$;

create function assist.pass_on(number bigint) returns boolean
language plpgsql security definer set search_path = public, app, pg_temp
as $$
begin
  update assist.question q set passed_at = now()
  from app.me() m
  where q.id = number and q.asked_by = m.user_id and m.role = 'technician' and q.outcome = 'no model' and q.passed_at is null
    and exists (select from assist.lead l where l.branch_id = q.branch_id and l.user_id <> q.asked_by);
  return found;
end $$;

create function assist.ask_again(number bigint) returns boolean
language plpgsql security definer set search_path = public, app, pg_temp
as $$
begin
  update assist.question q set outcome = 'open', answered_at = null, why = null
  from app.me() m
  where q.id = number and q.asked_by = m.user_id and m.role = 'technician' and q.outcome = 'no model' and q.passed_at is null;
  return found;
end $$;

-- The lead technician replies, or corrects an earlier reply.
create function assist.reply_to(number bigint, says text, keep boolean, meaning halfvec) returns boolean
language plpgsql security definer set search_path = public, app, pg_temp
as $$
declare
  mine smallint := assist.my_lead_branch();
  q assist.question;
begin
  select * into q from assist.question where id = number and branch_id = mine and passed_at is not null;
  if q.id is null then
    return false;
  end if;
  insert into assist.reply (question_id, branch_id, replied_by, body, kept, asked, answer, units, meaning)
  values (q.id, q.branch_id, (select user_id from app.me()), says, keep, assist.without_people(q.body), assist.without_people(says), q.units, meaning)
  on conflict (question_id) do update
    set body = excluded.body, kept = excluded.kept, answer = excluded.answer, meaning = excluded.meaning,
        replied_by = excluded.replied_by, replied_at = now();
  return true;
end $$;

create function assist.stop_keeping(number bigint) returns boolean
language plpgsql security definer set search_path = public, app, pg_temp
as $$
begin
  update assist.reply set kept = false where id = number and kept and branch_id = assist.my_lead_branch();
  return found;
end $$;

-- Kept replies as a source. Those about other units are left out, those without a unit stay.
create function assist.find_replies(question text, meaning halfvec, about text[], how_many integer)
returns table (reply_id bigint, score double precision)
language sql stable
as $$
  with q as (
    select replace(plainto_tsquery('english', question)::text, '&', '|')::tsquery as words
  ), fitting as (
    select r.* from assist.reply r where r.kept and (cardinality(about) = 0 or cardinality(r.units) = 0 or r.units && about)
  ), placed as (
    select r.id, row_number() over (order by ts_rank(r.words, q.words) desc, r.id desc) as by_words,
           row_number() over (order by r.meaning <=> find_replies.meaning, r.id desc) as by_meaning
    from fitting r, q
  )
  select id, 1.0 / (29 + by_words) + 1.0 / (29 + by_meaning) from placed order by 2 desc, 1 desc limit how_many
$$;

alter table assist.question add column replies bigint[] not null default '{}';  -- the kept replies that were found

alter table assist.lead enable row level security;
alter table assist.reply enable row level security;
create policy owner_reads on assist.lead for select to fsp_owner using ((select app.branches_as('owner')) is not null);
create policy lead_reads on assist.question for select to fsp_technician
  using (passed_at is not null and branch_id = (select assist.my_lead_branch()));
create policy owner_reads on assist.reply for select to fsp_owner
  using (branch_id = any ((select app.branches_as('owner'))::smallint[]));
create policy branch_reads_kept on assist.reply for select to fsp_technician
  using (kept and branch_id = any ((select app.branches_as('technician'))::smallint[]));
create policy asker_and_lead_read on assist.reply for select to fsp_technician
  using (branch_id = (select assist.my_lead_branch())
         or question_id in (select q.id from assist.question q where q.asked_by = (select user_id from app.me() where role = 'technician')));

grant select on assist.lead to fsp_owner;
grant select on assist.reply to fsp_owner, fsp_technician;
grant insert (units, replies) on assist.question to fsp_technician;
grant update (cost_usd) on assist.question to fsp_technician;
revoke execute on function assist.my_lead_branch(), assist.my_lead(), assist.names(bigint[]), assist.name_lead(smallint, bigint), assist.pass_on_unanswered(),
  assist.judge(bigint, text), assist.pass_on(bigint), assist.ask_again(bigint), assist.reply_to(bigint, text, boolean, halfvec),
  assist.stop_keeping(bigint), assist.find_replies(text, halfvec, text[], integer) from public;
grant execute on function assist.my_lead_branch(), assist.my_lead(), assist.names(bigint[]), assist.judge(bigint, text), assist.pass_on(bigint),
  assist.ask_again(bigint), assist.reply_to(bigint, text, boolean, halfvec), assist.stop_keeping(bigint),
  assist.find_replies(text, halfvec, text[], integer) to fsp_technician;
grant execute on function assist.names(bigint[]), assist.name_lead(smallint, bigint) to fsp_owner;
