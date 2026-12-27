-- Hard part 2. A technician's booked times can never overlap.
--
-- Looking first and saving afterwards does not work: two dispatchers who look in the same second both
-- see a free technician. Here the database compares each new booking with the stored ones while it
-- saves. If another transaction is just saving the same hour, this one waits for it and then decides.
-- The comparison covers every row, also those the row rules hide from the person who is saving.

alter table booking
  add column held tstzrange not null generated always as (tstzrange(starts_at, free_at, '[)')) stored;

alter table booking
  add constraint technician_held_once
  exclude using gist (technician_id with =, held with &&) where (state = 'active');

create unique index job_booked_once on booking (job_id) where state = 'active';

-- Bookings of one technician are saved one after the other. The rule above would hold without this,
-- but two saves that arrive together can each find the other half written and wait for each other.
-- PostgreSQL needs a second to notice that and then stops one of them with a deadlock error.
--
-- The time held includes the drive to the next job.
create function app.prepare_booking() returns trigger
language plpgsql security definer set search_path = public, pg_temp
as $$
begin
  perform from technician where id = new.technician_id for no key update;
  select new.ends_at + make_interval(mins => b.travel_minutes) into new.free_at from branch b where b.id = new.branch_id;
  return new;
end $$;

create trigger prepare_booking before insert or update of technician_id, starts_at, ends_at, state on booking
  for each row execute function app.prepare_booking();

-- The first start times at which a technician is free long enough. Weekends are offered only for the
-- day that was asked for.
create function app.next_free(for_technician bigint, minutes integer, from_day date, how_many integer)
returns table (day date, starts time)
language sql stable security definer set search_path = public, app, pg_temp
as $$
  select d.day, s.starts
  from technician t
  join branch b on b.id = t.branch_id and b.id = any (app.branches_as('dispatcher'))
  cross join lateral (select from_day + n as day from generate_series(0, 13) n) d
  cross join lateral (
    select b.opens_at + make_interval(mins => n) as starts
    from generate_series(0, (extract(epoch from b.closes_at - b.opens_at) / 60)::integer - minutes, 30) n
  ) s
  cross join lateral (select (d.day + s.starts) at time zone b.time_zone as at) i
  where t.id = for_technician
    and (extract(isodow from d.day) < 6 or d.day = from_day)
    and i.at > now()
    and not exists (
      select from booking k
      where k.technician_id = t.id and k.state = 'active'
        and k.held && tstzrange(i.at, i.at + make_interval(mins => minutes + b.travel_minutes), '[)')
    )
  order by i.at
  limit how_many
$$;
grant execute on function app.next_free(bigint, integer, date, integer) to fsp_dispatcher;
