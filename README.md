# Adaptive Learning Intelligence

Domain-agnostic RAG + adaptive learning backend (FastAPI, Supabase Postgres + pgvector, Ollama) and Flutter client.

Status: engineering scaffold with tested pure-logic modules (BKT, SM-2, graph, path, chunking, context, eval).
It is NOT production-ready until the checklist in docs/PRODUCTION_CHECKLIST.md is satisfied.

See docs/RUN.md for setup.

- what about the gema-3? and why we use it and is it better than what we've done?
- what we are doing here ? plain_parser
- in docling:  what about the annotationss in teh images ? the output is the markdown right?
- also what about the ollama if 200 so imidatly going to do something not waiting the full chunck
- also if we like to customize the stuffs
- what about the contextual ??
- to fix the problem with the vpn

- كرمال لما ما نلاقي الجواب :
## TODO — RAG Relevance & Abstention
- [ ] Implement a calibrated relevance gate after retrieval/reranking and before context assembly.
- [ ] Do not treat RRF scores as relevance probabilities.
- [ ] Preserve and evaluate Cross-Encoder scores when reranking is enabled.
- [ ] Define safe behavior when reranking is disabled or unavailable.
- [ ] Prevent the LLM from answering unsupported or out-of-course questions.
- [ ] Validate that generated claims and citations are supported by retrieved chunks.
- [ ] Build a labeled evaluation dataset containing answerable, partially answerable, and unanswerable questions.
- [ ] Evaluate retrieval quality, abstention accuracy, and citation accuracy.
- [ ] Calibrate thresholds using a separate validation set and verify on a held-out test set.

المشاكل التي اكتشفناها فعلياً
1. Retrieval Precision: يسترجع مصادر كثيرة غير مرتبطة بالسؤال.
2. Relevance Gate: لا يوجد فلتر موثوق كفاية لمنع السياق غير المرتبط من الوصول إلى Tutor.
3. Table Parsing: جدول Glossary تم استخراجه بشكل خاطئ.
4. Image Understanding: لم نثبت أن النظام يستطيع فهم الصور بصرياً.
5. Duplicate Content: بعض Captions تتكرر في أكثر من Chunk.

- app/ai/rag/evaluation/* only we need 'run_eval.py' for RAG results

## المشكلة: إمكانية تسجيل إجابة السؤال مرتين بسبب الطلبات المتزامنة (Race Condition)

### وصف المشكلة

في دالة `LearningService.answer()` يتم التحقق من أن السؤال لم تتم الإجابة عنه سابقاً في الجلسة:

```python
asked = self._quiz.asked_question_ids(session_id)

if q.id in asked:
    raise ConflictError("Question already answered in this session")
```

لكن هذا الفحص وحده لا يمنع التكرار عند وصول طلبين متزامنين، مثلما يحدث عندما يضغط الطالب على زر إرسال الإجابة مرتين بسرعة.

### كيف تحدث المشكلة؟

1. يصل طلب الإجابة الأول ويقرأ الأسئلة التي تمت الإجابة عنها.
2. يصل طلب الإجابة الثاني قبل تسجيل نتيجة الطلب الأول.
3. كلا الطلبين يجد أن السؤال لم تتم الإجابة عنه.
4. كلا الطلبين يكمل المعالجة ويسجل محاولة جديدة.
5. قد يتم احتساب الإجابة مرتين، وتحديث مستوى الإتقان والإحصائيات مرتين.

وجود `transaction` داخل `record_attempt()` لا يحل المشكلة وحده؛ لأنه لا يمنع الطلبين من اجتياز الفحص السابق للتسجيل.

### الحل المطلوب

اعتماد مستويين من الحماية:

**1. حماية على مستوى قاعدة البيانات (PostgreSQL)**

إضافة قيد `UNIQUE` يمنع تكرار السؤال نفسه ضمن الجلسة نفسها:

```sql
ALTER TABLE attempts
ADD CONSTRAINT uq_attempt_session_question
UNIQUE (session_id, question_id);
```

قبل إضافته، يجب التأكد من عدم وجود بيانات مكررة حالياً.

**2. حماية على مستوى Python**

داخل `LearningRepo.record_attempt()`:

- التقاط خطأ `UniqueViolation`.
- التأكد أن القيد المتسبب بالخطأ هو `uq_attempt_session_question`.
- تحويله إلى `ConflictError`.
- السماح بتمرير أي أخطاء أخرى دون إخفائها.

### النتيجة المتوقعة

- لا يمكن تسجيل إجابة السؤال نفسه مرتين في الجلسة نفسها.
- لا يتم تحديث الإتقان أو الإحصائيات مرتين بسبب الطلب المكرر.
- يرجع النظام HTTP `409 Conflict` عند محاولة الإجابة عن السؤال نفسه مجدداً.

### ملاحظة إضافية

هذا الحل يعالج تكرار السؤال نفسه، لكنه لا يمنع جميع مشاكل التزامن داخل الجلسة؛ مثلاً إرسال إجابتين لسؤالين مختلفين بالتزامن وتجاوز `quiz_max_attempts`.

هذه نقطة تحتاج حماية إضافية على مستوى الجلسة، وتُراجع بشكل منفصل.




done :
- remove unused file: generation folder, path.py
- depends on the lazy_generation and delete the extra unnessarry code in the `processor.py`
- adding options to ollama
- adding `active_question_count` to reduce the call
- Database Security Configuration – Row Level Security (RLS) Policies for Placement Sessions:
```
-- السماح للمستخدم بقراءة جلساته فقط
CREATE POLICY "Users can view own placement sessions"
ON public.placement_sessions
FOR SELECT
TO authenticated
USING (auth.uid() = user_id);


-- السماح للمستخدم بإنشاء جلساته فقط
CREATE POLICY "Users can create own placement sessions"
ON public.placement_sessions
FOR INSERT
TO authenticated
WITH CHECK (auth.uid() = user_id);


-- السماح للمستخدم بتحديث جلساته فقط
CREATE POLICY "Users can update own placement sessions"
ON public.placement_sessions
FOR UPDATE
TO authenticated
USING (auth.uid() = user_id)
WITH CHECK (auth.uid() = user_id);
```
- i cannot repate the password if it faild
- the sheet in flutter so large also the boxes i need them to be exist but hte number changes
- it taks so much time even when the INFO:     127.0.0.1:59296 - "GET /api/v1/courses HTTP/1.1" 200 OK it gives me that time out ? GoRouter: INFO: pushing /courses/6d897567-f1ba-4439-9d34-4ce59663071d
01:06:15.845 D/HTTP: GET /courses/6d897567-f1ba-4439-9d34-4ce59663071d/stages -> 200 (29680 ms)
01:06:15.847 D/StageMap: mastered 0/6 · recommended=start · 0:available/ready 1:locked/ready
2:locked/pending 3:locked/pending 4:locked/pending 5:locked/ready
01:06:16.253 D/HTTP: GET /courses/4d0e6a78-a205-413f-996d-a82da7bfbe3e/status -> 200 (5392 ms)
01:06:23.472 D/HTTP: GET /courses -> 200 (2951 ms)
01:06:30.947 D/HTTP: GET /courses -> 200 (1448 ms)
- the numbers also in the sheets not appears even thow it's ready
- when the corse rady i cannot enter it :)GoRouter: INFO: pushing /courses/4d0e6a78-a205-413f-996d-a82da7bfbe3e
01:13:36.730 D/HTTP: GET /courses/4d0e6a78-a205-413f-996d-a82da7bfbe3e/stages -> 200 (21913 ms)
01:13:36.732 D/StageMap: mastered 0/40 · recommended=done · 0:preparing/failed 1:locked/pending
2:locked/pending 3:locked/pending 4:locked/pending 5:locked/pending 6:locked/pending
7:locked/pending 8:locked/pending 9:locked/pending 10:locked/pending 11:locked/pending
12:locked/pending 13:locked/pending 14:locked/pending 15:locked/pending 16:locked/pending
17:locked/pending 18:locked/pending 19:locked/pending 20:locked/pending 21:locked/pending
22:locked/pending 23:locked/pending 24:locked/pending 25:locked/ready 26:locked/pending
27:locked/pending 28:locked/pending 29:locked/pending 30:locked/pending 31:locked/pending
32:locked/pending 33:locked/pending 34:locked/pending 35:locked/pending 36:locked/pending
37:locked/pending 38:locked/pending 39:locked/pending
01:13:57.527 W/HTTP: GET /courses/4d0e6a78-a205-413f-996d-a82da7bfbe3e/stages timed out after
30003 ms (limit 30s)
01:13:57.527 E/Provider: AutoDisposeFamilyAsyncNotifierProviderImpl<StageMapController,
StageMap, String> failed: ApiException(ApiErrorKind.timeout, status=null): The request took too
long. Please try again.
dart-sdk/lib/_internal/js_dev_runtime/private/ddc_runtime/errors.dart 274:3  throw_
package:adaptive_learning/core/networking/api_client.dart 149:7              <fn>
dart-sdk/lib/_internal/js_dev_runtime/patch/async_patch.dart 618:19          <fn>
dart-sdk/lib/_internal/js_dev_runtime/patch/async_patch.dart 643:23          <fn>
dart-sdk/lib/_internal/js_dev_runtime/patch/async_patch.dart 593:5           <fn>
dart-sdk/lib/async/zone.dart 967:54                                          runBinary
dart-sdk/lib/async/future_impl.dart 237:22                                   handleError
dart-sdk/lib/async/future_impl.dart 960:46                                   handleError



# Performance + streaming + realtime changes (UNTESTED against a real stack)

Files in this archive keep the original project paths (backend/, fronted/, supabase/, .env.example).
Copy them over the project. Nothing outside this list was touched. No existing migration was edited.

## What was actually verified
- Python syntax of every changed .py file (py_compile): OK.
- backend/tests/unit/test_streaming_and_events.py: 11 tests PASSED, but run against tiny stand-ins for
  pydantic_settings / psycopg / pgvector because the real packages could not be installed in the
  build sandbox. The existing test-suite, FastAPI routes, real PostgreSQL, Ollama, Flutter analyze and
  Flutter tests were NOT run. Run: `cd backend && pytest`, `cd fronted && flutter analyze && flutter test`.
- All SQL (stage_map_bundle, answer_context, migration) is UNTESTED against Postgres.

## Findings that changed the plan (the original plan was wrong about this code)
- JWT: algorithms were already pinned (HS256 / RS256+ES256). Only hardened (exp+sub required).
- Pool: already a shared psycopg_pool with prepare_threshold=None; repositories only wrap that
  thread-safe pool, so request-scoping them gains nothing. Left as is. db/pool.py unchanged
  (an existing test pins its settings).
- Embeddings: candidate texts and stems are already embedded in ONE batched call. Unchanged.
- LLM streaming existed in the provider (chat_stream) but had no endpoint/client. Added.
- Indexes: most already existed (see migration header). Only 3 genuinely missing ones were added.
- Supabase config.jsonc not changed: the app connects to the cloud session pooler (see .env.example).

## Modified / new files
Backend
- app/core/security.py: tokens must carry exp and sub.
- app/core/config.py, .env.example: DATABASE_LISTEN_URL, PRELOAD_MODELS, stage-events settings.
- app/core/events.py (NEW): ChangeBus - ONE dedicated LISTEN connection (own thread, works on Windows)
  fanning Postgres NOTIFY out to SSE subscribers; auto-reconnect; no DB polling.
- app/api/deps.py: get_reranker (single shared instance used by get_retriever), get_change_bus,
  preload_models(); close_llm_providers also clears get_retriever.
- app/main.py: lifespan preloads the embedder + the exact reranker instance requests reuse (failure
  only logs), starts/stops the ChangeBus.
- app/ai/agent/stage_tutor.py: ask() split into _prepare / _finalize shared by ask(), ask_stream() and
  new ask_events(), so streaming has identical grounding, citation sanitising and evidence gate.
  Student-state lookup now runs concurrently with retrieval (separate pooled connections).
- app/ai/llm/ollama_provider.py: mid-stream {"error":...} lines become LLMUnavailableError.
- app/api/v1/stage_chat.py: shared _prepare(); NEW POST /stages/{id}/chat/stream (NDJSON events
  delta/done/error). /chat unchanged. Auth + ownership + unlock run before streaming starts.
- app/api/v1/stages.py: NEW GET /courses/{id}/stages/events (SSE, ownership-checked, keep-alive,
  closes after STAGE_EVENTS_MAX_SECONDS so clients reconnect with a fresh token; 503 if bus is down).
- app/repositories/learning_repo.py: stage_map_bundle 7 queries -> 1 (every sub-select scoped through
  an owner CTE, COALESCE for empty aggregates); answer_context 7 -> 3 queries on the same connection.
- tests/conftest.py: PRELOAD_MODELS=false in tests. tests/unit/test_streaming_and_events.py (NEW).
Database
- supabase/migrations/20261219000000_realtime_and_hot_indexes.sql (NEW, additive): 3 indexes (no now()
  predicates) + triggers that NOTIFY on concepts/courses/concept_lessons changes. Apply with
  `supabase db push` yourself. LISTEN needs a session/direct connection, not the transaction pooler.
Flutter
- core/networking/api_client.dart: postJsonLines (NDJSON) and getEvents (SSE) with auth, 401 refresh,
  safe errors, chunk/UTF-8 re-assembly, idle timeout; cancelling the subscription closes the connection.
- features/learning/data/api_learning_repository.dart, domain/models.dart: chatStream, courseEvents,
  ChatMessage.isStreaming, stream event types.
- application/chat_controller.dart: streaming with 60 ms UI throttling, authoritative final event
  replaces streamed text, Stop, Retry, cancel on dispose, fallback to the blocking endpoint when
  streaming fails before the first token.
- presentation/stage_chat_panel.dart: Stop button, retry on error bubble, RepaintBoundary, follows
  new text only while the user is at the bottom, cheaper rendering while streaming.
- application/stage_map_controller.dart: push updates via SSE; 5 s polling only as fallback, 30 s safety
  refresh while the stream is healthy; reconnect with backoff.
- presentation/stage_screen.dart: lesson refresh on pushed update; safety timer 5 s -> 15 s.
- core/constants/app_strings.dart, test/api_client_stream_test.dart (NEW, not run).

## Not done (honest list)
- The requested whole-application architectural refactor (splitting deps.py, merging RAGTutor and
  StageTutor, breaking up LearningService.answer, race-condition audit of the quiz flow, prompt
  optimisation, worker graceful shutdown, API versioning, audit logging). It cannot be done safely
  without running the existing test-suite and database; I did not attempt it blindly.
- No before/after performance measurements were taken.
- Not exercised: real streaming against Ollama, SSE through your proxy/Flutter web, Postgres triggers.

## Known risks to check first
- On Flutter web, package:http streaming may buffer; the blocking fallback then applies.
- The request-log middleware is BaseHTTPMiddleware; check that streamed responses are not buffered.
- stage_map GET still enqueues jobs; the triggers it causes converge after one extra refresh.
- DATABASE_LISTEN_URL must be a session/direct URL if DATABASE_URL points at a transaction pooler.


# ROUND 2 - Lesson quality and the student journey

## What was wrong (root causes found in the code)
1. The lesson prompt asked for "a short micro-lesson under 180 words: key rule, one example, one
   mistake". Result: one paragraph. No objectives, no progression, no takeaways; the screen showed the
   generic label "Quick lesson" instead of a title.
2. If the model failed, or its text shared just 2 words with the source (the gate used), the app SAVED a
   raw 700-character source excerpt with a made-up "[1]" citation as the lesson - permanently, never
   retried. The "no material" note was saved the same way.
3. The lesson saw only the first 6 passages (<=3500 chars) while questions are generated from up to 40
   passages: the quiz could test things the lesson never taught.
4. Lessons knew nothing about the learning path (prerequisites, position) and the question generator
   knew nothing about what the lesson taught.
5. Opening a stage cost 8 sequential DB queries, and a missing lesson queued a full question-generation job.

## What changed
- learning/lesson_service.py (rewritten, simpler): model returns JSON {objectives, sections, example,
  common_mistake, key_points}; parse_lesson() validates it (>=2 objectives, >=2 real sections, an example,
  takeaways), citations to non-existent passages are stripped, grounding_ratio() requires >=35% of the
  lesson's words to appear in the course passages (setting LESSON_MIN_GROUNDING), one retry with feedback,
  then Markdown rendering. Prompt includes position in the path and already-studied prerequisites and
  uses the same material (40 passages, LESSON_CONTEXT_CHARS=7000) as question generation.
- Failure handling: a lesson that cannot be generated is stored as quality="fallback" ONLY if the student
  has nothing yet, is labelled as a draft in the app, and never replaces an existing lesson. If the model
  is down the job raises so the worker retries.
- supabase/migrations/20261219000100_lesson_quality.sql: concept_lessons.quality (existing rows ->
  'legacy', old excerpt placeholders -> 'fallback'). No data deleted; legacy/fallback lessons stay visible
  and are upgraded in the background.
- New job kind generate_lesson (jobs_repo.enqueue_lesson, priority above stage generation, one active per
  concept, worker handles it): opening a stage without a structured lesson no longer triggers question
  generation and does not change the stage's content_status.
- ai/content/concept_generator.py: the lesson's learning objectives are appended to the concept
  description given to the question generator (also for top-ups, read from the saved lesson), so questions
  test what was taught.
- learning_repo.lesson_context_bundle: 8 queries -> 1 (ownership-scoped). save_lesson/get_lesson carry
  quality. API: StageLessonOut.quality (new optional field, old clients unaffected).
- Flutter: lesson card shows the real title, a draft/upgrading indicator, and source chips; the lesson
  re-reads when the server pushes a change; safety timer 15 s.

## Verified vs not
- 19 backend tests passed in the sandbox (11 earlier + 8 new lesson tests) using stand-ins for
  pydantic_settings/psycopg/pgvector. They cover: structured output, ordering, citation stripping, learning
  path context in the prompt, retry, fallback labelling, off-topic rejection, never overwriting a better
  lesson, LLM-down behaviour, upgrade of legacy lessons (test_stage_lesson.py updated, needs FastAPI to run).
- NOT verified: quality of real lessons from your model (qwen2.5:7b may need LESSON_MIN_GROUNDING tuned and
  can be slow with 1100 output tokens), the SQL against Postgres, Flutter compile/analyze.
- Journey costs I did NOT change: next_question() still loads all questions + seen/asked ids on every
  question (about 5 queries); stage_detail endpoint is unused by the app and still uses the slow path.


# ROUND 3 - quiz step
- learning_repo.next_question_context + LearningService.next_question: 5 queries -> 1 per question
  (ownership-scoped; same errors). stage_detail endpoint now uses the one-query stage map.
- tests/unit/test_next_question_context.py (3 tests). Full sandbox total: 21 passed (stand-in packages).
- Still NOT done: splitting deps.py, merging the two tutors, breaking up LearningService.answer(),
  quiz race-condition audit; SQL and Flutter not executed.

# Round 6 - remove the verbatim-quote gate, constrain the model's output (apply over your project)

- validators.py: quote_in_source() deleted; evaluate_candidate() no longer takes evidence_quote / source_text /
  quote_min_chars. Grounding in the source is proven by the independent solver (it sees only the source). The stored
  checks still contain "grounded" (= solver agreed) so the questions.verified / questions.grounded columns and
  content_repo.py keep working unchanged.
- question_pipeline.py: the pre-check that rejected a question when its quote was not verbatim is gone; prompts no longer
  demand a verbatim quote (the field stays: it is used to track which source facts are already covered).
  Generation and solver calls now pass a JSON schema (DRAFT_SCHEMA, BATCH_SCHEMA, SOLVER_SCHEMA, SOLVER_BATCH_SCHEMA).
- llm/base.py, ollama_provider.py: json_mode may be a JSON-schema dict -> sent as Ollama's `format`, so the model can only
  emit that shape (4 options, integer correct_index, required fields). json_mode=True still means plain JSON.
  Needs an Ollama version with structured outputs (0.5+).
- Tests: updated 3 test files that used the removed arguments; replaced the "grounded" rejection cases with
  "a non-verbatim quote is accepted" and "calls are schema-constrained"; added an Ollama `format` test.
- Not touched: lesson_service.py (the lesson prompt could use the same schema trick; I do not have your current copy).
- Sandbox result: 130 passed, 1 failed (needs real FastAPI). test_worker_* / test_ownership etc. not runnable here.
