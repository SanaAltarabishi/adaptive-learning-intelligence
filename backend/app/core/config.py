from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    max_upload_mb: int = 25
    max_courses_per_user: int = 10
    max_documents_per_course: int = 30
    max_processing_courses_per_user: int = 2

    database_url: str = ""
    supabase_url: str = ""
    supabase_jwt_secret: str = ""
    # LISTEN/NOTIFY needs a session-mode or direct connection (not the transaction pooler).
    # Empty = reuse DATABASE_URL.
    database_listen_url: str = ""
    preload_models: bool = True
    stage_events_max_seconds: int = 600
    stage_events_keepalive_seconds: int = 20

    llm_provider: str = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    llm_timeout_seconds: float = 180.0
    llm_temperature: float = 0.3
    llm_num_ctx: int = 6144
    llm_keep_alive: str = "30m"
    generation_ollama_model: str = ""
    generation_ollama_base_url: str = ""

    embedding_model: str = "intfloat/multilingual-e5-small"
    embedding_dim: int = 384
    embedding_threads: int = 0  # 0 = half of the CPU cores
    rerank_enabled: bool = False
    rerank_model: str = "BAAI/bge-reranker-v2-m3"

    chunk_max_chars: int = 1200
    chunk_overlap_chars: int = 150
    chunk_quality_size_weight: float = 0.25
    chunk_quality_cohesion_weight: float = 0.25
    chunk_quality_block_integrity_weight: float = 0.30
    chunk_quality_fragmentation_weight: float = 0.20
    retrieval_candidates: int = 30
    retrieval_top_k: int = 6
    context_max_chars: int = 6000
    # Passages given to the lesson writer: same material the quiz is generated from.
    lesson_context_chars: int = 7000
    lesson_min_grounding: float = (
        0.35  # share of lesson words that must appear in the passages
    )
    rag_ingestion_debug: bool = False

    rag_min_term_coverage: float = 0.35
    rag_min_rerank_score: float = -2.0
    rag_min_answer_overlap: int = 2

    mastery_threshold: float = 0.95
    repeat_question_weight: float = 0.5
    bkt_p_init: float = 0.2
    bkt_p_learn: float = 0.10
    bkt_p_slip: float = 0.1
    bkt_p_guess: float = 0.25
    quiz_min_attempts: int = 5
    quiz_max_attempts: int = 10
    min_questions_per_stage: int = 5
    study_plan_max_revisions_per_day: int = 12

    placement_probe_target: int = 2
    placement_probe_max_attempts: int = 4
    question_batch_size: int = (
        4  # 8 questions = 2 model calls (+2 checks) instead of 3+3
    )

    max_concepts_per_course: int = 20  # fewer stages = shorter wait, clearer path
    target_questions_per_concept: int = 8
    max_questions_per_fact: int = 1
    max_generation_attempts_per_concept: int = 24
    round_attempts: int = 6
    consecutive_failure_cap: int = 4
    exhaustion_streak: int = 4
    concept_time_budget_seconds: int = 600
    course_time_budget_seconds: int = 0
    question_dup_similarity: float = 0.92
    option_max_similarity: float = 0.97
    quote_min_chars: int = 20
    link_min_similarity: float = 0.0
    concept_min_chunks: int = 2  # every stage gets at least this many source chunks
    report_quarantine_threshold: int = 1

    lazy_generation: bool = True
    stage_target_questions: int = 8
    stage_max_attempts: int = 16
    stage_time_budget_seconds: int = 240
    stage_prefetch: bool = True
    worker_concurrency: int = 1
    stage_prefetch_limit: int = 1

    agent_max_steps: int = 4
    agent_tool_max_chars: int = 3000
    agent_history_turns: int = 6

    worker_poll_seconds: float = 3.0
    job_max_attempts: int = 3
    job_stale_minutes: int = 30

    cloud_base_url: str = ""
    cloud_api_key: str = ""
    cloud_model: str = ""
    cloud2_base_url: str = ""
    cloud2_api_key: str = ""
    cloud2_model: str = ""
    cloud_timeout_seconds: float = 45
    cloud_max_concurrency: int = 2
    dup_hi: float = 0.95
    dup_lo: float = 0.90
    option_hi: float = 0.95


@lru_cache
def get_settings() -> Settings:
    return Settings()
