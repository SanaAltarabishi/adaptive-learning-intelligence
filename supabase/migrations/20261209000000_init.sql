create extension if not exists vector;

create table if not exists courses (
  id uuid primary key default gen_random_uuid(),
  title text not null,
  language text not null default 'en',
  created_at timestamptz not null default now()
);

create table if not exists documents (
  id uuid primary key default gen_random_uuid(),
  course_id uuid not null references courses(id) on delete cascade,
  title text not null,
  source_uri text,
  content_hash text not null,
  created_at timestamptz not null default now(),
  unique (course_id, content_hash)
);

create table if not exists document_chunks (
  id uuid primary key default gen_random_uuid(),
  document_id uuid not null references documents(id) on delete cascade,
  course_id uuid not null references courses(id) on delete cascade,
  concept_id uuid,
  chunk_index int not null,
  content text not null,
  content_type text not null check (content_type in ('text','code','table','image','equation')),
  heading_path text[] not null default '{}',
  page int,
  metadata jsonb not null default '{}',
  embedding vector(384) not null,
  tsv tsvector generated always as (to_tsvector('simple', content)) stored
);
create index if not exists chunks_embedding_hnsw on document_chunks
  using hnsw (embedding vector_cosine_ops);
create index if not exists chunks_tsv_gin on document_chunks using gin (tsv);
create index if not exists chunks_course on document_chunks (course_id);

create table if not exists concepts (
  id uuid primary key default gen_random_uuid(),
  course_id uuid not null references courses(id) on delete cascade,
  name text not null,
  description text,
  unique (course_id, name)
);
create table if not exists concept_prerequisites (
  concept_id uuid not null references concepts(id) on delete cascade,
  prerequisite_id uuid not null references concepts(id) on delete cascade,
  primary key (concept_id, prerequisite_id),
  check (concept_id <> prerequisite_id)
);

create table if not exists questions (
  id uuid primary key default gen_random_uuid(),
  concept_id uuid not null references concepts(id) on delete cascade,
  stem text not null,
  options jsonb not null,
  correct_index int not null,
  difficulty real not null default 0.5 check (difficulty between 0 and 1),
  explanation text,
  source_chunk_ids uuid[] not null default '{}',
  status text not null default 'draft' check (status in ('draft','approved')),
  created_at timestamptz not null default now()
);

create table if not exists student_mastery (
  user_id uuid not null,
  concept_id uuid not null references concepts(id) on delete cascade,
  p_known real not null,
  attempts int not null default 0,
  updated_at timestamptz not null default now(),
  primary key (user_id, concept_id)
);

create table if not exists review_state (
  user_id uuid not null,
  concept_id uuid not null references concepts(id) on delete cascade,
  easiness real not null default 2.5,
  interval_days int not null default 0,
  repetitions int not null default 0,
  due_at timestamptz not null default now(),
  primary key (user_id, concept_id)
);

create table if not exists attempts (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null,
  question_id uuid not null references questions(id) on delete cascade,
  selected_index int not null,
  correct boolean not null,
  created_at timestamptz not null default now()
);

alter table courses enable row level security;
alter table documents enable row level security;
alter table document_chunks enable row level security;
alter table concepts enable row level security;
alter table concept_prerequisites enable row level security;
alter table questions enable row level security;
alter table student_mastery enable row level security;
alter table review_state enable row level security;
alter table attempts enable row level security;
-- No public policies: all access goes through the backend (direct Postgres connection).

create or replace function match_chunks(
  query_embedding vector(384),
  query_text text,
  p_course uuid,
  p_candidates int default 30,
  p_k int default 10,
  rrf_k int default 60
) returns table (
  id uuid, document_id uuid, content text, content_type text,
  heading_path text[], page int, metadata jsonb, score double precision
) language sql stable as $$
  with semantic as (
    select c.id, row_number() over (order by c.embedding <=> query_embedding) as r
    from document_chunks c where c.course_id = p_course
    order by c.embedding <=> query_embedding limit p_candidates
  ),
  lexical as (
    select c.id, row_number() over (
      order by ts_rank_cd(c.tsv, websearch_to_tsquery('simple', query_text)) desc) as r
    from document_chunks c
    where c.course_id = p_course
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
