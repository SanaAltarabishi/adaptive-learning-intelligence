-- 0002: automatic content pipeline, stages/quiz sessions, reports

alter table courses
  add column if not exists status text not null default 'empty',
  add column if not exists status_detail text;
alter table courses drop constraint if exists courses_status_check;
alter table courses add constraint courses_status_check
  check (status in ('empty','processing','ready','failed'));

alter table concepts add column if not exists order_index int not null default 0;
create index if not exists chunks_concept on document_chunks (concept_id);

alter table questions drop constraint if exists questions_status_check;
update questions set status = 'active' where status = 'approved';
alter table questions add constraint questions_status_check
  check (status in ('draft','active','quarantined','rejected'));
alter table questions
  add column if not exists evidence_quote text,
  add column if not exists verification jsonb not null default '{}',
  add column if not exists origin text not null default 'auto',
  add column if not exists language text,
  add column if not exists attempts_count int not null default 0,
  add column if not exists correct_count int not null default 0,
  add column if not exists report_count int not null default 0;
create index if not exists questions_concept_status on questions (concept_id, status);

create table if not exists jobs (
  id uuid primary key default gen_random_uuid(),
  kind text not null,
  payload jsonb not null default '{}',
  status text not null default 'queued' check (status in ('queued','running','done','failed')),
  attempts int not null default 0,
  last_error text,
  run_after timestamptz not null default now(),
  created_at timestamptz not null default now(),
  started_at timestamptz,
  finished_at timestamptz
);
create index if not exists jobs_queue on jobs (status, run_after);

create table if not exists quiz_sessions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null,
  concept_id uuid not null references concepts(id) on delete cascade,
  status text not null default 'active' check (status in ('active','passed','failed')),
  attempts int not null default 0,
  correct int not null default 0,
  stars int not null default 0,
  started_at timestamptz not null default now(),
  ended_at timestamptz
);
create index if not exists quiz_sessions_user on quiz_sessions (user_id, concept_id, status);

alter table attempts add column if not exists session_id uuid
  references quiz_sessions(id) on delete set null;

create table if not exists question_reports (
  id uuid primary key default gen_random_uuid(),
  question_id uuid not null references questions(id) on delete cascade,
  user_id uuid not null,
  reason text not null check (reason in ('wrong_answer','unclear','off_topic','other')),
  note text,
  created_at timestamptz not null default now(),
  unique (question_id, user_id)
);

alter table jobs enable row level security;
alter table quiz_sessions enable row level security;
alter table question_reports enable row level security;

drop function if exists match_chunks(vector, text, uuid, int, int, int);
create or replace function match_chunks(
  query_embedding vector(384),
  query_text text,
  p_course uuid,
  p_candidates int default 30,
  p_k int default 10,
  rrf_k int default 60,
  p_concept uuid default null
) returns table (
  id uuid, document_id uuid, content text, content_type text,
  heading_path text[], page int, metadata jsonb, score double precision
) language sql stable as $$
  with semantic as (
    select c.id, row_number() over (order by c.embedding <=> query_embedding) as r
    from document_chunks c
    where c.course_id = p_course and (p_concept is null or c.concept_id = p_concept)
    order by c.embedding <=> query_embedding limit p_candidates
  ),
  lexical as (
    select c.id, row_number() over (
      order by ts_rank_cd(c.tsv, websearch_to_tsquery('simple', query_text)) desc) as r
    from document_chunks c
    where c.course_id = p_course and (p_concept is null or c.concept_id = p_concept)
      and c.tsv @@ websearch_to_tsquery('simple', query_text)
    order by ts_rank_cd(c.tsv, websearch_to_tsquery('simple', query_text)) desc
    limit p_candidates
  ),
  fused as (
    select coalesce(s.id, l.id) as id,
           coalesce(1.0 / (rrf_k + s.r), 0) + coalesce(1.0 / (rrf_k + l.r), 0) as score
    from semantic s full outer join lexical l on s.id = l.id
  )
  select c.id, c.document_id, c.content, c.content_type, c.heading_path, c.page,
         c.metadata, f.score
  from fused f join document_chunks c on c.id = f.id
  order by f.score desc limit p_k;
$$;
