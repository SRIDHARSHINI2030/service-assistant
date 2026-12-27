-- Past jobs in the answers. They are searched with the rights of the person who asks: the functions here run as that
-- person, so the row rule of assist.past_job decides, and the job of another branch is never among the results.

alter table assist.past_job add column meaning halfvec(384);  -- empty until jobs/meaning.py has seen the note
create index past_job_without_meaning on assist.past_job (job_id) where meaning is null;

-- A note that is changed later loses its numbers, because they belong to the old text.
create function assist.forget_meaning() returns trigger
language plpgsql set search_path = pg_catalog, pg_temp
as $$ begin new.meaning := null; return new; end $$;
create trigger note_changed before update of note on assist.past_job
  for each row when (old.note is distinct from new.note) execute function assist.forget_meaning();

-- The names of all units, such as "Hallmere H3, 3 ton", and their manual, if there is one. Nothing about who has one.
create function assist.unit_names() returns table (name text, manual_id smallint)
language sql stable security definer set search_path = pg_catalog, pg_temp
as $$ select distinct u.name, u.manual_id from assist.unit u order by 1 $$;
create index past_job_unit on assist.past_job (branch_id, unit);

-- By words and by meaning, like the pages. The same note is often written many times ("New filter."), so only the
-- latest job with it counts. "manuals" or "units" say which units are meant, null means any.
create function assist.find_jobs(question text, meaning halfvec, manuals smallint[], units text[], how_many integer)
returns table (job_id bigint, score double precision)
language sql stable
as $$
  with q as (
    select replace(plainto_tsquery('english', question)::text, '&', '|')::tsquery as words
  ), by_words as (
    select w.note, max(w.finished) as latest, row_number() over (order by max(w.rank) desc, max(w.finished) desc) as place
    from (select p.note, array[p.finished_on - date '2000-01-01', p.job_id] as finished, ts_rank(p.words, q.words) as rank
          from assist.past_job p, q
          where p.words @@ q.words and (manuals is null or p.manual_id = any (manuals)) and (units is null or p.unit = any (units))
          order by rank desc, p.finished_on desc limit 1000) w
    group by w.note order by place limit 40
  ), by_meaning as (
    select n.note, max(n.finished) as latest, row_number() over (order by min(n.distance), max(n.finished) desc) as place
    from (select p.note, array[p.finished_on - date '2000-01-01', p.job_id] as finished, p.meaning <=> find_jobs.meaning as distance
          from assist.past_job p
          where p.meaning is not null and (manuals is null or p.manual_id = any (manuals)) and (units is null or p.unit = any (units))
          order by distance limit 1000) n
    group by n.note order by place limit 40
  )
  select max(f.latest[2])::bigint, sum(1.0 / (29 + f.place))::double precision as score
  from (select * from by_words union all select * from by_meaning) f
  group by f.note order by score desc, 1 desc limit how_many
$$;
revoke execute on function assist.find_jobs(text, halfvec, smallint[], text[], integer), assist.unit_names(), assist.forget_meaning() from public;
grant execute on function assist.find_jobs(text, halfvec, smallint[], text[], integer), assist.unit_names() to fsp_owner, fsp_technician;

-- What a technician types may name a customer. That name must not go to the model.
create index customer_name_words on customer using gin (to_tsvector('simple', name));
create index customer_street_lower on customer (branch_id, lower(street));

create function assist.without_people(question text) returns text
language plpgsql stable security definer set search_path = public, app, pg_temp
as $$
declare
  here smallint := (select branch_id from app.me());
  word text;
  street text;
  said text := question;
begin
  said := regexp_replace(said, '[[:alnum:]._%+-]+@[[:alnum:].-]+\.[[:alpha:]]{2,}', '[email]', 'g');
  said := regexp_replace(said, '(\+?1[ .-]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}', '[phone]', 'g');
  -- A street begins with a number: "412 Oak St".
  for street in select distinct c.street from customer c
    where (here is null or c.branch_id = here) and lower(c.street) in (
      select lower(array_to_string(w[n:n + k], ' '))
      from (select regexp_split_to_array(regexp_replace(said, '[,;:?!]|\.(?=\s|$)', '', 'g'), '\s+') as w) s,
           generate_subscripts(s.w, 1) as n, generate_series(1, 5) as k
      where s.w[n] ~ '^\d') loop
    said := regexp_replace(said, '\m' || regexp_replace(street, '([.*+?^${}()|\[\]\\])', '\\\1', 'g'), '[address]', 'gi');
  end loop;
  -- Words with a capital that are the name of a customer. The first word of a sentence always has a capital, so there
  -- it counts only with another name behind it, or with 's.
  for word in select distinct m[1] from regexp_matches(said, '(?:^|[^[:alnum:]])([[:upper:]][[:lower:]]+(?:[''-][[:upper:]][[:lower:]]+)?)', 'g') m loop
    if exists (select from customer c where (here is null or c.branch_id = here) and to_tsvector('simple', c.name) @@ plainto_tsquery('simple', word)) then
      said := regexp_replace(said, '([^.!?\s]\s+|\m(?:Mr|Mrs|Ms|Miss|Dr)\.?\s+)' || word || '\M', '\1[customer]', 'g');
      said := regexp_replace(said, '\m' || word || '(?=''s\M|\s+(?:[[:upper:]][[:lower:]]+|\[customer\]))', '[customer]', 'g');
    end if;
  end loop;
  return said;
end $$;
revoke execute on function assist.without_people(text) from public;
grant execute on function assist.without_people(text) to fsp_owner, fsp_technician;

alter table assist.question add column jobs bigint[] not null default '{}';  -- the past jobs that were found, best first
grant insert (jobs) on assist.question to fsp_technician;
