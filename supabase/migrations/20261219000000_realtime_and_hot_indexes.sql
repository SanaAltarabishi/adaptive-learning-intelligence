-- Additive only. Realtime change notifications + the few indexes the hot queries lack.
-- (student_mastery / review_state already have (user_id, concept_id) primary keys, attempts
--  already has (user_id, question_id) and (session_id, question_id), quiz_sessions already has
--  (user_id, concept_id, status): none of those are duplicated here.)

-- stage_map_bundle / concepts(): "where course_id = ? order by order_index, name"
create index if not exists concepts_course_order
  on public.concepts (course_id, order_index, name);

-- due reviews: "where user_id = ? and due_at <= now()"  (no now() in the index predicate)
create index if not exists review_state_user_due
  on public.review_state (user_id, due_at);

-- profile history: "where user_id = ? order by created_at desc limit ?"
create index if not exists attempts_user_created
  on public.attempts (user_id, created_at desc);

-- NOTIFY the API process when something a student is waiting for changes. The payload is only
-- the course id; clients re-read through the normal, ownership-checked endpoints.
create or replace function public.notify_learning_change()
returns trigger
language plpgsql
set search_path = public
as $$
declare
  cid uuid;
begin
  if tg_table_name = 'courses' then
    cid := new.id;
  elsif tg_table_name = 'concepts' then
    if tg_op = 'DELETE' then cid := old.course_id; else cid := new.course_id; end if;
  else  -- concept_lessons
    select course_id into cid from public.concepts where id = new.concept_id;
  end if;
  if cid is not null then
    perform pg_notify('learning_changes', json_build_object('course_id', cid)::text);
  end if;
  return null;
end
$$;

drop trigger if exists concepts_notify_change on public.concepts;
create trigger concepts_notify_change
  after insert or delete or update of content_status, order_index on public.concepts
  for each row execute function public.notify_learning_change();

drop trigger if exists courses_notify_change on public.courses;
create trigger courses_notify_change
  after update of status on public.courses
  for each row execute function public.notify_learning_change();

drop trigger if exists concept_lessons_notify_change on public.concept_lessons;
create trigger concept_lessons_notify_change
  after insert or update on public.concept_lessons
  for each row execute function public.notify_learning_change();
