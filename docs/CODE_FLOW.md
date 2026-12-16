# Backend Code Flow

These diagrams follow the current backend implementation. In function-flow diagrams, solid arrows represent calls and dashed arrows indicate dependency resolution, return values, or interface relationships. Labels identify asynchronous calls, thread offloads, and database operations.

## 1. System Architecture

```mermaid
flowchart LR
    AdminClient["Admin API caller"]

    subgraph API["FastAPI API process"]
        Main["backend/app/main.py<br/>app, lifespan"]
        Admin["backend/app/api/v1/admin.py<br/>create_course, upload_document,<br/>reprocess, course_status"]
        Security["backend/app/core/security.py<br/>current_user -> _decode"]
        Deps["backend/app/api/deps.py<br/>lru_cache dependency factories"]
        Ingest["backend/app/ai/rag/ingestion/pipeline.py<br/>IngestionPipeline"]
        Parser["backend/app/ai/rag/parsing/registry.py<br/>ParserRegistry"]
        ChunkRouter["backend/app/ai/rag/chunking/router.py<br/>ChunkRouter"]
        Embedder["backend/app/ai/rag/embeddings/st_embedder.py<br/>SentenceTransformerEmbedder"]
        ChunkStore["backend/app/ai/rag/retrieval/store.py<br/>ChunkStore"]
        JobsRepo["backend/app/repositories/jobs_repo.py<br/>JobsRepo"]
        ContentRepo["backend/app/repositories/content_repo.py<br/>ContentRepo"]
        LearningRepo["backend/app/repositories/learning_repo.py<br/>LearningRepo"]
    end

    subgraph Worker["Worker process"]
        WorkerMain["backend/app/worker.py<br/>main -> handle"]
        Processor["backend/app/ai/content/processor.py<br/>CourseProcessor"]
        Extractor["backend/app/ai/content/concept_extractor.py<br/>build_outline, extract_concepts, parse_concepts"]
        QuestionPipeline["backend/app/ai/content/question_pipeline.py<br/>QuestionPipeline"]
        Validators["backend/app/ai/content/validators.py<br/>check_shape, quote_in_source,<br/>evaluate_candidate"]
        Metrics["backend/app/ai/content/processing_metrics.py<br/>ProcessingMetrics"]
    end

    subgraph LLM["LLM provider layer"]
        Factory["backend/app/ai/llm/factory.py<br/>build_llm"]
        Interface["backend/app/ai/llm/base.py<br/>LLMProvider"]
        Ollama["backend/app/ai/llm/ollama_provider.py<br/>OllamaProvider, reused httpx.AsyncClient"]
    end

    Postgres[("PostgreSQL<br/>via DATABASE_URL")]
    Supabase["External Supabase Auth/JWKS<br/>JWT verification only"]
    OllamaService["External/local Ollama<br/>/api/chat"]
    Terminal["backend/app/core/logging.py<br/>Worker stdout logs"]

    AdminClient -->|"HTTP + bearer JWT"| Admin
    Admin --> Security
    Security -. "JWKS lookup when configured" .-> Supabase
    Admin -->|"Depends(get_pipeline)"| Deps
    Admin -->|"Depends(get_jobs_repo/get_content_repo)"| Deps
    Deps --> Ingest
    Deps --> ChunkStore
    Deps --> JobsRepo
    Deps --> ContentRepo
    Deps --> LearningRepo
    Ingest --> Parser
    Ingest --> ChunkRouter
    Ingest --> Embedder
    Ingest --> ChunkStore
    ChunkStore -->|"documents, document_chunks"| Postgres
    JobsRepo -->|"jobs table"| Postgres
    ContentRepo -->|"courses, concepts, questions"| Postgres
    LearningRepo -->|"course creation"| Postgres

    WorkerMain --> Deps
    Deps --> Processor
    Processor --> Extractor
    Processor --> QuestionPipeline
    QuestionPipeline --> Validators
    Processor --> ContentRepo
    QuestionPipeline --> ContentRepo
    Processor --> Embedder
    QuestionPipeline --> Embedder
    WorkerMain --> JobsRepo
    Processor --> Metrics
    Extractor --> Metrics
    QuestionPipeline --> Metrics
    Metrics --> Terminal

    Main --> Deps
    Deps --> Factory
    Factory --> Interface
    Interface -. "implemented by" .-> Ollama
    Ollama -->|"HTTP POST /api/chat"| OllamaService
```

The API and worker use cached dependencies within their respective processes. `get_pool`, repositories, the embedder, and provider factories are defined in `backend/app/api/deps.py`; the database connection pool is created by `backend/app/db/pool.py`. The backend verifies Supabase-signed JWTs; it does not call Supabase Auth for login. Database access is direct PostgreSQL using `DATABASE_URL`.

## 2. Function Call Graph

### Upload and ingestion

```mermaid
flowchart TB
    Route["backend/app/api/v1/admin.py<br/>admin.upload_document (async)"]
    Auth["backend/app/core/security.py<br/>current_user -> _decode"]
    GetPipeline["backend/app/api/deps.py<br/>get_pipeline"]
    GetContent["backend/app/api/deps.py<br/>get_content_repo"]
    GetJobs["backend/app/api/deps.py<br/>get_jobs_repo"]
    AsyncIngest["backend/app/ai/rag/ingestion/pipeline.py<br/>IngestionPipeline.ingest_file_async (async)"]
    SyncIngest["backend/app/ai/rag/ingestion/pipeline.py<br/>IngestionPipeline.ingest_file (sync, via asyncio.to_thread)"]
    Hash["backend/app/ai/rag/retrieval/store.py<br/>content_hash"]
    Find["backend/app/ai/rag/retrieval/store.py<br/>ChunkStore.find_document (DB read)"]
    Parse["backend/app/ai/rag/parsing/registry.py<br/>ParserRegistry.parse -> supports() -> parser.parse()"]
    Chunk["backend/app/ai/rag/chunking/router.py<br/>ChunkRouter.chunk"]
    Embed["backend/app/ai/rag/embeddings/st_embedder.py<br/>SentenceTransformerEmbedder.embed_passages"]
    Save["backend/app/ai/rag/retrieval/store.py<br/>ChunkStore.save_document (transactional DB write)"]
    Status["backend/app/repositories/content_repo.py<br/>ContentRepo.set_course_status (sync DB write)"]
    Enqueue["backend/app/repositories/jobs_repo.py<br/>JobsRepo.enqueue (sync DB write)"]
    Return["document_id, chunk_count, duplicate, job_id"]

    Route -. "verifies course ownership" .-> Auth
    Route -. "declares Depends(get_pipeline)" .-> GetPipeline
    Route -. "declares Depends(get_content_repo)" .-> GetContent
    Route -. "declares Depends(get_jobs_repo)" .-> GetJobs
    GetPipeline -. "returns pipeline" .-> Route
    GetContent -. "returns repository" .-> Route
    GetJobs -. "returns repository" .-> Route
    Route -->|"awaits"| AsyncIngest
    AsyncIngest -->|"await asyncio.to_thread"| SyncIngest
    SyncIngest --> Hash
    SyncIngest --> Find
    SyncIngest --> Parse
    SyncIngest --> Chunk
    SyncIngest --> Embed
    SyncIngest --> Save
    Route -->|"if not duplicate"| Status
    Route -->|"if not duplicate"| Enqueue
    Route --> Return
```

`upload_document` validates the extension and size, writes a temporary file, and awaits ingestion. A duplicate document returns without creating a processing job. For a new document, chunks and embeddings are stored first; the route then marks the course `processing`, enqueues a `process_course` job, and returns its ID.

Course creation and explicit reprocessing use these additional routes:

```mermaid
flowchart LR
    Create["backend/app/api/v1/admin.py<br/>create_course"]
    GetLearning["backend/app/api/deps.py<br/>get_repo"]
    Learning["backend/app/repositories/learning_repo.py<br/>LearningRepo.create_course"]
    Reprocess["backend/app/api/v1/admin.py<br/>reprocess"]
    StatusRoute["backend/app/api/v1/admin.py<br/>course_status"]
    GetContent["backend/app/api/deps.py<br/>get_content_repo"]
    Content["backend/app/repositories/content_repo.py<br/>course_status, set_course_status"]
    GetJobs["backend/app/api/deps.py<br/>get_jobs_repo"]
    Jobs["backend/app/repositories/jobs_repo.py<br/>JobsRepo.enqueue / latest_for_course"]
    DB[("PostgreSQL")]

    Create -. "declares Depends(get_repo)" .-> GetLearning
    GetLearning -. "returns LearningRepo" .-> Create
    Create --> Learning
    Learning --> DB
    Reprocess -. "declares Depends" .-> GetContent
    Reprocess -. "declares Depends" .-> GetJobs
    StatusRoute -. "declares Depends" .-> GetContent
    StatusRoute -. "declares Depends" .-> GetJobs
    GetContent -. "returns ContentRepo" .-> Reprocess
    GetJobs -. "returns JobsRepo" .-> Reprocess
    GetContent -. "returns ContentRepo" .-> StatusRoute
    GetJobs -. "returns JobsRepo" .-> StatusRoute
    Reprocess --> Content
    Reprocess --> Jobs
    StatusRoute --> Content
    StatusRoute --> Jobs
    Content --> DB
    Jobs --> DB
```

### Worker and question pipeline

```mermaid
flowchart TB
    Main["backend/app/worker.py<br/>worker.main (async poll loop)"]
    Requeue["backend/app/repositories/jobs_repo.py<br/>JobsRepo.requeue_stale (sync DB via asyncio.to_thread)"]
    Claim["backend/app/repositories/jobs_repo.py<br/>JobsRepo.claim_next (sync DB via asyncio.to_thread)"]
    Handle["backend/app/worker.py<br/>worker.handle(kind, payload, job_id)"]
    GetProcessor["backend/app/api/deps.py<br/>get_course_processor"]
    Process["backend/app/ai/content/processor.py<br/>CourseProcessor.process_course"]
    Run["backend/app/ai/content/processor.py<br/>CourseProcessor._run"]
    Outline["backend/app/repositories/content_repo.py<br/>ContentRepo.course_outline_items (DB via asyncio.to_thread)"]
    Build["backend/app/ai/content/concept_extractor.py<br/>build_outline"]
    Extract["backend/app/ai/content/concept_extractor.py<br/>extract_concepts"]
    ParseConcepts["backend/app/ai/content/concept_extractor.py<br/>parse_concepts"]
    Upsert["backend/app/repositories/content_repo.py<br/>upsert_concept / add_prerequisite / prerequisites"]
    Topo["backend/app/learning/graph.py<br/>topological_order"]
    ConceptEmbed["backend/app/ai/content/processing_metrics.py<br/>ProcessingMetrics.embed"]
    Assign["backend/app/ai/content/concept_linker.py<br/>assign_chunks"]
    AssignDB["backend/app/repositories/content_repo.py<br/>assign_chunk_concepts"]
    ConceptChunks["backend/app/repositories/content_repo.py<br/>concept_chunks"]
    ExtractCall["backend/app/ai/content/processing_metrics.py<br/>call_llm(operation=concept_extraction)"]
    Generate["backend/app/ai/content/question_pipeline.py<br/>QuestionPipeline.generate_for_concept"]
    Existing["backend/app/ai/content/question_pipeline.py<br/>QuestionSink.count_active / active_stems<br/>implemented by backend/app/repositories/content_repo.py (DB via asyncio.to_thread)"]
    ExistingEmbed["backend/app/ai/content/processing_metrics.py<br/>ProcessingMetrics.embed(existing_stems)"]
    DraftCall["backend/app/ai/content/processing_metrics.py<br/>call_llm(operation=generation)"]
    Schema["backend/app/ai/content/question_pipeline.py<br/>Draft.model_validate"]
    Deterministic["backend/app/ai/content/validators.py<br/>check_shape + quote_in_source"]
    Solve["backend/app/ai/content/question_pipeline.py<br/>QuestionPipeline._solve"]
    SolverCall["backend/app/ai/content/processing_metrics.py<br/>call_llm(operation=solver)"]
    Embed["backend/app/ai/content/processing_metrics.py<br/>ProcessingMetrics.embed"]
    Embedder["backend/app/ai/rag/embeddings/st_embedder.py<br/>SentenceTransformerEmbedder.embed_passages"]
    Evaluate["backend/app/ai/content/validators.py<br/>evaluate_candidate"]
    Save["backend/app/ai/content/question_pipeline.py<br/>QuestionSink.save_question -> ContentRepo.save_question (DB via asyncio.to_thread)"]
    Unparseable["Count unparseable; skip candidate"]
    SolverProvider["backend/app/ai/llm/base.py<br/>LLMProvider.generate (solver call)"]
    SolverPost["backend/app/ai/llm/ollama_provider.py<br/>OllamaProvider._post_chat (solver call)"]
    SolverResponse["Solver response returned to QuestionPipeline"]
    Complete["backend/app/repositories/jobs_repo.py<br/>JobsRepo.complete (DB via asyncio.to_thread)"]
    Fail["backend/app/repositories/jobs_repo.py<br/>JobsRepo.fail (DB via asyncio.to_thread)"]
    Provider["backend/app/ai/llm/base.py<br/>LLMProvider.generate -> OllamaProvider.generate"]
    Post["backend/app/ai/llm/ollama_provider.py<br/>OllamaProvider._post_chat -> AsyncClient.post"]

    Main --> Requeue
    Main --> Claim
    Main --> Handle
    Handle --> GetProcessor
    GetProcessor --> Process
    Process --> Run
    Run --> Outline
    Run --> Build
    Run --> Extract
    Extract --> ExtractCall
    ExtractCall --> Provider
    Extract --> ParseConcepts
    Run -->|"asyncio.to_thread"| Upsert
    Run --> Topo
    Run --> ConceptEmbed
    ConceptEmbed --> Embedder
    Run --> Assign
    Run -->|"asyncio.to_thread"| AssignDB
    Run --> ConceptChunks
    ConceptChunks -->|"returns chunk texts"| Generate
    Generate --> Existing
    Generate --> ExistingEmbed
    ExistingEmbed --> Embedder
    Generate --> DraftCall
    DraftCall --> Provider
    Generate --> Schema
    Schema -->|"valid draft"| Deterministic
    Schema -->|"parse/schema failure"| Unparseable
    Deterministic -->|"passes"| Solve
    Solve --> SolverCall
    SolverCall --> SolverProvider
    SolverProvider --> SolverPost
    SolverPost --> SolverResponse
    SolverResponse --> Embed
    Embed --> Embedder
    Embed --> Evaluate
    Deterministic -->|"fails"| Save
    Evaluate --> Save
    Main -->|"after handle returns"| Complete
    Main -->|"when handle raises"| Fail
    Provider --> Post
```

`QuestionPipeline` short-circuits schema, shape, and quote failures before solver and candidate embeddings. Those deterministic failures are saved as rejected questions; schema/JSON failures are counted as `unparseable` and skipped. Candidates that pass proceed through solver verification, embeddings, `evaluate_candidate`, and persistence.

## 3. Course Processing Sequence

### A. API upload request

```mermaid
sequenceDiagram
    participant Client as Admin caller
    participant Route as admin.upload_document (backend/app/api/v1/admin.py)
    participant Auth as current_user / _decode (backend/app/core/security.py)
    participant Ingest as IngestionPipeline (backend/app/ai/rag/ingestion/pipeline.py)
    participant Parser as ParserRegistry (backend/app/ai/rag/parsing/registry.py)
    participant Chunker as ChunkRouter (backend/app/ai/rag/chunking/router.py)
    participant Embedder as SentenceTransformerEmbedder (backend/app/ai/rag/embeddings/st_embedder.py)
    participant Store as ChunkStore (backend/app/ai/rag/retrieval/store.py)
    participant Content as ContentRepo (backend/app/repositories/content_repo.py)
    participant Jobs as JobsRepo (backend/app/repositories/jobs_repo.py)
    participant DB as PostgreSQL

    Client->>Route: POST /api/v1/admin/documents<br/>course_id + file + bearer JWT
    Route->>Auth: dependency validation
    Auth-->>Route: CurrentUser (course owner)
    Route->>Route: validate extension/size; write temporary file
    Route->>Ingest: await ingest_file_async(path, course_id, title)
    Note over Ingest: Runs ingest_file in a worker thread
    Ingest->>Store: find_document(course_id, sha256)
    Store->>DB: SELECT document by content hash
    DB-->>Store: existing ID or none
    alt duplicate
        Store-->>Ingest: existing document ID
        Ingest-->>Route: IngestResult(duplicate=true, chunks=0)
        Route-->>Client: document_id, duplicate=true, job_id=null
    else new document
        Ingest->>Parser: parse(path)
        Parser-->>Ingest: elements
        Ingest->>Chunker: chunk(elements)
        Chunker-->>Ingest: chunks
        Ingest->>Embedder: embed_passages(chunk contents)
        Embedder-->>Ingest: vectors
        Ingest->>Store: save_document(course, chunks, vectors)
        Store->>DB: transaction: insert document + document_chunks
        DB-->>Store: document ID
        Store-->>Ingest: document ID
        Ingest-->>Route: IngestResult(document_id, chunk_count)
        Route->>Content: set_course_status(processing)
        Content->>DB: UPDATE courses
        Route->>Jobs: enqueue(process_course, {course_id})
        Jobs->>DB: INSERT jobs row
        Jobs-->>Route: job_id
        Route-->>Client: document_id, chunks, duplicate=false, job_id
    end
```

`POST /api/v1/admin/courses/{course_id}/reprocess` skips ingestion and enqueues the same job kind for an existing course. These endpoints require a valid user JWT and verify that the course belongs to that user; there are no admin/student roles.

### B. Background course processing

```mermaid
sequenceDiagram
    participant Worker as worker.main (backend/app/worker.py)
    participant Jobs as JobsRepo (backend/app/repositories/jobs_repo.py)
    participant DB as PostgreSQL
    participant Handler as worker.handle (backend/app/worker.py)
    participant Deps as get_course_processor (backend/app/api/deps.py)
    participant Processor as CourseProcessor (backend/app/ai/content/processor.py)
    participant Content as ContentRepo (backend/app/repositories/content_repo.py)
    participant LLM as LLMProvider / OllamaProvider (backend/app/ai/llm/base.py; ollama_provider.py)
    participant Extractor as concept_extractor.py (backend/app/ai/content/concept_extractor.py)
    participant Ollama as Ollama /api/chat
    participant Pipeline as QuestionPipeline (backend/app/ai/content/question_pipeline.py)
    participant Embedder as SentenceTransformerEmbedder (backend/app/ai/rag/embeddings/st_embedder.py)
    participant Metrics as ProcessingMetrics (backend/app/ai/content/processing_metrics.py)

    loop poll every worker_poll_seconds
        Worker->>Jobs: requeue_stale(minutes) [sync via thread]
        Jobs->>DB: UPDATE stale running jobs
        Worker->>Jobs: claim_next() [sync via thread]
        Jobs->>DB: atomically claim queued row, increment attempts
    end
    Jobs-->>Worker: {id, kind, payload, attempts}
    Worker->>Handler: handle(kind, payload, job_id)
    Handler->>Deps: get_course_processor()
    Deps-->>Handler: cached CourseProcessor
    Handler->>Processor: process_course(course_id, job_id)
    Processor->>Metrics: emit processing_started / model_configured (status=not_verified)
    Processor->>Content: set_course_status(processing) [thread]
    Processor->>Content: course_outline_items(course_id) [thread]
    Content->>DB: SELECT document_chunks
    Content-->>Processor: heading paths and text
    Processor->>Metrics: emit extraction_started
    Processor->>Extractor: build_outline(items)
    Processor->>Extractor: extract_concepts(outline, max_concepts, metrics)
    Extractor->>Metrics: call_llm(operation=concept_extraction)
    Metrics->>LLM: await generate(concept extraction JSON)
    LLM->>Ollama: POST /api/chat
    Ollama-->>LLM: response
    LLM-->>Metrics: concept JSON
    Metrics-->>Extractor: concept JSON
    Extractor->>Extractor: parse_concepts(response)
    Extractor-->>Processor: ConceptDraft list
    Processor->>Metrics: add_stage_duration / emit extraction_completed
    Processor->>Content: upsert_concept / add_prerequisite [thread]
    Processor->>Content: prerequisites(course_id) [thread]
    Processor->>Metrics: embed concept names/descriptions
    Metrics->>Embedder: embed_passages [asyncio.to_thread]
    Processor->>Content: chunk_embeddings(course_id) [thread]
    Processor->>Processor: assign_chunks(chunk vectors, concept vectors)
    Processor->>Content: assign_chunk_concepts(mapping) [thread]

    loop each concept, sequentially
        Processor->>Content: concept_chunks(concept_id) [thread]
        Processor->>Pipeline: generate_for_concept(..., target, max_attempts, metrics)
        Pipeline->>Content: count_active(concept_id) [thread]
        Content->>DB: SELECT active question count
        DB-->>Content: active count
        Content-->>Pipeline: active count
        opt active count is below target
            Pipeline->>Content: active_stems(concept_id) [thread]
            Content->>DB: SELECT active question stems
            DB-->>Content: stems
            Content-->>Pipeline: stems
            opt existing stems are present
                Pipeline->>Metrics: embed(operation=existing_stems)
                Metrics->>Embedder: embed_passages(stems) [asyncio.to_thread]
            end
        loop attempts until target reached or max_attempts
            Pipeline->>Pipeline: build_source(chunks, attempt)
            Pipeline->>Metrics: call_llm(operation=generation)
            Metrics->>LLM: await generate(question JSON)
            LLM->>Ollama: POST /api/chat
            Ollama-->>LLM: response
            LLM-->>Pipeline: draft JSON
            Pipeline->>Pipeline: Draft.model_validate
            Pipeline->>Pipeline: shuffle_options
            Pipeline->>Pipeline: check_shape + quote_in_source
            alt schema or deterministic checks fail
                Pipeline->>Content: save_question(status=rejected) if schema-valid
                Pipeline->>Metrics: record rejection reason
            else checks pass
                Pipeline->>Metrics: call_llm(operation=solver)
                Metrics->>LLM: await generate(solver JSON)
                LLM->>Ollama: POST /api/chat
                Ollama-->>LLM: response
                LLM-->>Pipeline: answer_index
                Pipeline->>Metrics: embed candidate vectors
                Metrics->>Embedder: embed_passages [asyncio.to_thread]
                Pipeline->>Pipeline: evaluate_candidate
                Pipeline->>Content: save_question(active or rejected) [thread]
                Pipeline->>Metrics: record result/reasons
            end
        end
        end
    end
    Processor->>Content: set_course_status(ready, summary) [thread]
    Processor->>Metrics: emit processing_finished
    Processor-->>Worker: summary
    Worker->>Jobs: complete(job_id) [thread]
    Jobs->>DB: UPDATE job status=done
```

On processing exceptions, `CourseProcessor.process_course` marks the course failed and re-raises; the worker records job failure and either requeues it with a delay or marks it failed after `job_max_attempts`. Metrics include job/course IDs and durations; `ProcessingMetrics.emit` logs structured records to stdout without logging prompts or source text.

## 4. Worker Lifecycle

```mermaid
flowchart TD
    Start["python -m app.worker<br/>backend/app/worker.py"] --> Setup["worker.main: get_settings()<br/>setup_logging(); get_jobs_repo()"]
    Setup --> Try["Enter try/finally"]
    Try --> Provider["get_generation_llm()<br/>lru-cached provider/client"]
    Provider --> Poll["JobsRepo.requeue_stale<br/>backend/app/repositories/jobs_repo.py<br/>asyncio.to_thread"]
    Poll --> Claim["JobsRepo.claim_next<br/>backend/app/repositories/jobs_repo.py<br/>asyncio.to_thread; SKIP LOCKED"]
    Claim --> HasJob{"Job claimed?"}
    HasJob -->|"no"| Sleep["asyncio.sleep(worker_poll_seconds)"]
    Sleep --> Poll
    HasJob -->|"yes"| LogStart["Log job_id, course_id, attempt"]
    LogStart --> Handle["worker.handle(kind, payload, job_id)<br/>backend/app/worker.py"]
    Handle --> Process["get_course_processor().process_course(...)<br/>backend/app/api/deps.py<br/>backend/app/ai/content/processor.py"]
    Process --> Outcome{"Processing succeeded?"}
    Outcome -->|"yes"| Complete["JobsRepo.complete(job_id)<br/>backend/app/repositories/jobs_repo.py<br/>done"]
    Complete --> Poll
    Outcome -->|"no"| Fail["JobsRepo.fail(job_id, error,<br/>job_max_attempts)<br/>backend/app/repositories/jobs_repo.py"]
    Fail --> Retry{"attempts < max?"}
    Retry -->|"yes"| Delay["Requeue with run_after = now + 30s x attempts"]
    Retry -->|"no"| Dead["Job status = failed"]
    Delay --> Poll
    Dead --> Poll
    Poll -. "Cancellation or uncaught loop error" .-> Finally["finally"]
    Finally --> Close["close_llm_providers()<br/>backend/app/api/deps.py<br/>deduplicate, aclose, clear LLM caches"]
```

`claim_next` prevents two workers from claiming the same queued row simultaneously. Stale-job recovery uses the configured timeout without a heartbeat; a job that runs longer than `job_stale_minutes` can be requeued while still active if another worker is running. `close_llm_providers()` clears the provider factory caches, but `get_course_processor()` has a separate LRU cache; an in-process worker restart can therefore retain a processor that references a closed provider.

## Entry Points and What to Read First

### Entry points

- [`app`](../backend/app/main.py) - FastAPI application and API lifespan.
- [`admin.create_course`](../backend/app/api/v1/admin.py) - create the course record used by upload.
- [`admin.upload_document`](../backend/app/api/v1/admin.py) - document ingestion and job enqueue.
- [`admin.reprocess`](../backend/app/api/v1/admin.py) - enqueue processing for an existing course.
- [`admin.course_status`](../backend/app/api/v1/admin.py) - read course status and latest job status.
- [`worker.main`](../backend/app/worker.py) - background polling and job execution.

### Important functions

1. [`JobsRepo.claim_next`](../backend/app/repositories/jobs_repo.py) and [`JobsRepo.fail`](../backend/app/repositories/jobs_repo.py) - job claim/retry state.
2. [`IngestionPipeline.ingest_file_async`](../backend/app/ai/rag/ingestion/pipeline.py) and [`ingest_file`](../backend/app/ai/rag/ingestion/pipeline.py) - parse, chunk, embed, and store source documents.
3. [`CourseProcessor.process_course`](../backend/app/ai/content/processor.py) and [`CourseProcessor._run`](../backend/app/ai/content/processor.py) - course-level orchestration.
4. [`extract_concepts`](../backend/app/ai/content/concept_extractor.py) - concept extraction and parsing.
5. [`QuestionPipeline.generate_for_concept`](../backend/app/ai/content/question_pipeline.py) and [`QuestionPipeline._solve`](../backend/app/ai/content/question_pipeline.py) - question generation and solver verification.
6. [`evaluate_candidate`](../backend/app/ai/content/validators.py) - final acceptance gates.
7. [`build_llm`](../backend/app/ai/llm/factory.py), [`OllamaProvider.generate`](../backend/app/ai/llm/ollama_provider.py), and [`OllamaProvider._post_chat`](../backend/app/ai/llm/ollama_provider.py) - provider selection and Ollama requests.
