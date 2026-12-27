-- What the assistant may know about past jobs: when, what kind, which unit, and the note of the
-- technician. The customer is left out. The row rule is the one of the platform: own branch only.

create table assist.unit (
  customer_id bigint primary key,
  branch_id   smallint not null,
  manual_id   smallint references assist.manual,   -- empty when there is no manual for it
  name        text not null check (name <> ''),
  foreign key (branch_id, customer_id) references customer (branch_id, id) on delete cascade
);
create index unit_manual on assist.unit (manual_id);

create table assist.past_job (
  job_id      bigint primary key references job on delete cascade,
  branch_id   smallint not null references branch,
  number      integer not null,
  finished_on date not null,
  kind        text not null,
  manual_id   smallint references assist.manual,
  unit        text,
  note        text not null,
  words       tsvector generated always as (to_tsvector('english', coalesce(unit, '') || ' ' || kind || ' ' || note)) stored
);
create index past_job_words on assist.past_job using gin (words);
create index past_job_branch on assist.past_job (branch_id, manual_id, finished_on desc);

-- Takes the customer out of a note: the name, also when only the first or last name is used, the
-- street, and everything that looks like a phone number or an email address. Names of other people
-- cannot be recognized this way.
create function assist.without_customer(note text, name text, street text) returns text
language plpgsql immutable set search_path = pg_catalog, pg_temp
as $$
declare
  part text;
begin
  note := regexp_replace(note, '[[:alnum:]._%+-]+@[[:alnum:].-]+\.[[:alpha:]]{2,}', '[email]', 'g');
  note := regexp_replace(note, '\+?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}', '[phone]', 'g');
  if street <> '' then
    note := regexp_replace(note, '\m' || regexp_replace(street, '([.*+?^${}()|\[\]\\])', '\\\1', 'g') || '\M', '[address]', 'gi');
  end if;
  foreach part in array array[name] || string_to_array(name, ' ') loop
    if length(part) > 1 then
      note := regexp_replace(note, '\m' || regexp_replace(part, '([.*+?^${}()|\[\]\\])', '\\\1', 'g') || '\M', '[customer]', 'g');
    end if;
  end loop;
  return note;
end $$;

-- One way into the table for all: called for a single job when it is finished, and for all jobs at
-- once when the assistant is set up.
create function assist.remember(only_job bigint default null) returns integer
language sql security definer set search_path = public, assist, app, pg_temp
as $$
  with new as (
    insert into assist.past_job (job_id, branch_id, number, finished_on, kind, manual_id, unit, note)
    select j.id, j.branch_id, j.number, (j.finished_at at time zone b.time_zone)::date, k.name, u.manual_id, u.name,
           assist.without_customer(j.work_notes, c.name, c.street)
    from job j
    join branch b on b.id = j.branch_id
    join job_kind k on k.id = j.kind_id
    join customer c on c.id = j.customer_id
    left join assist.unit u on u.customer_id = j.customer_id
    where j.status = 'finished' and (only_job is null or j.id = only_job)
    on conflict (job_id) do update
      set finished_on = excluded.finished_on, kind = excluded.kind, manual_id = excluded.manual_id,
          unit = excluded.unit, note = excluded.note
    returning 1
  )
  select count(*)::integer from new
$$;

create function assist.job_finished() returns trigger
language plpgsql security definer set search_path = public, assist, pg_temp
as $$
begin
  perform assist.remember(new.id);
  return null;
end $$;
create trigger remember_job after update of status, work_notes on job
  for each row when (new.status = 'finished') execute function assist.job_finished();

alter table assist.unit enable row level security;
alter table assist.past_job enable row level security;
create policy owner_all_branches on assist.past_job for select to fsp_owner
  using (branch_id = any ((select app.branches_as('owner'))::smallint[]));
create policy technician_own_branch on assist.past_job for select to fsp_technician
  using (branch_id = any ((select app.branches_as('technician'))::smallint[]));
grant select on assist.past_job to fsp_owner, fsp_technician;
