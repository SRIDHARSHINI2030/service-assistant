-- The owner's overview reads one month of invoices and the few jobs that are not finished, out of
-- several years. These two indexes hold just that.

create index invoice_by_month on invoice (branch_id, sent_at) include (total_cents) where status in ('sent', 'paid');
create index job_open on job (branch_id) include (id, number, kind_id, status) where status in ('booked', 'started');
