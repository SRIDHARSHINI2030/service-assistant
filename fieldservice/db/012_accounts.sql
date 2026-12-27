-- How people get an account, how they choose their password, and what slows down somebody who guesses.

-- Nobody types in a password for somebody else. The office makes a link that works once and for seven
-- days, and the person chooses a password with it. Until then the account has none.
alter table app_user alter column password_hash drop not null;
alter table app_user add column has_password boolean generated always as (password_hash is not null) stored;

-- An address can be used again after the account that had it was turned off.
alter table app_user drop constraint app_user_email_key;
create unique index one_account_for_an_email on app_user (email) where active;

-- A technician who has left stays in the old jobs and invoices, but cannot be booked any more.
alter table technician add column works boolean not null default true;

create table sign_in_link (
  user_id    bigint primary key references app_user on delete cascade,
  code_hash  bytea not null unique check (length(code_hash) = 32),
  expires_at timestamptz not null default now() + interval '7 days'
);

-- Only a hash of the email, because people sometimes type their password into the wrong box.
create table sign_in_try (
  id         bigint generated always as identity primary key,
  at         timestamptz not null default now(),
  email_hash bytea not null,
  address    cidr not null
);
create index sign_in_try_from on sign_in_try (address, at desc);

-- Who changed an account, a price or a rate, and when.
create table office_event (
  id  bigint generated always as identity primary key,
  at  timestamptz not null default now(),
  who text not null,
  what text not null
);

alter table sign_in_link enable row level security;
alter table sign_in_try enable row level security;
alter table office_event enable row level security;

create policy owner_reads on office_event for select to fsp_owner using ((select app.branches_as('owner')) is not null);
create policy owner_reads on app_user for select to fsp_owner using ((select app.branches_as('owner')) is not null);
create policy dispatcher_reads on app_user for select to fsp_dispatcher
  using (role = 'customer' and branch_id = any ((select app.branches_as('dispatcher'))::smallint[]));
grant select on office_event to fsp_owner;
grant select (id, branch_id, role, name, email, active, has_password) on app_user to fsp_owner, fsp_dispatcher;

create function app.note(what text) returns void
language sql security definer set search_path = public, app, pg_temp
as $$ insert into office_event (who, what) values (coalesce((select name from app.me()), 'System'), what) $$;

-- Signing in ---------------------------------------------------------------------------------------

-- Counts a try before the password is looked at, and gives the minutes to wait if there were too many:
-- in 15 minutes 5 for one account and 50 in all, from the same address. Only that address is stopped.
-- If the account itself were locked, anybody could keep a dispatcher out by guessing wrong on purpose.
create function app.may_try(given_email text, given_address inet) returns integer
language plpgsql security definer set search_path = public, pg_temp
as $$
declare
  -- One customer of an internet provider has a whole /64 of version 6 addresses.
  here cidr := network(case family(given_address) when 6 then set_masklen(given_address, 64) else given_address end);
  who bytea := sha256(convert_to(lower(given_email), 'UTF8'));
  span constant interval := '15 minutes';
  free_at timestamptz;
begin
  -- One after the other for each address. Otherwise a hundred tries in the same moment are all the first.
  perform pg_advisory_xact_lock(hashtextextended(here::text, 0));
  select max(t.at) + span into free_at from (
    (select at from sign_in_try where address = here and email_hash = who order by at desc offset 4 limit 1)
    union all
    (select at from sign_in_try where address = here order by at desc offset 49 limit 1)
  ) t;
  if free_at > clock_timestamp() then
    return ceil(extract(epoch from free_at - clock_timestamp()) / 60);
  end if;
  insert into sign_in_try (at, email_hash, address) values (clock_timestamp(), who, here);
  return 0;
end $$;

-- The right password: the tries before it are forgotten.
create function app.try_was_right(given_email text, given_address inet) returns void
language sql security definer set search_path = public, pg_temp
as $$
  delete from sign_in_try
  where email_hash = sha256(convert_to(lower(given_email), 'UTF8'))
    and address = network(case family(given_address) when 6 then set_masklen(given_address, 64) else given_address end);
  delete from sign_in_try where id in (select id from sign_in_try where at < now() - interval '1 day' for update skip locked);
$$;

-- Signing in again in the same browser ends the session that was there before.
drop function app.open_session(bigint, text, integer);
create function app.open_session(for_user bigint, session_key text, hours integer, old_key text) returns void
language sql security definer set search_path = public, pg_temp
as $$
  delete from session where expires_at < now() or token_hash = decode(old_key, 'hex');
  insert into session (token_hash, user_id, expires_at)
  values (decode(session_key, 'hex'), for_user, now() + make_interval(hours => hours));
$$;

create function app.session_left() returns integer
language sql stable security definer set search_path = public, pg_temp
as $$
  select ceil(extract(epoch from expires_at - now()))::integer from session
  where token_hash = decode(nullif(current_setting('app.session', true), ''), 'hex')
$$;

create function app.my_login() returns table (email text, password_hash text)
language sql stable security definer set search_path = public, app, pg_temp
as $$ select u.email, u.password_hash from app_user u where u.id = (select user_id from app.me()) $$;

-- A new password ends every other session of this person, and a link that is still open.
create function app.change_password(new_hash text) returns void
language plpgsql security definer set search_path = public, app, pg_temp
as $$
declare
  mine bigint := (select user_id from app.me());
begin
  update app_user set password_hash = new_hash where id = mine;
  delete from session where user_id = mine and token_hash <> decode(current_setting('app.session', true), 'hex');
  delete from sign_in_link where user_id = mine;
end $$;

-- Links --------------------------------------------------------------------------------------------

create function app.look_at_link(code_key text) returns table (name text, email text)
language sql stable security definer set search_path = public, pg_temp
as $$
  select u.name, u.email from sign_in_link l join app_user u on u.id = l.user_id and u.active
  where l.code_hash = decode(code_key, 'hex') and l.expires_at > now()
$$;

-- Gives the person's number, or nothing if the link was used, is too old, or was replaced by a new one.
create function app.use_link(code_key text, new_hash text) returns bigint
language plpgsql security definer set search_path = public, pg_temp
as $$
declare
  person bigint;
begin
  delete from sign_in_link l using app_user u
  where l.code_hash = decode(code_key, 'hex') and l.expires_at > now() and u.id = l.user_id and u.active
  returning l.user_id into person;
  if person is not null then
    update app_user set password_hash = new_hash where id = person;
    delete from session where user_id = person;
  end if;
  return person;
end $$;

-- The owner looks after the staff, and a dispatcher after the customers of the own branch.
create function app.looks_after(for_user bigint) returns boolean
language sql stable security definer set search_path = public, app, pg_temp
as $$
  select exists (
    select from app.me() me join app_user u on u.id = for_user
    where (me.role = 'owner' and u.role in ('dispatcher', 'technician'))
       or (me.role = 'dispatcher' and u.role = 'customer' and u.branch_id = me.branch_id)
  )
$$;

-- A new link takes the place of the old one.
create function app.make_link(for_user bigint, code_key text) returns boolean
language plpgsql security definer set search_path = public, app, pg_temp
as $$
declare
  person app_user;
begin
  select * into person from app_user where id = for_user and active and app.looks_after(for_user);
  if person.id is null then
    return false;
  end if;
  insert into sign_in_link (user_id, code_hash) values (for_user, decode(code_key, 'hex'))
  on conflict (user_id) do update set code_hash = excluded.code_hash, expires_at = excluded.expires_at;
  perform app.note(format('Made a sign-in link for %s, %s', person.name, person.role));
  return true;
end $$;

-- People ------------------------------------------------------------------------------------------

create function app.add_staff(new_name text, new_email text, new_role role_name, for_branch smallint) returns bigint
language plpgsql security definer set search_path = public, app, pg_temp
as $$
declare
  person bigint;
begin
  if (select role from app.me()) is distinct from 'owner' or new_role not in ('dispatcher', 'technician') then
    raise exception 'only the owner adds staff' using errcode = '42501';
  end if;
  insert into app_user (branch_id, role, name, email) values (for_branch, new_role, new_name, lower(new_email)) returning id into person;
  if new_role = 'technician' then
    insert into technician (branch_id, user_id, name) values (for_branch, person, new_name);
  end if;
  perform app.note(format('Added %s, %s in %s', new_name, new_role, (select name from branch where id = for_branch)));
  return person;
end $$;

create function app.change_person(for_user bigint, new_name text, new_email text) returns boolean
language plpgsql security definer set search_path = public, app, pg_temp
as $$
declare
  before app_user;
begin
  select * into before from app_user where id = for_user and app.looks_after(for_user) for update;
  if before.id is null then
    return false;
  end if;
  update app_user set name = new_name, email = lower(new_email) where id = for_user;
  update technician set name = new_name where user_id = for_user;
  if (before.name, before.email) <> (new_name, lower(new_email)) then
    -- The link went to the old address.
    delete from sign_in_link where user_id = for_user and before.email <> lower(new_email);
    perform app.note(format('Changed %s, %s to %s, %s', before.name, before.email, new_name, lower(new_email)));
  end if;
  return true;
end $$;

-- Turning an account off ends the sessions at once. A technician must not have booked jobs any more: the
-- same lock as for a booking makes sure that nobody books them in this very moment.
create function app.turn_account(for_user bigint, turn_on boolean) returns boolean
language plpgsql security definer set search_path = public, app, pg_temp
as $$
declare
  person app_user;
  tech bigint;
  open_jobs integer;
begin
  if (select role from app.me()) is distinct from 'owner' then
    return false;
  end if;
  select * into person from app_user where id = for_user and app.looks_after(for_user) for update;
  if person.id is null or person.active = turn_on then
    return person.id is not null;
  end if;

  select id into tech from technician where user_id = for_user for no key update;
  if tech is not null and not turn_on then
    select count(*) into open_jobs from booking k join job j on j.id = k.job_id
    where k.technician_id = tech and k.state = 'active' and j.status in ('booked', 'started');
    if open_jobs > 0 then
      raise exception '% jobs are still booked', open_jobs using errcode = 'FS006', detail = open_jobs;
    end if;
    -- A loan that has begun ends today, a later one does not begin.
    update loan l set canceled = l.first_day > d.today, last_day = case when l.first_day > d.today then l.last_day else d.today end
    from branch b cross join lateral (select (now() at time zone b.time_zone)::date as today) d
    where l.technician_id = tech and b.id = l.to_branch_id and not l.canceled and l.last_day > d.today;
  end if;

  update app_user set active = turn_on where id = for_user;
  update technician set works = turn_on where id = tech;
  delete from session where user_id = for_user;
  delete from sign_in_link where user_id = for_user;
  perform app.note(format('Turned the account of %s, %s %s', person.name, person.role, case when turn_on then 'on' else 'off' end));
  return true;
end $$;

create or replace function app.works_here(for_technician bigint, for_branch smallint, on_day date) returns boolean
language sql stable security definer set search_path = public, pg_temp
as $$
  select exists (select from technician where id = for_technician and works)
     and (exists (select from technician where id = for_technician and branch_id = for_branch)
       or exists (select from loan where technician_id = for_technician and to_branch_id = for_branch and not canceled
                                     and on_day between first_day and last_day))
$$;

-- Customers ---------------------------------------------------------------------------------------

grant insert (branch_id, name, phone, street, city), update (name, phone, street, city) on customer to fsp_dispatcher;

-- With an email address the customer can also sign in, answer quotes and pay. Without one the office does
-- everything by phone.
create function app.set_customer_email(for_customer bigint, new_email text) returns void
language plpgsql security definer set search_path = public, app, pg_temp
as $$
declare
  person customer;
  account bigint;
begin
  select * into person from customer
  where id = for_customer and branch_id = (select branch_id from app.me() where role = 'dispatcher') for update;
  if person.id is null then
    raise exception 'not a customer of this branch' using errcode = '42501';
  end if;
  if person.user_id is not null then
    perform app.change_person(person.user_id, person.name, new_email);
  else
    insert into app_user (branch_id, role, name, email) values (person.branch_id, 'customer', person.name, lower(new_email)) returning id into account;
    update customer set user_id = account where id = for_customer;
    perform app.note(format('Added %s, customer in %s', person.name, (select name from branch where id = person.branch_id)));
  end if;
end $$;

-- A phone call becomes a job in the same way as a request on the website.
grant insert (branch_id, customer_id, kind_id, details, wanted_on, wanted_part, request_key) on job to fsp_dispatcher;

grant execute on function app.may_try(text, inet), app.try_was_right(text, inet), app.open_session(bigint, text, integer, text),
  app.look_at_link(text), app.use_link(text, text) to fsp_web;
grant execute on function app.session_left() to fsp_web, fsp_owner, fsp_dispatcher, fsp_technician, fsp_customer;
grant execute on function app.my_login(), app.change_password(text) to fsp_owner, fsp_dispatcher, fsp_technician, fsp_customer;
grant execute on function app.make_link(bigint, text) to fsp_owner, fsp_dispatcher;
grant execute on function app.add_staff(text, text, role_name, smallint), app.change_person(bigint, text, text), app.turn_account(bigint, boolean) to fsp_owner;
grant execute on function app.set_customer_email(bigint, text) to fsp_dispatcher;
