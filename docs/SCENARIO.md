# Target scenario and what is implemented

Everything signed-in users do is about **their own** courses. No admin, no roles.

| Area | Decision / behaviour | Status |
|---|---|---|
| Sign-in | Supabase; the JWT only gives `id` (+ email). `GET /auth/me` -> `{id, email}` | done |
| Ownership | `courses.owner_id`; every route checks it (`core/access.py`, `LearningService._stages`); foreign ids are 404; `tests/unit/test_ownership.py` proves it per route | done |
| Limits | 10 courses per user, 30 files per course, 2 courses processing at once | done |
| Course processing | ingestion, chunking, embeddings, then the worker extracts concepts + prerequisites and links chunks. The course is `ready` **without questions** (lazy generation) | done |
| Placement test | FIXED test: after processing, 8-10 concepts (evenly spread over the topological order; all if fewer) get 2 validated questions each, generated in the background; the course is `ready` only when the whole test is stored and frozen (`placement_items`). The student answers everything and submits once; grading is deterministic and gives a score and an initial BKT `p_init` per concept (`placement_concept_results`); stages are never skipped. No LLM call while answering | done |
| Stage map | recommended stage = due review, then in-progress, then first available; next stage content is prefetched | done |
| Quiz | starts at the student's level, +1 difficulty step after two right answers, -1 after a wrong one; unseen questions first, repeated ones move BKT at half weight; first pass needs >= 5 answers and p >= 0.95; mastery is sticky (`mastered_at`); double tap -> 409 | done |
| Review | 3 questions after mastery, 2 right = pass, never changes locks; SM-2 updated once per session | done |
| Questions | requested tier (0.3/0.5/0.7) is stored; after 20 attempts difficulty is calibrated from the real success rate; no question near the wanted difficulty -> background top-up job | done |
| Reports | one report quarantines the question (single owner, no human review) | done |
| Worker | several jobs in parallel (`WORKER_CONCURRENCY`, Semaphore); priorities: plan 15, lesson 12, questions 10, prefetch 1 | done (plan/lesson job kinds: not yet) |
| LLM | per-call output budgets (verdict 20 tokens, question 900, concepts 3500, answers 900), `num_ctx=6144`, `keep_alive` | done |
| App UI | English strings in `AppStrings` (Arabic/RTL later); my-courses home, file management, placement flow | done |
| Study plan | goal + daily time, LLM plan, fixed fallback, approve or revise (max 12/day); never locks/unlocks stages | **not started** |
| Lessons | generated from the concept's chunks, per-section embedding verification; per-course (no sharing) | **not started** |
| Stage screen | 6 options: lesson, tutor, quiz, simpler explanation, more examples, quiz tips / my mistakes (today: tutor + quiz) | **not started** |
| Parallel attempts | `PARALLEL_ATTEMPTS=2` inside one concept | **not started** (jobs already run in parallel) |
| Stored vectors | question stem vectors saved in pgvector | **not started** |
| UI polish | gradients, transitions, fade-ins, touch feedback, celebrations (only the placement screen has them so far) | partial |
