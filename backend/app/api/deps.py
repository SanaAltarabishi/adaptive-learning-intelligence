import asyncio
from functools import lru_cache

from app.ai.agent.stage_tutor import StageTutor
from app.ai.content.concept_generator import ConceptGenerator
from app.ai.content.processor import CourseProcessor
from app.ai.content.question_pipeline import QuestionPipeline
from app.ai.llm.base import LLMProvider
from app.ai.llm.factory import build_llm
from app.ai.rag.chunking.router import ChunkRouter
from app.ai.rag.embeddings.st_embedder import SentenceTransformerEmbedder
from app.ai.rag.ingestion.pipeline import IngestionPipeline
from app.ai.rag.parsing.registry import ParserRegistry
from app.ai.rag.retrieval.reranker import CrossEncoderReranker, NoopReranker
from app.ai.rag.retrieval.retriever import HybridRetriever
from app.ai.rag.retrieval.store import ChunkStore
from app.ai.rag.tutor import RAGTutor
from app.core.access import Access
from app.core.config import get_settings
from app.core.events import ChangeBus
from app.core.security import warm_auth
from app.db.pool import get_pool
from app.learning.lesson_service import LessonService
from app.learning.placement_service import PlacementService
from app.learning.service import LearningService
from app.learning.study_plan import StudyPlanGenerator
from app.repositories.content_repo import ContentRepo
from app.repositories.jobs_repo import JobsRepo
from app.repositories.learning_plan_repo import LearningPlanRepo
from app.repositories.learning_repo import LearningRepo
from app.repositories.placement_repo import PlacementRepo
from app.repositories.quiz_repo import QuizRepo


@lru_cache
def get_llm() -> LLMProvider:
    return build_llm(get_settings())


@lru_cache
def get_generation_llm() -> LLMProvider:
    return build_llm(get_settings(), for_generation=True)


async def close_llm_providers() -> None:
    providers: dict[int, LLMProvider] = {}
    try:
        for getter in (get_llm, get_generation_llm):
            if getter.cache_info().currsize:
                provider = getter()
                providers[id(provider)] = provider
        await asyncio.gather(*(provider.aclose() for provider in providers.values()))
    finally:
        get_llm.cache_clear()
        get_generation_llm.cache_clear()
        get_retriever.cache_clear()
        get_tutor.cache_clear()
        get_stage_tutor.cache_clear()
        get_course_processor.cache_clear()
        get_concept_generator.cache_clear()
        get_lesson_service.cache_clear()
        get_study_plan_generator.cache_clear()


@lru_cache
def get_embedder() -> SentenceTransformerEmbedder:
    s = get_settings()
    return SentenceTransformerEmbedder(s.embedding_model, s.embedding_dim,
                                       threads=s.embedding_threads)


@lru_cache
def get_store() -> ChunkStore:
    return ChunkStore(get_pool())


@lru_cache
def get_reranker():
    """The ONE reranker instance every request reuses (the model is loaded exactly once)."""
    s = get_settings()
    return CrossEncoderReranker(s.rerank_model) if s.rerank_enabled else NoopReranker()


@lru_cache
def get_retriever() -> HybridRetriever:
    s = get_settings()
    return HybridRetriever(get_store(), get_embedder(), get_reranker(), s.retrieval_candidates,
                           s.retrieval_top_k)


@lru_cache
def get_change_bus() -> ChangeBus:
    s = get_settings()
    return ChangeBus(s.database_listen_url or s.database_url)


def preload_models() -> None:
    """Build the exact objects requests will reuse, so the first chat does not pay for model
    loading. Blocking: run it in a worker thread. Also avoids two threads racing to build
    the same lru_cache entry on the first concurrent requests."""
    get_retriever()  # builds the shared store, embedder and (if enabled) the reranker
    get_embedder().embed_query("warm up")  # initialises the encoder once
    get_pipeline().warm_up()  # document-layout models, otherwise loaded during the first upload
    warm_auth()  # JWT signing keys, otherwise downloaded during the first request


@lru_cache
def get_tutor() -> RAGTutor:
    return RAGTutor(get_retriever(), get_llm(), get_settings().context_max_chars)


@lru_cache
def get_pipeline() -> IngestionPipeline:
    s = get_settings()
    quality_weights = {
        "size_compliance": s.chunk_quality_size_weight,
        "content_cohesion": s.chunk_quality_cohesion_weight,
        "block_integrity": s.chunk_quality_block_integrity_weight,
        "fragmentation": s.chunk_quality_fragmentation_weight,
    }
    return IngestionPipeline(ParserRegistry(), ChunkRouter(s.chunk_max_chars, s.chunk_overlap_chars,
                                                          quality_weights),
                             get_embedder(), get_store(),
                             debug_enabled=s.rag_ingestion_debug and s.app_env.lower() == "development")


@lru_cache
def get_repo() -> LearningRepo:
    return LearningRepo(get_pool())


@lru_cache
def get_content_repo() -> ContentRepo:
    return ContentRepo(get_pool())


@lru_cache
def get_quiz_repo() -> QuizRepo:
    return QuizRepo(get_pool())


@lru_cache
def get_jobs_repo() -> JobsRepo:
    return JobsRepo(get_pool())


@lru_cache
def get_access() -> Access:
    return Access(get_pool())


@lru_cache
def get_placement_repo() -> PlacementRepo:
    return PlacementRepo(get_pool())


@lru_cache
def get_learning_plan_repo() -> LearningPlanRepo:
    return LearningPlanRepo(get_pool())


@lru_cache
def get_placement() -> PlacementService:
    return PlacementService(get_placement_repo(), get_repo(), get_content_repo(),
                            get_jobs_repo(), get_settings())


@lru_cache
def get_learning() -> LearningService:
    return LearningService(get_repo(), get_quiz_repo(), get_settings())


@lru_cache
def get_lesson_service() -> LessonService:
    return LessonService(
        get_content_repo(),
        get_repo(),
        get_generation_llm(),
        get_settings().lesson_context_chars,
        jobs_repo=get_jobs_repo(),
    )


@lru_cache
def get_study_plan_generator() -> StudyPlanGenerator:
    return StudyPlanGenerator(get_generation_llm())


@lru_cache
def get_stage_tutor() -> StageTutor:
    s = get_settings()
    return StageTutor(
        get_retriever(),
        get_repo(),
        get_llm(),
        context_max_chars=s.context_max_chars,
        max_turns=s.agent_history_turns,
        p_threshold=s.mastery_threshold,
    )


@lru_cache
def get_course_processor() -> CourseProcessor:
    s = get_settings()
    llm = get_generation_llm()
    pipeline = QuestionPipeline(
        llm, get_embedder(), get_content_repo(), quote_min_chars=s.quote_min_chars,
        dup_similarity=s.question_dup_similarity, option_max_similarity=s.option_max_similarity)
    return CourseProcessor(
        llm, get_embedder(), get_content_repo(), pipeline, max_concepts=s.max_concepts_per_course,
        target_questions=s.target_questions_per_concept,
        max_attempts=s.max_generation_attempts_per_concept, link_min_similarity=s.link_min_similarity,
        model_name=s.generation_ollama_model or s.ollama_model, jobs_repo=get_jobs_repo())


@lru_cache
def get_concept_generator() -> ConceptGenerator:
    s = get_settings()
    pipeline = QuestionPipeline(
        get_generation_llm(), get_embedder(), get_content_repo(), quote_min_chars=s.quote_min_chars,
        dup_similarity=s.question_dup_similarity, option_max_similarity=s.option_max_similarity)
    return ConceptGenerator(
        pipeline, get_content_repo(), get_jobs_repo(), lesson_service=get_lesson_service()
    )

