-- What must happen together, whoever writes to the tables: a booking moves its job to "booked", a
-- finished job gets its draft invoice, and every step is kept in the history.

create function app.next_number(for_branch smallint, what text) returns integer
language sql security definer set search_path = public, pg_temp
as $$
  insert into branch_counter as c (branch_id, counts, last) values (for_branch, what, 10001)
  on conflict (branch_id, counts) do update set last = c.last + 1
  returning last
$$;

create function app.fill_new_job() returns trigger
language plpgsql security definer set search_path = public, app, pg_temp
as $$
begin
  new.number := app.next_number(new.branch_id, 'job');
  select k.planned_minutes, k.urgent into new.planned_minutes, new.urgent from job_kind k where k.id = new.kind_id;
  return new;
end $$;
create trigger fill_new_job before insert on job for each row execute function app.fill_new_job();

create function app.check_job_step() returns trigger
language plpgsql
as $$
begin
  if (old.status, new.status) not in (
    ('requested', 'booked'), ('requested', 'canceled'), ('booked', 'requested'),
    ('booked', 'started'), ('booked', 'canceled'), ('started', 'finished')
  ) then
    raise exception 'job % cannot go from % to %', old.id, old.status, new.status using errcode = 'FS001';
  end if;
  return new;
end $$;
create trigger check_job_step before update of status on job for each row execute function app.check_job_step();

create function app.keep_history() returns trigger
language plpgsql security definer set search_path = public, app, pg_temp
as $$
begin
  if tg_op = 'UPDATE' and old.status = new.status then
    return null;
  end if;
  insert into job_event (branch_id, job_id, who, what)
  values (new.branch_id, new.id, coalesce((select name from app.me()), 'System'), new.status::text);
  return null;
end $$;
create trigger keep_history after insert or update of status on job for each row execute function app.keep_history();

create function app.job_is_booked() returns trigger
language plpgsql security definer set search_path = public, app, pg_temp
as $$
begin
  update job set status = 'booked' where id = new.job_id;
  return null;
end $$;
create trigger job_is_booked after insert on booking for each row execute function app.job_is_booked();

-- Technicians choose a part and a quantity. Name and price come from the list.
create function app.fill_job_part() returns trigger
language plpgsql security definer set search_path = public, pg_temp
as $$
begin
  select p.name, p.price_cents into new.name, new.price_cents from part p where p.id = new.part_id;
  return new;
end $$;
create trigger fill_job_part before insert on job_part for each row execute function app.fill_job_part();

-- Money is kept in whole cents. Each line is rounded first and the tax is taken on the sum of the
-- lines, so the invoice always adds up as printed. Labor is billed by the minute.
create function app.draft_invoice() returns trigger
language plpgsql security definer set search_path = public, app, pg_temp
as $$
declare
  here branch;
  labor integer;
  parts integer;
  tax integer;
  bill bigint;
begin
  select * into here from branch where id = new.branch_id;
  labor := round(new.worked_minutes * here.labor_cents_per_hour / 60.0);
  select coalesce(sum(quantity * price_cents), 0) into parts from job_part where job_id = new.id;
  tax := round((labor + parts) * here.tax_rate);

  insert into invoice (branch_id, number, job_id, customer_id, tax_rate, subtotal_cents, tax_cents, total_cents)
  values (new.branch_id, app.next_number(new.branch_id, 'invoice'), new.id, new.customer_id, here.tax_rate,
          labor + parts, tax, labor + parts + tax)
  returning id into bill;

  insert into invoice_line (branch_id, invoice_id, position, what, quantity, price_cents, amount_cents)
  values (new.branch_id, bill, 1, 'Labor', format('%s h %s min', new.worked_minutes / 60, new.worked_minutes % 60), here.labor_cents_per_hour, labor);
  insert into invoice_line (branch_id, invoice_id, position, what, quantity, price_cents, amount_cents)
  select new.branch_id, bill, 1 + row_number() over (order by id), name, quantity::text, price_cents, quantity * price_cents
  from job_part where job_id = new.id;
  return null;
end $$;
create trigger draft_invoice after update of status on job
  for each row when (new.status = 'finished' and old.status <> 'finished') execute function app.draft_invoice();

-- What was done at this customer before, for the technician who is on the way there. The technician
-- cannot open those jobs, so only the date, the kind of work and the notes are given out.
create function app.earlier_work(for_job bigint)
returns table (finished_on date, kind text, work_notes text)
language sql stable security definer set search_path = public, app, pg_temp
as $$
  select (old.finished_at at time zone b.time_zone)::date, k.name, old.work_notes
  from booking mine
  join job j on j.id = mine.job_id
  join job old on old.customer_id = j.customer_id and old.id <> j.id and old.status = 'finished'
  join job_kind k on k.id = old.kind_id
  join branch b on b.id = old.branch_id
  where mine.job_id = for_job and mine.state = 'active' and mine.technician_id = app.my_technician()
  order by old.finished_at desc
  limit 3
$$;
grant execute on function app.earlier_work(bigint) to fsp_technician;
