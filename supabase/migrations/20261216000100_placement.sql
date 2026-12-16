-- 0006: placement test (a short adaptive diagnostic when the student opens a course).
alter table student_mastery add column if not exists placed_out boolean not null default false;

create table if not exists placement_sessions (
  id         uuid primary key default gen_random_uuid(),
  user_id    uuid not null,
  course_id  uuid not null references courses(id) on delete cascade,
  status     text not null default 'active' check (status in ('active','done','skipped')),
  state      jsonb not null,
  version    integer not null default 0,
  level      real,
  started_at timestamptz not null default now(),
  ended_at   timestamptz
);
-- one running test, and one final result, per student and course
create unique index if not exists placement_one_active
  on placement_sessions (user_id, course_id) where status = 'active';
create unique index if not exists placement_one_final
  on placement_sessions (user_id, course_id) where status in ('done', 'skipped');
alter table placement_sessions enable row level security;
