# Adaptive Learning Intelligence

An adaptive-learning platform. A student uploads course material (PDF, DOCX, PPTX, HTML, images…),
and the system automatically:

1. parses and indexes it (RAG: hybrid vector + full-text search),
2. extracts a concept/stage path,
3. generates a structured lesson and **verified** multiple-choice questions for every stage,
4. tracks mastery per concept with **Bayesian Knowledge Tracing (BKT)**,
5. answers student questions through an **evidence-gated tutor** that cites the course passages.

**Stack:** FastAPI · Supabase (PostgreSQL + pgvector + Auth/RLS) · Ollama (local LLM) with optional
free cloud LLMs (Groq / Gemini, OpenAI-compatible) · Docling · sentence-transformers (E5) · Flutter client.

> Status: engineering scaffold. It is **not production-ready**; see
> [Known issues](#known-issues) and `docs/PRODUCTION_CHECKLIST.md`.

---

## Features

- Multi-format ingestion with layout-aware parsing (Docling): text, tables, code, formulas, image captions.
- Hybrid retrieval (vector + full-text, fused with RRF inside SQL) with optional cross-encoder reranking.
- Stage-by-stage ("lazy") content generation by a background worker; a stage opens as soon as it has
  `MIN_QUESTIONS_PER_STAGE` valid questions.
- Structured lessons (objectives, sections, example, common mistake, key points) with a grounding check.
- Question pipeline with automatic gates: shape, code execution in a sandbox, independent solver,
  duplicate detection (embeddings + lexical), pedagogical-fit budget.
- Placement (level) test that sets each stage's initial BKT probability and difficulty.
- Stage tutor: evidence gate, citation sanitising, post-hoc overlap check, abstention
  ("no relevant material"), quiz-aware hints that never reveal the answer.
- Streaming chat (NDJSON) and realtime stage updates (Postgres LISTEN/NOTIFY → SSE).
- LLM fallback chain: cloud → cloud2 → local Ollama.
- Personal study plans generated in the background.

---

## Repository layout
.
├── backend/
│ ├── app/
│ │ ├── main.py # FastAPI app, lifespan, middleware, error handlers
│ │ ├── worker.py # Background job worker (python -m app.worker)
│ │ ├── schemas.py # Pydantic request/response models
│ │ ├── api/ # deps.py (DI) + v1/{account,courses,study,assessment}.py
│ │ ├── ai/
│ │ │ ├── agent.py # StageTutor (evidence-gated, streaming)
│ │ │ ├── llm.py # Ollama / OpenAI-compatible / FallbackProvider
│ │ │ ├── content/ # concept_generator, question_pipeline, checks, course_builder
│ │ │ └── rag/ # parsing, chunking, embeddings, ingestion, retrieval, answering, evaluation
│ │ ├── learning/ # service (quiz/BKT), lesson_service, placement_service, studyplan
│ │ ├── repositories/ # learning_repo, content_repo, jobs_repo, plan_quiz_repo
│ │ ├── core/ # config, security (JWT), events (ChangeBus), errors, access
│ │ └── db/ # psycopg connection pool
│ ├── tests/
│ ├── eval_set.json # labelled retrieval-evaluation cases
│ └── requirements*.txt
├── fronted/ # Flutter client (Riverpod, GoRouter)
├── supabase/migrations/ # SQL migrations (additive)
├── docs/ # RUN.md, PRODUCTION_CHECKLIST.md
└── .env.example

---

## Prerequisites

- Python ≥ 3.10
- A Supabase project (PostgreSQL with `pgvector`)
- [Ollama](https://ollama.com) ≥ 0.5 (structured outputs) with a model, e.g. `qwen2.5:3b`
- Flutter SDK (for the client)
- Optional: a free Groq / Gemini API key for hosted LLMs

---

## Quick start

### 1. Database
```bash
supabase db push        # applies supabase/migrations/*
```

### 2. Backend
```bash
cd backend
python -m venv .venv
.venv\Scripts\activate            # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt   # or requirements.lock.txt for pinned versions
cp ../.env.example .env           # then fill in the values
uvicorn app.main:app --reload     # API on http://localhost:8000
```

### 3. Worker (separate terminal)
```bash
cd backend
python -m app.worker
```

### 4. Ollama
```bash
ollama pull qwen2.5:3b
```

### 5. Flutter client
```bash
cd fronted
flutter pub get
flutter run -d chrome
```

### Tests
```bash
cd backend && pytest
cd fronted && flutter analyze && flutter test
```

Evaluate retrieval quality (Hit@k, MRR, Precision/Recall/nDCG):
```bash
cd backend && python -m app.ai.rag.evaluation.run_eval eval_set.json
```

---

## Configuration (`.env`)

| Group | Variables |
|---|---|
| Database / Auth | `DATABASE_URL` (Supabase **session pooler**, port 5432), `DATABASE_LISTEN_URL` (session/direct, only for LISTEN/NOTIFY), `SUPABASE_URL`, `SUPABASE_JWT_SECRET` (legacy HS256 only; empty = JWKS) |
| LLM | `LLM_PROVIDER`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `GENERATION_OLLAMA_MODEL`, `LLM_TIMEOUT_SECONDS`, `LLM_KEEP_ALIVE` |
| Hosted LLMs | `CLOUD_*`, `CLOUD2_*` (OpenAI-compatible; empty key = 100% local) |
| Embeddings / rerank | `EMBEDDING_MODEL=intfloat/multilingual-e5-small`, `EMBEDDING_DIM=384`, `RERANK_ENABLED`, `RERANK_MODEL` |
| Mastery (BKT) | `MASTERY_THRESHOLD=0.95`, `BKT_P_INIT=0.2`, `BKT_P_LEARN=0.10`, `BKT_P_SLIP=0.1`, `BKT_P_GUESS=0.25` |
| Quiz | `QUIZ_MIN_ATTEMPTS=5`, `QUIZ_MAX_ATTEMPTS=10`, `MIN_QUESTIONS_PER_STAGE=5` |
| Generation | `LAZY_GENERATION`, `STAGE_TARGET_QUESTIONS=8`, `STAGE_MAX_ATTEMPTS=16`, `STAGE_TIME_BUDGET_SECONDS=240`, `STAGE_PREFETCH`, `WORKER_CONCURRENCY=1`, `MAX_CONCEPTS_PER_COURSE=30` |
| De-duplication | `DUP_HI=0.95`, `DUP_LO=0.90`, `OPTION_HI=0.95` |
| Misc | `PRELOAD_MODELS`, `AGENT_MAX_STEPS`, `CORS_ORIGINS`, `MAX_UPLOAD_MB`, `LOG_LEVEL` |

---

## API overview (`/api/v1`)

| Method | Path | Purpose |
|---|---|---|
| GET | `/courses` | List the user's courses |
| GET | `/courses/{id}/stages` | Stage map (status, p_known, recommended action) |
| GET | `/courses/{id}/stages/events` | SSE push of stage/lesson changes |
| GET | `/courses/{id}/profile` | Accuracy, streak, weak concepts, history |
| POST | `/stages/{concept_id}/retry` | Re-queue content generation |
| POST | `/stages/{concept_id}/chat` | Tutor reply (blocking) |
| POST | `/stages/{concept_id}/chat/stream` | Tutor reply (NDJSON: `delta` / `done` / `error`) |
| POST | `/stages/{concept_id}/quiz/start` | Start a quiz session |
| GET | `/quiz/{session_id}/next` | Next adaptive question |
| POST | `/quiz/{session_id}/answer` | Submit an answer → BKT update (409 if already answered) |
| POST | `/tutor/ask` | Course-level RAG question |

Interactive docs: `http://localhost:8000/docs`.

---

## How mastery works

For every answer, BKT updates `p_known` using `P_LEARN`, `P_SLIP`, `P_GUESS`. A stage is **mastered** when
`p_known ≥ MASTERY_THRESHOLD` and the minimum attempts are done; a session ends at `QUIZ_MAX_ATTEMPTS`.
The placement test sets the initial probability per concept and the difficulty/number of questions
(`plan_for_level`: beginner → 0.3, intermediate → 0.5, expert → 0.7 starting difficulty).

---

## Known issues

- **Relevance gate:** retrieval returns weakly related passages; RRF scores are not relevance
  probabilities. Needs a calibrated gate (cross-encoder scores) plus a labelled eval set
  (answerable / partial / unanswerable) with separate validation and test splits.
- **Table parsing:** a glossary table was extracted incorrectly.
- **Images:** visual understanding is not proven; only captions are indexed. Some captions repeat across chunks.
- **Concurrency:** a UNIQUE constraint `(session_id, question_id)` on `attempts` plus mapping
  `UniqueViolation → ConflictError` is required to prevent double-recording. Parallel answers to
  *different* questions can still exceed `QUIZ_MAX_ATTEMPTS` (needs session-level locking).
- **Performance:** stage-map requests took 20–30 s in tests and hit the 30 s client timeout.
- **Untested:** the streaming/SSE/migration changes were never run against a real PostgreSQL, Ollama or Flutter build.
- **Refactor backlog:** split `deps.py`, merge `RAGTutor`/`StageTutor`, break up `LearningService.answer()`,
  worker graceful shutdown, API versioning, audit logging.

---

## Security notes

- JWT tokens must contain `exp` and `sub`; algorithms are pinned (HS256, RS256, ES256).
- Row Level Security is enabled on user tables (e.g. `placement_sessions`: select/insert/update only where `auth.uid() = user_id`).
- Generated Python snippets are verified only after an AST allow-list check and run in a resource-limited subprocess.
- Retrieved passages are treated as data, not instructions (prompt-injection mitigation).

----