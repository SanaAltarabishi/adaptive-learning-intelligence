-- Additive. Distinguishes real structured lessons from old free-text lessons and from the
-- "source excerpt" placeholder, so the worker can upgrade the latter two without losing them.
alter table public.concept_lessons
  add column if not exists quality text not null default 'legacy'
  check (quality in ('structured', 'legacy', 'fallback'));

-- Rows written by the old code path that were only a raw excerpt (or the "no material" note).
update public.concept_lessons
   set quality = 'fallback'
 where quality = 'legacy'
   and (content like '**' || title || '** [1]%' or content like 'No indexed material was linked%');
