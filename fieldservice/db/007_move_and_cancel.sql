-- A booking can be moved or taken back as long as nobody has started the work.

alter table booking add column version integer not null default 1;
alter table job_event add column note text not null default '';

create or replace function app.check_job_step() returns trigger
language plpgsql
as $$
begin
  if (old.status, new.status) not in (
    ('requested', 'booked'), ('requested', 'canceled'), ('booked', 'requested'), ('booked', 'started'),
    ('booked', 'canceled'), ('started', 'finished'), ('canceled', 'requested')
  ) then
    raise exception 'job % cannot go from % to %', old.id, old.status, new.status using errcode = 'FS001';
  end if;
  -- The job may have been given to someone else while the technician's request was waiting. This runs
  -- when the wait is over and sees the booking as it is now.
  if new.status = 'started' and app.my_technician() is not null
     and not exists (select from booking where job_id = new.id and technician_id = app.my_technician() and state = 'active') then
    raise exception 'job % is not booked for this technician', new.id using errcode = 'FS001';
  end if;
  return new;
end $$;

create function app.booking_note(for_job bigint) returns text
language sql stable security definer set search_path = public, pg_temp
as $$
  select t.name || ', ' || to_char(k.starts_at at time zone b.time_zone, 'Dy, Mon FMDD, FMHH12:MI AM')
  from booking k join technician t on t.id = k.technician_id join branch b on b.id = k.branch_id
  where k.job_id = for_job and k.state = 'active'
$$;

create or replace function app.keep_history() returns trigger
language plpgsql security definer set search_path = public, app, pg_temp
as $$
begin
  if tg_op = 'UPDATE' and old.status = new.status then
    return null;
  end if;
  insert into job_event (branch_id, job_id, who, what, note)
  values (new.branch_id, new.id, coalesce((select name from app.me()), 'System'),
          case when tg_op = 'UPDATE' and new.status = 'requested' then 'back' else new.status::text end,
          case when new.status = 'booked' then coalesce(app.booking_note(new.id), '') else '' end);
  return null;
end $$;

create function app.keep_move() returns trigger
language plpgsql security definer set search_path = public, app, pg_temp
as $$
begin
  insert into job_event (branch_id, job_id, who, what, note)
  values (new.branch_id, new.job_id, coalesce((select name from app.me()), 'System'), 'moved', app.booking_note(new.job_id));
  return null;
end $$;
create trigger keep_move after update of technician_id, starts_at on booking
  for each row when (new.state = 'active' and (old.technician_id, old.starts_at) is distinct from (new.technician_id, new.starts_at))
  execute function app.keep_move();

-- Taking a job back or canceling it frees the technician in the same moment.
create function app.free_technician() returns trigger
language plpgsql security definer set search_path = public, pg_temp
as $$
begin
  update booking set state = 'canceled' where job_id = new.id and state = 'active';
  return null;
end $$;
create trigger free_technician after update of status on job
  for each row when (old.status = 'booked' and new.status in ('requested', 'canceled')) execute function app.free_technician();

create or replace function app.prepare_booking() returns trigger
language plpgsql security definer set search_path = public, pg_temp
as $$
begin
  if new.state = 'canceled' then
    return new;
  end if;
  -- A move touches two technicians. Everyone locks them in the order of their ids, so two dispatchers
  -- who swap two bookings at the same moment do not wait for each other.
  perform from technician where id in (new.technician_id, old.technician_id) order by id for no key update;
  if tg_op = 'UPDATE' then
    if (select status from job where id = new.job_id for no key update) <> 'booked' then
      raise exception 'the work on job % has started', new.job_id using errcode = 'FS001';
    end if;
    new.version := old.version + 1;
  end if;
  select new.ends_at + make_interval(mins => b.travel_minutes) into new.free_at from branch b where b.id = new.branch_id;
  return new;
end $$;

-- Dispatchers can take a job back, cancel it, or open a canceled one again. "Booked" comes from saving a
-- booking, "started" and "finished" from the technician.
create policy dispatcher_steps on job as restrictive for update to fsp_dispatcher
  using (true) with check (status in ('requested', 'canceled'));
grant update (status) on job to fsp_dispatcher;
grant update (technician_id, starts_at, ends_at) on booking to fsp_dispatcher;
