-- Fixed, fully pre-generated placement test (replaces the adaptive, on-demand one).

-- Concepts chosen for the test of a course (chosen once, in topological order).
create table if not exists placement_concepts (
  course_id  uuid not null references courses(id) on delete cascade,
  concept_id uuid not null references concepts(id) on delete cascade,
  position   int  not null,
  primary key (course_id, concept_id),
  unique (course_id, position)
);

-- The frozen test: the validated questions every student of the course answers, in this order.
create table if not exists placement_items (
  course_id   uuid not null references courses(id) on delete cascade,
  question_id uuid not null references questions(id) on delete cascade,
  concept_id  uuid not null references concepts(id) on delete cascade,
  position    int  not null,
  primary key (course_id, question_id),
  unique (course_id, position)
);

-- One proficiency estimate per student and concept (tested = answered, otherwise estimated).
create table if not exists placement_concept_results (
  user_id    uuid not null,
  course_id  uuid not null references courses(id) on delete cascade,
  concept_id uuid not null references concepts(id) on delete cascade,
  session_id uuid references placement_sessions(id) on delete cascade,
  tested     boolean not null,
  correct    int not null default 0,
  total      int not null default 0,
  score      real not null check (score between 0 and 1),
  p_init     real not null check (p_init between 0 and 1),
  created_at timestamptz not null default now(),
  primary key (user_id, concept_id)
);
create index if not exists placement_results_course on placement_concept_results (user_id, course_id);

alter table placement_concepts enable row level security;
alter table placement_items enable row level security;
alter table placement_concept_results enable row level security;

-- Tests that were running in the old adaptive format cannot continue: let the student start again.
delete from placement_sessions where status = 'active' and not (state ? 'question_ids');
