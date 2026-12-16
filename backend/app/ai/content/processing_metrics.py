import asyncio
import json
import logging
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field

log = logging.getLogger("processing")


@dataclass
class ProcessingMetrics:
    job_id: str
    course_id: str
    model: str
    started_at: float = field(default_factory=time.perf_counter)
    concept_id: str | None = None
    concept_extraction_duration_ms: float = 0.0
    question_pipeline_wall_duration_ms: float = 0.0
    db_duration_ms: float = 0.0
    llm_generation_call_duration_ms: float = 0.0
    solver_duration_ms: float = 0.0
    embedding_duration_ms: float = 0.0
    llm_call_count: int = 0
    successful_llm_calls: int = 0
    llm_response_duration_ms: float = 0.0
    llm_total_duration_ns: int = 0
    llm_load_duration_ns: int = 0
    llm_prompt_eval_count: int = 0
    llm_eval_count: int = 0
    llm_eval_duration_ns: int = 0
    accepted_count: int = 0
    rejected_count: int = 0
    rejection_reasons: Counter = field(default_factory=Counter)
    _concept_started_at: float | None = field(default=None, repr=False)
    _concept_llm_calls: int = field(default=0, repr=False)
    _concept_accepted: int = field(default=0, repr=False)
    _concept_rejected: int = field(default=0, repr=False)

    def emit(self, category: str, event: str, **fields) -> None:
        try:
            record = {
                "event": event,
                "job_id": self.job_id,
                "course_id": self.course_id,
                "model": self.model,
            }
            if self.concept_id is not None:
                record["concept_id"] = self.concept_id
            record.update(fields)
            message = json.dumps(record, ensure_ascii=False)
            log.info("[%s] %s", category, message)
        except Exception:  # noqa: BLE001 - metrics emission must not interrupt processing
            return

    async def call_llm(
        self,
        operation: str,
        attempt: int,
        request: Callable[[], Awaitable[str]],
        provider_stats: Callable[[], Mapping[str, int | float] | None] | None = None,
    ) -> str:
        self.llm_call_count += 1
        self.emit("LLM", "call_started", operation=operation, attempt=attempt)
        started = time.perf_counter()
        try:
            response = await request()
        except Exception as exc:
            duration_ms = (time.perf_counter() - started) * 1000
            if operation == "generation":
                self.llm_generation_call_duration_ms += duration_ms
            if operation == "solver":
                self.solver_duration_ms += duration_ms
            self.emit(
                "LLM",
                "call_failed",
                operation=operation,
                attempt=attempt,
                duration_ms=round(duration_ms, 1),
                error_type=type(exc).__name__,
            )
            raise

        duration_ms = (time.perf_counter() - started) * 1000
        self.successful_llm_calls += 1
        self.llm_response_duration_ms += duration_ms
        if operation == "generation":
            self.llm_generation_call_duration_ms += duration_ms
        if operation == "solver":
            self.solver_duration_ms += duration_ms
        stats = None
        stats_error_type = None
        if provider_stats is not None:
            try:
                stats = provider_stats()
                if not isinstance(stats, Mapping):
                    stats = None
            except Exception as exc:  # noqa: BLE001 - optional telemetry must not affect calls
                stats_error_type = type(exc).__name__
        eval_count = self._numeric_stat(stats, "eval_count")
        eval_duration_ns = self._numeric_stat(stats, "eval_duration")
        tokens_per_second = (
            eval_count * 1_000_000_000 / eval_duration_ns
            if eval_count is not None and eval_duration_ns is not None and eval_duration_ns > 0
            else None
        )
        if stats is not None:
            self.llm_total_duration_ns += self._numeric_stat(stats, "total_duration") or 0
            self.llm_load_duration_ns += self._numeric_stat(stats, "load_duration") or 0
            self.llm_prompt_eval_count += self._numeric_stat(stats, "prompt_eval_count") or 0
            self.llm_eval_count += eval_count or 0
            self.llm_eval_duration_ns += eval_duration_ns or 0
        completed_fields = {
            "operation": operation,
            "attempt": attempt,
            "duration_ms": round(duration_ms, 1),
            "model_status": "response_received",
        }
        if stats is not None:
            completed_fields.update(
                eval_count=eval_count,
                tokens_per_second=(
                    round(tokens_per_second, 2) if tokens_per_second is not None else None
                ),
            )
        if stats_error_type is not None:
            completed_fields["provider_stats_error_type"] = stats_error_type
        self.emit(
            "LLM",
            "call_completed",
            **completed_fields,
        )
        return response

    @staticmethod
    def _numeric_stat(stats: Mapping[str, int | float] | None, key: str) -> int | None:
        if stats is None:
            return None
        value = stats.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return int(value)
        return None

    def concept_started(self, concept_id: str, chunk_count: int) -> None:
        self.concept_id = concept_id
        self._concept_started_at = time.perf_counter()
        self._concept_llm_calls = self.llm_call_count
        self._concept_accepted = self.accepted_count
        self._concept_rejected = self.rejected_count
        self.emit("CONCEPT", "concept_started", chunk_count=chunk_count)

    def concept_finished(self) -> None:
        if self._concept_started_at is None:
            return
        seconds = time.perf_counter() - self._concept_started_at
        llm_calls = self.llm_call_count - self._concept_llm_calls
        accepted = self.accepted_count - self._concept_accepted
        rejected = self.rejected_count - self._concept_rejected
        self.emit(
            "CONCEPT",
            "concept_finished",
            llm_calls=llm_calls,
            seconds=round(seconds, 3),
            accepted=accepted,
            rejected=rejected,
            seconds_per_accepted=round(seconds / accepted, 3) if accepted else None,
            llm_calls_per_accepted=round(llm_calls / accepted, 3) if accepted else None,
        )
        self._concept_started_at = None
        self.concept_id = None

    async def embed(
        self,
        embedder,
        texts: list[str],
        operation: str,
        attempt: int | None = None,
    ) -> list[list[float]]:
        fields = {"operation": operation, "item_count": len(texts)}
        if attempt is not None:
            fields["attempt"] = attempt
        self.emit("EMBEDDING", "started", **fields)
        started = time.perf_counter()
        try:
            vectors = await asyncio.to_thread(embedder.embed_passages, texts)
        except Exception as exc:
            duration_ms = (time.perf_counter() - started) * 1000
            self.embedding_duration_ms += duration_ms
            self.emit(
                "EMBEDDING",
                "failed",
                **fields,
                duration_ms=round(duration_ms, 1),
                error_type=type(exc).__name__,
            )
            raise
        duration_ms = (time.perf_counter() - started) * 1000
        self.embedding_duration_ms += duration_ms
        self.emit("EMBEDDING", "completed", **fields, duration_ms=round(duration_ms, 1))
        return vectors

    def add_stage_duration(self, stage: str, duration_ms: float) -> None:
        if stage == "concept_extraction":
            self.concept_extraction_duration_ms += duration_ms
        elif stage == "question_pipeline":
            self.question_pipeline_wall_duration_ms += duration_ms

    def record_candidate(
        self,
        accepted: bool,
        reasons: list[str],
        attempt: int,
        scores: dict[str, float] | None = None,
    ) -> None:
        if accepted:
            self.accepted_count += 1
            category, event = "QUESTION", "candidate_accepted"
        else:
            self.rejected_count += 1
            self.rejection_reasons.update(reasons or ["rejected"])
            category, event = "VALIDATION", "candidate_rejected"
        self.emit(
            category,
            event,
            attempt=attempt,
            accepted_count=self.accepted_count,
            rejected_count=self.rejected_count,
            reasons=reasons,
            scores=scores or {},
        )

    def finish(self, status: str) -> None:
        average_ms = (
            self.llm_response_duration_ms / self.successful_llm_calls
            if self.successful_llm_calls
            else 0.0
        )
        tokens_per_second = (
            self.llm_eval_count * 1_000_000_000 / self.llm_eval_duration_ns
            if self.llm_eval_duration_ns > 0
            else None
        )
        self.emit(
            "COURSE",
            "processing_finished",
            status=status,
            total_duration_ms=round((time.perf_counter() - self.started_at) * 1000, 1),
            concept_extraction_duration_ms=round(self.concept_extraction_duration_ms, 1),
            question_pipeline_wall_duration_ms=round(self.question_pipeline_wall_duration_ms, 1),
            llm_generation_call_duration_ms=round(self.llm_generation_call_duration_ms, 1),
            solver_duration_ms=round(self.solver_duration_ms, 1),
            embedding_duration_ms=round(self.embedding_duration_ms, 1),
            llm_call_count=self.llm_call_count,
            llm_average_response_duration_ms=round(average_ms, 1),
            llm_total_duration_ns=self.llm_total_duration_ns,
            llm_load_duration_ns=self.llm_load_duration_ns,
            llm_prompt_eval_count=self.llm_prompt_eval_count,
            llm_eval_count=self.llm_eval_count,
            llm_eval_duration_ns=self.llm_eval_duration_ns,
            llm_tokens_per_second=(
                round(tokens_per_second, 2) if tokens_per_second is not None else None
            ),
            accepted_count=self.accepted_count,
            rejected_count=self.rejected_count,
            rejection_reasons=dict(self.rejection_reasons),
        )


