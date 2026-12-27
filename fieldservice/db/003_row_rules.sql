-- Hard part 1. Row rules decide which rows a person can touch; grants decide what they can do with
-- them. A table without a rule for a role shows that role nothing.
--
-- "(select app.branches_as(...))" is worked out once per query. Without the inner select PostgreSQL
-- would call the function again for every row.

do $$
declare
  name text;
begin
  for name in select tablename from pg_tables where schemaname = 'public' loop
    execute format('alter table %I enable row level security', name);
  end loop;

  foreach name in array array['customer', 'technician', 'job', 'job_part', 'job_event', 'booking', 'invoice', 'invoice_line'] loop
    execute format($rule$
      create policy owner_all_branches on %I for select to fsp_owner
        using (branch_id = any ((select app.branches_as('owner'))::smallint[]))$rule$, name);
    execute format($rule$
      create policy dispatcher_own_branch on %I for all to fsp_dispatcher
        using (branch_id = any ((select app.branches_as('dispatcher'))::smallint[]))
        with check (branch_id = any ((select app.branches_as('dispatcher'))::smallint[]))$rule$, name);
  end loop;
end $$;

-- Lists that all branches share.
create policy everyone_reads on job_kind for select to fsp_owner, fsp_dispatcher, fsp_technician, fsp_customer using (true);
create policy staff_reads on part for select to fsp_owner, fsp_dispatcher, fsp_technician using (true);

create policy own_branch on branch for select to fsp_owner, fsp_dispatcher, fsp_technician, fsp_customer
  using (id = any ((select coalesce(app.branches_as('owner'), app.branches_as('dispatcher'),
                                    app.branches_as('technician'), app.branches_as('customer')))::smallint[]));

-- Technicians: their own bookings, and what hangs on them.
create policy technician_self on technician for select to fsp_technician
  using (id = (select app.my_technician()));
create policy technician_own on booking for select to fsp_technician
  using (technician_id = (select app.my_technician()) and state = 'active');
create policy technician_reads on job for select to fsp_technician
  using (exists (select from booking b where b.job_id = job.id));
create policy technician_works on job for update to fsp_technician
  using (exists (select from booking b where b.job_id = job.id))
  with check (status in ('started', 'finished') and exists (select from booking b where b.job_id = job.id));
create policy technician_reads on customer for select to fsp_technician
  using (exists (select from job j where j.customer_id = customer.id));
create policy technician_reads on job_part for select to fsp_technician
  using (exists (select from job j where j.id = job_part.job_id));
create policy technician_adds on job_part for insert to fsp_technician
  with check (exists (select from job j where j.id = job_part.job_id and j.branch_id = job_part.branch_id and j.status = 'started'));

-- Customers: what is theirs.
create policy customer_self on customer for select to fsp_customer
  using (id = (select app.my_customer()));
create policy customer_reads on job for select to fsp_customer
  using (customer_id = (select app.my_customer()));
create policy customer_asks on job for insert to fsp_customer
  with check (customer_id = (select app.my_customer()) and status = 'requested');
create policy customer_reads on booking for select to fsp_customer
  using (state = 'active' and exists (select from job j where j.id = booking.job_id));

-- Rights. A right is added when a screen needs it, not before.
grant select on branch, job_kind, part, customer, technician, job, job_part, job_event, booking, invoice, invoice_line
  to fsp_owner, fsp_dispatcher;
grant insert (branch_id, job_id, technician_id, starts_at, ends_at) on booking to fsp_dispatcher;

grant select on branch, job_kind, part, customer, technician, job, job_part, booking to fsp_technician;
grant update (status, started_at, finished_at, worked_minutes, work_notes) on job to fsp_technician;
grant insert (branch_id, job_id, part_id, quantity) on job_part to fsp_technician;

grant select on branch, job_kind, customer, job, booking to fsp_customer;
grant insert (branch_id, customer_id, kind_id, details, wanted_on, wanted_part, request_key) on job to fsp_customer;
