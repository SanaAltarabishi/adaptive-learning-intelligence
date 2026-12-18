-- 0007: no admin / student split any more. Every course belongs to the user who created it.
alter table courses add column if not exists owner_id uuid;
create index if not exists courses_owner on courses (owner_id, created_at desc);

-- Courses that existed before this migration (created by the former admin) have no owner and
-- are invisible to everybody until you assign them. Run ONCE with your own user id
-- (Supabase -> Authentication -> Users -> copy the UID):
--
--   update courses set owner_id = '00000000-0000-0000-0000-000000000000' where owner_id is null;
--
-- After that you can enforce it:
--   alter table courses alter column owner_id set not null;
