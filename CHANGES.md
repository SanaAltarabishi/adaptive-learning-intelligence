# Task 1: fixed, fully pre-generated placement test

Delete (stale copies; the plain-named files are the maintained ones):
- backend/tests/unit/test_next_question_context (1).py
- backend/tests/unit/test_placement_service (1).py
Renamed (they were the only copy): test_ownership (1).py -> test_ownership.py,
test_question_pipeline_source_exhaustion (1).py -> test_question_pipeline_source_exhaustion.py
(delete the old "(1)" files after copying these).

Apply the migration supabase/migrations/20261220000000_fixed_placement.sql, restart API and worker.
