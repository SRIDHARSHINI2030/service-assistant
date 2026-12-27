-- fsp_web is the only account the website uses. By itself it can read nothing. At the start of a
-- transaction it hands over the session key, the database looks up whose session that is, and the
-- transaction goes on with the rights of that person's role.

do $$
declare
  name text;
begin
  foreach name in array array['fsp_web', 'fsp_owner', 'fsp_dispatcher', 'fsp_technician', 'fsp_customer'] loop
    if not exists (select from pg_roles where rolname = name) then
      execute format('create role %I nologin', name);
    end if;
  end loop;
end $$;

grant fsp_owner, fsp_dispatcher, fsp_technician, fsp_customer to fsp_web with inherit false, set true;

revoke all on schema public from public;
create schema app;
alter default privileges revoke execute on functions from public;
grant usage on schema public, app to fsp_web, fsp_owner, fsp_dispatcher, fsp_technician, fsp_customer;

create function app.me()
returns table (user_id bigint, role role_name, name text, branch_id smallint, technician_id bigint, customer_id bigint)
language sql stable security definer set search_path = public, pg_temp
as $$
  select u.id, u.role, u.name, u.branch_id, t.id, c.id
  from session s
  join app_user u on u.id = s.user_id and u.active
  left join technician t on t.user_id = u.id
  left join customer c on c.user_id = u.id
  where s.token_hash = decode(nullif(current_setting('app.session', true), ''), 'hex')
    and s.expires_at > now()
$$;

-- The next three are what the row rules ask. Each answers null when the person signed in has another
-- role, so switching to a role that is not theirs shows nothing.
create function app.branches_as(wanted role_name) returns smallint[]
language sql stable security definer set search_path = public, app, pg_temp
as $$
  select case when me.role = 'owner' then (select array_agg(id) from branch) else array[me.branch_id] end
  from app.me() me
  where me.role = wanted
$$;

create function app.my_technician() returns bigint
language sql stable security definer set search_path = public, app, pg_temp
as $$ select technician_id from app.me() where role = 'technician' $$;

create function app.my_customer() returns bigint
language sql stable security definer set search_path = public, app, pg_temp
as $$ select customer_id from app.me() where role = 'customer' $$;

create function app.begin_work(session_key text)
returns table (user_id bigint, role role_name, name text, branch_id smallint, technician_id bigint, customer_id bigint)
language plpgsql
as $$
declare
  me record;
begin
  perform set_config('app.session', session_key, true);
  select * into me from app.me();
  if me.user_id is null then
    return;
  end if;
  perform set_config('role', 'fsp_' || me.role, true);
  return query select me.user_id, me.role, me.name, me.branch_id, me.technician_id, me.customer_id;
end $$;

create function app.find_login(given_email text)
returns table (user_id bigint, password_hash text)
language sql stable security definer set search_path = public, pg_temp
as $$ select id, password_hash from app_user where email = lower(given_email) and active $$;

create function app.open_session(for_user bigint, session_key text, hours integer) returns void
language sql security definer set search_path = public, pg_temp
as $$
  delete from session where expires_at < now();
  insert into session (token_hash, user_id, expires_at)
  values (decode(session_key, 'hex'), for_user, now() + make_interval(hours => hours));
$$;

create function app.close_session(session_key text) returns void
language sql security definer set search_path = public, pg_temp
as $$ delete from session where token_hash = decode(session_key, 'hex') $$;

grant execute on function app.me(), app.begin_work(text), app.find_login(text),
  app.open_session(bigint, text, integer), app.close_session(text) to fsp_web;
grant execute on function app.me(), app.branches_as(role_name), app.my_technician(), app.my_customer()
  to fsp_owner, fsp_dispatcher, fsp_technician, fsp_customer;
