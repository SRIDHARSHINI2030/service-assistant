-- What was asked, which pages were found, and what became of it.

create type assist.outcome as enum ('open', 'answered', 'unknown', 'held back', 'no model');
-- open       the pages are found, the model has not answered yet
-- answered   every sentence passed the check
-- unknown    the model says that the pages do not hold the answer
-- held back  the model gave an answer that did not pass the check, so it is not shown
-- no model   the model could not be reached, was too slow or refused

create table assist.question (
  id          bigint generated always as identity primary key,
  branch_id   smallint not null references branch,
  asked_by    bigint not null references app_user,
  asked_at    timestamptz not null default now(),
  body        text not null check (length(body) between 3 and 500),
  manual_id   smallint references assist.manual,   -- the unit, when the technician picked it
  found       smallint[] not null default '{}',    -- manual and sheet of the pages, best first: {{1,42},{1,43}}
  outcome     assist.outcome not null default 'open',
  sentences   jsonb,                               -- [{"text", "manual", "sheet", "marks": [[left, top, right, bottom]]}]
  why         text,                                -- what the model missed, or why the answer is not shown
  answered_at timestamptz,
  model       text,
  tokens_in   integer,
  tokens_out  integer,
  search_ms   integer,
  model_ms    integer,
  check ((outcome = 'answered') = (sentences is not null)),
  check ((outcome = 'open') = (answered_at is null))
);
create index question_of_person on assist.question (asked_by, id desc);
create index question_of_branch on assist.question (branch_id, id desc);

alter table assist.question enable row level security;
create policy technician_reads_own on assist.question for select to fsp_technician
  using (asked_by = (select user_id from app.me() where role = 'technician'));
create policy technician_asks on assist.question for insert to fsp_technician
  with check ((asked_by, branch_id) = (select user_id, branch_id from app.me() where role = 'technician'));
-- An answer is written once and does not change afterwards.
create policy answered_once on assist.question for update to fsp_technician
  using (outcome = 'open' and asked_by = (select user_id from app.me() where role = 'technician'))
  with check (true);
create policy owner_reads_all on assist.question for select to fsp_owner
  using (branch_id = any ((select app.branches_as('owner'))::smallint[]));

grant select on assist.question to fsp_owner, fsp_technician;
grant insert (branch_id, asked_by, body, manual_id, found, search_ms) on assist.question to fsp_technician;
grant update (outcome, sentences, why, answered_at, model, tokens_in, tokens_out, model_ms) on assist.question to fsp_technician;
