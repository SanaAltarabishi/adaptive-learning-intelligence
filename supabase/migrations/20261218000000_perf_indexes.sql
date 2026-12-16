-- 0009: Partial indexes for fast non-blocking worker status checks on lessons & study plans
create index if not exists jobs_active_kind_concept
  on public.jobs (kind, (payload->>'concept_id'))
  where status in ('queued', 'running');

create index if not exists jobs_active_kind_course_user
  on public.jobs (kind, (payload->>'course_id'), (payload->>'user_id'))
  where status in ('queued', 'running');

create index if not exists jobs_recent_plan_by_course_user
  on public.jobs (kind, (payload->>'course_id'), (payload->>'user_id'), created_at desc);
