-- 0005: mastery that stays, one-time answers, quiz sessions with a level and a kind.

-- A stage stays mastered once the student passed it; later reviews only move the schedule.
alter table student_mastery add column if not exists mastered_at timestamptz;
update student_mastery set mastered_at = coalesce(updated_at, now())
 where p_known >= 0.95 and mastered_at is null;

-- The same answer can never be applied twice (double tap / retry).
delete from attempts a using attempts b
 where a.session_id is not null and a.session_id = b.session_id
   and a.question_id = b.question_id and a.ctid > b.ctid;
create unique index if not exists attempts_session_question_uq
  on attempts (session_id, question_id);

-- Quiz sessions remember the student's level at the start (difficulty staircase)
-- and whether they are a normal quiz or a 3-question review.
alter table quiz_sessions
  add column if not exists start_p real,
  add column if not exists kind text not null default 'quiz';
alter table quiz_sessions drop constraint if exists quiz_sessions_kind_check;
alter table quiz_sessions add constraint quiz_sessions_kind_check
  check (kind in ('quiz', 'review'));

-- One active session per student and stage (older duplicates are closed first).
update quiz_sessions s set status = 'failed', ended_at = now()
 where status = 'active' and exists (
   select 1 from quiz_sessions n where n.user_id = s.user_id and n.concept_id = s.concept_id
     and n.status = 'active' and n.started_at > s.started_at);
create unique index if not exists quiz_one_active_session
  on quiz_sessions (user_id, concept_id) where status = 'active';
