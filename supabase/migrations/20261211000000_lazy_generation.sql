-- 0004: stage-by-stage (lazy) question generation.
-- A course becomes 'ready' as soon as its roadmap (concepts + prerequisites) exists.
-- Questions are then generated per concept, on demand, by small independent jobs.

alter table concepts
  add column if not exists content_status text not null default 'pending',
  add column if not exists content_error text,
  add column if not exists generated_at timestamptz;
alter table concepts drop constraint if exists concepts_content_status_check;
alter table concepts add constraint concepts_content_status_check
  check (content_status in ('pending','queued','generating','ready','failed'));

-- Student-requested work must jump ahead of background prefetch.
alter table jobs add column if not exists priority int not null default 0;
drop index if exists jobs_queue;
create index if not exists jobs_queue on jobs (status, priority desc, run_after, created_at);

-- Concepts that already have enough verified questions are ready.
update concepts k set content_status = 'ready', generated_at = now()
where content_status = 'pending'
  and (select count(*) from questions q where q.concept_id = k.id and q.status = 'active') >= 4;
