-- ownership
alter table courses add column if not exists owner_id uuid;
create index if not exists courses_owner on courses(owner_id);

-- Mastery stays unlocked after first reaching the configured threshold.
alter table student_mastery add column if not exists mastered_at timestamptz;
update student_mastery set mastered_at = updated_at
 where p_known >= 0.95 and mastered_at is null;

-- Question tier and cached stem vector.
alter table questions
  add column if not exists tier text check (tier in ('easy','medium','hard')),
  add column if not exists stem_embedding vector(384);
update questions set tier = case when difficulty < 0.4 then 'easy'
  when difficulty < 0.7 then 'medium' else 'hard' end where tier is null;
alter table questions alter column tier set not null;

-- Prevent answering a question twice in one session.
delete from attempts a using attempts b
 where a.session_id is not null and a.session_id = b.session_id
   and a.question_id = b.question_id and a.ctid > b.ctid;
create unique index if not exists uq_attempt_session_question
  on attempts(session_id, question_id) where session_id is not null;
create index if not exists attempts_user_question on attempts(user_id, question_id);

alter table quiz_sessions
  add column if not exists kind text not null default 'quiz' check (kind in ('quiz','review')),
  add column if not exists start_p real not null default 0.1;

create table if not exists placement_sessions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null,
  course_id uuid not null references courses(id) on delete cascade,
  status text not null default 'active' check (status in ('active','done')),
  lo int not null, hi int not null,
  probes jsonb not null default '[]',
  current_question_id uuid,
  created_at timestamptz not null default now(),
  ended_at timestamptz
);
create unique index if not exists placement_one_active
  on placement_sessions(user_id, course_id) where status = 'active';
alter table placement_sessions enable row level security;

create table if not exists learning_plans (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null,
  course_id uuid not null references courses(id) on delete cascade,
  status text not null default 'draft' check (status in ('draft','active','superseded')),
  reason text,
  plan jsonb not null,
  created_at timestamptz not null default now(),
  accepted_at timestamptz
);
create unique index if not exists learning_plans_one_active
  on learning_plans(user_id, course_id) where status = 'active';
create index if not exists learning_plans_owner
  on learning_plans(user_id, course_id, created_at desc);
alter table learning_plans enable row level security;
