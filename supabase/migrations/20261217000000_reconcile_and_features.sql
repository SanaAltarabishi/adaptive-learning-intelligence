-- 0008: Reconcile migration conflicts (placement_sessions, questions.tier, duplicate indexes,
-- learning_plans), add BKT delta tracking (p_before/p_after), question verification flags,
-- per-stage lessons, study plan goal/daily_minutes, and RLS policies.

-- 1. Reconcile placement_sessions
create table if not exists public.placement_sessions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null,
  course_id uuid not null references public.courses(id) on delete cascade,
  status text not null default 'active',
  state jsonb not null default '{}'::jsonb,
  version integer not null default 0,
  level real,
  started_at timestamptz not null default now(),
  ended_at timestamptz
);

do $$
begin
  if exists (
    select 1 from information_schema.columns
    where table_schema = 'public' and table_name = 'placement_sessions' and column_name = 'lo'
  ) then
    alter table public.placement_sessions alter column lo drop not null;
    alter table public.placement_sessions alter column hi drop not null;
  end if;
end $$;

alter table public.placement_sessions
  add column if not exists state jsonb not null default '{}'::jsonb,
  add column if not exists version integer not null default 0,
  add column if not exists level real,
  add column if not exists started_at timestamptz not null default now(),
  add column if not exists ended_at timestamptz;

alter table public.placement_sessions drop constraint if exists placement_sessions_status_check;
alter table public.placement_sessions add constraint placement_sessions_status_check
  check (status in ('active', 'done', 'skipped'));

create unique index if not exists placement_one_active
  on public.placement_sessions (user_id, course_id) where status = 'active';
create unique index if not exists placement_one_final
  on public.placement_sessions (user_id, course_id) where status in ('done', 'skipped');

alter table public.placement_sessions enable row level security;

drop policy if exists "Users can view own placement sessions" on public.placement_sessions;
create policy "Users can view own placement sessions"
  on public.placement_sessions for select to authenticated
  using (auth.uid() = user_id);

drop policy if exists "Users can create own placement sessions" on public.placement_sessions;
create policy "Users can create own placement sessions"
  on public.placement_sessions for insert to authenticated
  with check (auth.uid() = user_id);

drop policy if exists "Users can update own placement sessions" on public.placement_sessions;
create policy "Users can update own placement sessions"
  on public.placement_sessions for update to authenticated
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

-- 2. Fix questions.tier default and add verification/grounding flags
alter table public.questions
  add column if not exists tier text,
  add column if not exists stem_embedding vector(384),
  add column if not exists verified boolean not null default false,
  add column if not exists grounded boolean not null default false;

update public.questions
set tier = case
  when difficulty < 0.4 then 'easy'
  when difficulty < 0.7 then 'medium'
  else 'hard'
end
where tier is null;

alter table public.questions alter column tier set default 'medium';
alter table public.questions alter column tier set not null;
alter table public.questions drop constraint if exists questions_tier_check;
alter table public.questions add constraint questions_tier_check
  check (tier in ('easy', 'medium', 'hard'));

-- 3. Deduplicate attempts unique index & store BKT before/after per attempt
drop index if exists public.attempts_session_question_uq;
create unique index if not exists uq_attempt_session_question
  on public.attempts (session_id, question_id) where session_id is not null;
create index if not exists attempts_user_question
  on public.attempts (user_id, question_id);

alter table public.attempts
  add column if not exists p_before real,
  add column if not exists p_after real;

-- 4. Concept micro-lessons (adapted per student mode: simplify/practice/challenge/revisit)
create table if not exists public.concept_lessons (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null,
  concept_id uuid not null references public.concepts(id) on delete cascade,
  mode text not null check (mode in ('practice', 'simplify', 'challenge', 'revisit')),
  title text not null,
  content text not null,
  sources jsonb not null default '[]'::jsonb,
  created_at timestamptz not null default now(),
  unique (user_id, concept_id, mode)
);
create index if not exists concept_lessons_lookup
  on public.concept_lessons (user_id, concept_id);
alter table public.concept_lessons enable row level security;

-- 5. Study plans table (create safely if missing, then add enhancements & RLS)
create table if not exists public.learning_plans (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null,
  course_id uuid not null references public.courses(id) on delete cascade,
  status text not null default 'draft' check (status in ('draft', 'active', 'superseded')),
  reason text,
  goal text,
  daily_minutes integer,
  plan jsonb not null,
  created_at timestamptz not null default now(),
  accepted_at timestamptz
);

alter table public.learning_plans
  add column if not exists goal text,
  add column if not exists daily_minutes integer;

create unique index if not exists learning_plans_one_active
  on public.learning_plans (user_id, course_id) where status = 'active';
create index if not exists learning_plans_owner
  on public.learning_plans (user_id, course_id, created_at desc);

alter table public.learning_plans enable row level security;
