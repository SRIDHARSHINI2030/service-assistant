-- Not everybody has an online account. The office can write down what a customer said on the phone, and
-- money that came in as a check, in cash or by bank transfer.

create function app.take_answer(for_quote bigint, here job, accept boolean, how text) returns quote
language plpgsql security definer set search_path = public, app, pg_temp
as $$
declare
  answered quote;
begin
  if accept then
    update quote set status = 'replaced' where job_id = here.id and status = 'accepted';
  end if;
  update quote set status = case when accept then 'accepted' else 'declined' end::quote_status, answered_at = now()
  where id = for_quote and status = 'sent' returning * into answered;
  if answered.id is null then
    raise exception 'quote % has moved on', for_quote using errcode = 'FS004';
  end if;
  perform app.keep_event(here.id, 'quote ' || answered.status, format('Quote %s, %s%s', answered.version, app.show_money(answered.total_cents), how));
  return answered;
end $$;

create or replace function app.answer_quote(for_quote bigint, accept boolean) returns void
language plpgsql security definer set search_path = public, app, pg_temp
as $$
declare
  here job := app.lock_job_of_quote(for_quote);
  answered quote;
begin
  if here.customer_id is distinct from app.my_customer() then
    raise exception 'quote % belongs to someone else', for_quote using errcode = 'FS004';
  end if;
  answered := app.take_answer(for_quote, here, accept, '');
  perform app.tell_office(here.id, format('J-%s: quote %s %s', here.number, answered.version, answered.status),
    format('%s has %s quote %s, %s.', (select name from customer where id = here.customer_id), answered.status, answered.version, app.show_money(answered.total_cents)));
end $$;

-- The customer gets the answer in writing, so that a misunderstanding shows at once.
create function app.answer_by_phone(for_quote bigint, accept boolean) returns void
language plpgsql security definer set search_path = public, app, pg_temp
as $$
declare
  here job := app.lock_job_of_quote(for_quote);
  answered quote;
begin
  if here.branch_id is distinct from (select branch_id from app.me() where role = 'dispatcher') then
    raise exception 'quote % belongs to another branch', for_quote using errcode = 'FS004';
  end if;
  answered := app.take_answer(for_quote, here, accept, ', on the phone');
  perform app.tell_customer(here.id, format('You %s quote %s', answered.status, answered.version),
    format('You %s quote %s, %s, on the phone. Please call us if this is not right.', answered.status, answered.version, app.show_money(answered.total_cents)));
end $$;

alter table payment alter column checkout_id drop not null;
alter table payment add column way text not null default 'card' check (way in ('card', 'check', 'cash', 'bank transfer'));
alter table payment add check ((way = 'card') = (checkout_id is not null));

create function app.receive_payment(for_invoice bigint, how text, on_day date) returns void
language plpgsql security definer set search_path = public, app, pg_temp
as $$
declare
  bill invoice;
  here branch;
  code text;
begin
  select * into bill from invoice where id = for_invoice and branch_id = (select branch_id from app.me() where role = 'dispatcher') for no key update;
  if bill.status is distinct from 'sent' then
    raise exception 'invoice % is not open', for_invoice using errcode = 'FS004';
  end if;
  select * into here from branch where id = bill.branch_id;
  if on_day not between (bill.sent_at at time zone here.time_zone)::date and (now() at time zone here.time_zone)::date then
    raise exception 'money for invoice % cannot come on %', for_invoice, on_day using errcode = 'FS007';
  end if;
  code := here.code || '-' || bill.number;
  insert into payment (branch_id, invoice_id, reference, amount_cents, way) values (bill.branch_id, bill.id, 'invoice ' || bill.id, bill.total_cents, how);
  -- For an earlier day only the day is known, so noon stands for it.
  update invoice set status = 'paid', paid_at = case when on_day = (now() at time zone here.time_zone)::date then now() else (on_day + time '12:00') at time zone here.time_zone end
  where id = bill.id;
  perform app.keep_event(bill.job_id, 'invoice paid', format('%s, %s, %s', code, app.show_money(bill.total_cents), how));
  perform app.tell_customer(bill.job_id, 'Thank you for your payment', format('We received %s for invoice %s, %s.', app.show_money(bill.total_cents), code, how));
end $$;

-- For a click on the wrong invoice. A card payment is a fact that the card company knows, too, and stays.
create function app.take_back_payment(for_invoice bigint) returns void
language plpgsql security definer set search_path = public, app, pg_temp
as $$
declare
  bill invoice;
begin
  select * into bill from invoice where id = for_invoice and branch_id = (select branch_id from app.me() where role = 'dispatcher') for no key update;
  delete from payment where invoice_id = bill.id and way <> 'card' and bill.status = 'paid';
  if not found then
    raise exception 'invoice % was not paid by hand', for_invoice using errcode = 'FS004';
  end if;
  update invoice set status = 'sent', paid_at = null where id = bill.id;
  perform app.keep_event(bill.job_id, 'payment taken back', format('%s, %s', (select code || '-' || bill.number from branch where id = bill.branch_id), app.show_money(bill.total_cents)));
end $$;

create or replace function app.keep_sent_document() returns trigger
language plpgsql security definer set search_path = public, pg_temp
as $$
declare
  may_change constant text[] := array['status', 'opened_at', 'answered_at', 'paid_at'];
  steps text[] := case tg_table_name
    when 'quote' then array['draft>sent', 'sent>accepted', 'sent>declined', 'sent>replaced', 'sent>withdrawn', 'accepted>replaced']
    else array['draft>sent', 'draft>paid', 'sent>paid', 'sent>void'] end;
begin
  if tg_op = 'DELETE' then
    if old.status <> 'draft' then
      raise exception '% % was sent and cannot be deleted', tg_table_name, old.id using errcode = 'FS005';
    end if;
    return old;
  end if;
  if old.status <> 'draft' and to_jsonb(new) - may_change <> to_jsonb(old) - may_change then
    raise exception '% % was sent and cannot be changed', tg_table_name, old.id using errcode = 'FS005';
  end if;
  -- The one way back: the office has just taken its own note of a payment away again.
  if tg_table_name = 'invoice' and old.status::text = 'paid' and new.status::text = 'sent' and new.total_cents > 0
     and not exists (select from payment where invoice_id = new.id) then
    return new;
  end if;
  if new.status <> old.status and not (old.status::text || '>' || new.status::text) = any (steps) then
    raise exception '% % cannot go from % to %', tg_table_name, old.id, old.status, new.status using errcode = 'FS004';
  end if;
  return new;
end $$;

grant execute on function app.answer_by_phone(bigint, boolean), app.receive_payment(bigint, text, date), app.take_back_payment(bigint) to fsp_dispatcher;
