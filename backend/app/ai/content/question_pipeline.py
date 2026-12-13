import asyncio
import json
import logging
import random
import re
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol, TypeVar

from pydantic import BaseModel, Field, ValidationError

from app.ai.content.processing_metrics import ProcessingMetrics
from app.ai.content.validators import (
    Verdict,
    check_shape,
    cosine,
    evaluate_candidate,
    is_duplicate,
    max_pairwise_similarity,
    normalize_for_match,
    quote_in_source,
)
from app.ai.llm.base import LLMProvider
from app.core.config import get_settings

log = logging.getLogger(__name__)
T = TypeVar("T")

GEN_SYSTEM = (
    "You write ONE multiple-choice question strictly from the provided source text. "
    "Write in the same language as the source. Return JSON: {\"stem\": str, "
    "\"options\": [exactly 4 distinct strings], \"correct_index\": 0-3, "
    "\"difficulty\": number 0-1, \"evidence_quote\": an exact sentence copied verbatim from the "
    "source that proves the correct option, \"explanation\": str}. "
    "Exactly one option is correct. No 'all of the above' or 'none of the above'."
)
SOLVER_SYSTEM = (
    "Answer the multiple-choice question using ONLY the source text. "
    "Return JSON: {\"answer_index\": 0-3}."
)
DIFFICULTIES = (0.3, 0.5, 0.7)
QUESTION_ANGLES = (
    "definition",
    "cause/effect",
    "comparison",
    "example/application",
    "which is NOT",
    "true/false-style statement choice",
    "sequence/ordering",
)


class Draft(BaseModel):
    stem: str = Field(min_length=5)
    options: list[str] = Field(min_length=4, max_length=4)
    correct_index: int = Field(ge=0, le=3)
    difficulty: float = Field(ge=0, le=1)
    evidence_quote: str = Field(min_length=5)
    explanation: str = ""


class QuestionSink(Protocol):
    def active_stems(self, concept_id: str) -> list[str]: ...
    def active_evidence(self, concept_id: str) -> list[str]: ...
    def count_active(self, concept_id: str) -> int: ...
    def save_question(self, concept_id: str, draft: dict, status: str, verification: dict,
                      chunk_ids: list[str]) -> str: ...


class EmbedderLike(Protocol):
    def embed_passages(self, texts: list[str]) -> list[list[float]]: ...


@dataclass
class ChunkText:
    id: str
    text: str


@dataclass(frozen=True)
class SourceFact:
    text: str
    chunk_id: str
    before: str | None = None
    after: str | None = None

    def source(self, max_chars: int = 1200) -> str:
        fact = self.text[:max_chars]
        parts: list[str] = []
        if self.before and len(self.before) + len(fact) + 4 <= max_chars:
            parts.append(self.before)
        parts.append(fact)
        if self.after and sum(map(len, parts)) + len(self.after) + 4 * len(parts) <= max_chars:
            parts.append(self.after)
        return "\n\n".join(parts)


def _sentence_units(text: str) -> list[tuple[str, str]]:
    units: list[tuple[str, str]] = []
    prose: list[str] = []

    def flush_prose() -> None:
        if prose:
            for sentence in re.split(r"(?<=[.!?؟。])\s+|\n+", "\n".join(prose)):
                sentence = sentence.strip()
                if sentence:
                    units.append((sentence, "sentence"))
            prose.clear()

    lines = text.splitlines()
    code_lines: list[str] = []
    in_code = False
    for line in lines:
        if line.strip().startswith("```"):
            flush_prose()
            code_lines.append(line)
            if in_code:
                block = "\n".join(code_lines).strip()
                if len(block) <= 1200:
                    units.append((block, "code"))
                code_lines.clear()
            in_code = not in_code
            continue
        if in_code:
            code_lines.append(line)
            continue
        if "|" in line or "\t" in line:
            flush_prose()
            row = line.strip()
            if row and not re.fullmatch(r"\|?[\s:|-]+\|?", row):
                units.append((row, "table"))
            continue
        prose.append(line)
    if code_lines:
        block = "\n".join(code_lines).strip()
        if len(block) <= 1200:
            units.append((block, "code"))
    flush_prose()
    return units


def split_facts(chunks: list[ChunkText], min_chars: int) -> list[SourceFact]:
    facts: list[SourceFact] = []
    for chunk in chunks:
        units = _sentence_units(chunk.text)
        for index, (text, kind) in enumerate(units):
            if len(text) < min_chars or (kind == "code" and len(text) > 1200):
                continue
            before = (
                units[index - 1][0]
                if index > 0 and units[index - 1][1] == "sentence"
                else None
            )
            after = (
                units[index + 1][0]
                if index + 1 < len(units) and units[index + 1][1] == "sentence"
                else None
            )
            facts.append(SourceFact(text, chunk.id, before, after))
    return facts


def is_fact_covered(fact: str, evidence_quotes: list[str]) -> bool:
    normalized_fact = normalize_for_match(fact)
    if not normalized_fact:
        return False
    return any(
        normalized_quote
        and (normalized_fact in normalized_quote or normalized_quote in normalized_fact)
        for normalized_quote in map(normalize_for_match, evidence_quotes)
    )


@dataclass
class PipelineReport:
    active: int = 0
    rejected: int = 0
    reasons: Counter = field(default_factory=Counter)
    attempts: int = 0
    target_met: bool = False
    stop_reason: str | None = None
    exhaustion_streak: int = 0
    exhaustion_reason: str | None = None
    db_duration_ms: float = 0.0


def shuffle_options(options: list[str], correct_index: int, rng: random.Random) -> tuple[list[str], int]:
    """LLMs favour certain answer positions; shuffle and track the correct index."""
    idx = list(range(len(options)))
    rng.shuffle(idx)
    return [options[i] for i in idx], idx.index(correct_index)


def build_source(
    chunks: list[ChunkText],
    start: int,
    max_chars: int = 2500,
    used_chunk_ids: set[str] | None = None,
) -> tuple[str, list[str]]:
    parts: list[str] = []
    ids: list[str] = []
    used = 0
    ordered = [chunks[(start + k) % len(chunks)] for k in range(len(chunks))]
    if used_chunk_ids:
        ordered = [c for c in ordered if c.id not in used_chunk_ids] + [
            c for c in ordered if c.id in used_chunk_ids
        ]
    for c in ordered:
        if parts and used + len(c.text) > max_chars:
            break
        parts.append(c.text)
        ids.append(c.id)
        used += len(c.text)
        if len(parts) >= 2:
            break
    return "\n\n".join(parts), ids


class QuestionPipeline:
    def __init__(self, llm: LLMProvider, embedder: EmbedderLike, sink: QuestionSink, *,
                 quote_min_chars: int, dup_similarity: float, option_max_similarity: float,
                 seed: int = 7, consecutive_failure_cap: int | None = None) -> None:
        self._llm, self._emb, self._sink = llm, embedder, sink
        self._quote_min, self._dup, self._opt = quote_min_chars, dup_similarity, option_max_similarity
        self._rng = random.Random(seed)
        settings = get_settings()
        configured_cap = (
            settings.consecutive_failure_cap
            if consecutive_failure_cap is None
            else consecutive_failure_cap
        )
        self._consecutive_failure_cap = max(1, configured_cap)
        self._exhaustion_streak = max(1, settings.exhaustion_streak)
        self._max_questions_per_fact = max(1, settings.max_questions_per_fact)

    async def _sink_call(
        self,
        report: PipelineReport,
        metrics: ProcessingMetrics | None,
        operation: Callable[..., T],
        *args: object,
    ) -> T:
        started = time.perf_counter()
        try:
            return await asyncio.to_thread(operation, *args)
        finally:
            duration_ms = (time.perf_counter() - started) * 1000
            report.db_duration_ms += duration_ms
            if metrics:
                metrics.db_duration_ms += duration_ms

    async def _solve(
        self,
        source: str,
        d: Draft,
        metrics: ProcessingMetrics | None = None,
        attempt: int = 0,
    ) -> int | None:
        opts = "\n".join(f"{i}. {o}" for i, o in enumerate(d.options))
        request = lambda: self._llm.generate(
            SOLVER_SYSTEM,
            f"Source:\n{source}\n\nQuestion: {d.stem}\nOptions:\n{opts}",
            json_mode=True,
        )
        raw = (
            await metrics.call_llm(
                "solver",
                attempt,
                request,
                lambda: getattr(self._llm, "last_stats", None),
            )
            if metrics
            else await request()
        )
        try:
            val = json.loads(raw).get("answer_index")
            return val if type(val) is int and 0 <= val < len(d.options) else None
        except (json.JSONDecodeError, AttributeError, ValueError):
            return None

    async def generate_for_concept(
        self,
        concept_id: str,
        concept_name: str,
        description: str,
        chunks: list[ChunkText],
        target: int,
        max_attempts: int,
        metrics: ProcessingMetrics | None = None,
        on_progress: Callable[[], Awaitable[bool | None]] | None = None,
    ) -> PipelineReport:
        if metrics:
            metrics.concept_started(concept_id, len(chunks))
        try:
            return await self._generate_for_concept(
                concept_id,
                concept_name,
                description,
                chunks,
                target,
                max_attempts,
                metrics,
                on_progress,
            )
        finally:
            if metrics:
                metrics.concept_finished()

    async def _generate_for_concept(
        self, concept_id: str, concept_name: str, description: str,
        chunks: list[ChunkText], target: int, max_attempts: int,
        metrics: ProcessingMetrics | None = None,
        on_progress: Callable[[], Awaitable[bool | None]] | None = None,
    ) -> PipelineReport:
        report = PipelineReport()
        facts = split_facts(chunks, self._quote_min)
        if not facts:
            report.stop_reason = "concept_exhausted"
            report.exhaustion_reason = "no_uncovered_facts"
            return report
        active_evidence = getattr(self._sink, "active_evidence", None)
        if active_evidence is None:
            log.warning("Question sink does not expose active evidence for coverage")
            evidence_quotes: list[str] = []
        else:
            evidence_quotes = list(
                await self._sink_call(report, metrics, active_evidence, concept_id)
            )
        covered_facts = {
            normalize_for_match(fact.text)
            for fact in facts
            if is_fact_covered(fact.text, evidence_quotes)
        }
        uncovered = lambda fact: normalize_for_match(fact.text) not in covered_facts
        if not any(uncovered(fact) for fact in facts):
            report.stop_reason = "concept_exhausted"
            report.exhaustion_reason = "no_uncovered_facts"
            return report
        target = min(target, len(facts) * self._max_questions_per_fact)
        active = await self._sink_call(
            report, metrics, self._sink.count_active, concept_id
        )
        if active >= target:
            report.target_met = True
            return report
        stems = await self._sink_call(
            report, metrics, self._sink.active_stems, concept_id
        )
        stems = list(stems)
        if metrics and stems:
            existing_vecs = await metrics.embed(self._emb, stems, "existing_stems")
        else:
            existing_vecs = await asyncio.to_thread(self._emb.embed_passages, stems) if stems else []
        avoid_stems = list(dict.fromkeys(stems))[-8:]

        consecutive_failures = 0
        duplicate_streak = 0
        same_reason_count = 0
        last_reason: str | None = None
        difficulty_offset = 0
        for attempt in range(max_attempts):
            if active >= target:
                break
            fact = next((candidate for candidate in facts if uncovered(candidate)), None)
            if fact is None:
                report.stop_reason = "concept_exhausted"
                report.exhaustion_reason = "no_uncovered_facts"
                break
            report.attempts += 1
            should_stop = False
            duplicate_rejections_before = report.reasons["not_duplicate"]
            try:
                active, accepted, top_reason, evidence_quote = await self._run_attempt(
                    concept_id,
                    concept_name,
                    description,
                    fact,
                    attempt,
                    active,
                    report,
                    existing_vecs,
                    metrics,
                    avoid_stems,
                    difficulty_offset,
                )
            finally:
                if on_progress is not None:
                    should_stop = bool(await on_progress())
            if accepted:
                consecutive_failures = 0
                duplicate_streak = 0
                same_reason_count = 0
                last_reason = None
                if evidence_quote:
                    evidence_quotes.append(evidence_quote)
                    covered_facts.update(
                        normalize_for_match(candidate.text)
                        for candidate in facts
                        if is_fact_covered(candidate.text, [evidence_quote])
                    )
            else:
                consecutive_failures += 1
                if report.reasons["not_duplicate"] > duplicate_rejections_before:
                    duplicate_streak += 1
                    covered_facts.add(normalize_for_match(fact.text))
                else:
                    duplicate_streak = 0
                if top_reason == last_reason:
                    same_reason_count += 1
                else:
                    same_reason_count = 1
                    last_reason = top_reason
                if same_reason_count >= self._consecutive_failure_cap:
                    difficulty_offset += 1
                    same_reason_count = 0
                    last_reason = None
            if not any(uncovered(candidate) for candidate in facts):
                report.stop_reason = "concept_exhausted"
                report.exhaustion_reason = "no_uncovered_facts"
                break
            if duplicate_streak >= self._exhaustion_streak:
                report.stop_reason = "concept_exhausted"
                report.exhaustion_streak = duplicate_streak
                report.exhaustion_reason = "not_duplicate_streak"
                break
            if should_stop:
                report.stop_reason = "budget_exhausted"
                break
            if consecutive_failures >= 2 * self._consecutive_failure_cap:
                report.stop_reason = "consecutive_failure_cap"
                break
        if report.stop_reason is None and not any(uncovered(candidate) for candidate in facts):
            report.stop_reason = "concept_exhausted"
            report.exhaustion_reason = "no_uncovered_facts"
        report.target_met = active >= target
        return report

    async def _run_attempt(
        self,
        concept_id: str,
        concept_name: str,
        description: str,
        fact: SourceFact,
        attempt: int,
        active: int,
        report: PipelineReport,
        existing_vecs: list[list[float]],
        metrics: ProcessingMetrics | None,
        existing_stems: list[str],
        difficulty_offset: int,
    ) -> tuple[int, bool, str | None, str | None]:
        attempt_number = attempt + 1
        source = fact.source()
        chunk_ids = [fact.chunk_id]
        difficulty = DIFFICULTIES[
            (attempt + difficulty_offset) % len(DIFFICULTIES)
        ]
        angle = QUESTION_ANGLES[attempt % len(QUESTION_ANGLES)]
        avoid_list = "\n".join(f"- {stem[:200]}" for stem in existing_stems[:8])
        avoid_prompt = (
            "Do not repeat or rephrase these questions:\n"
            f"{avoid_list}\n"
            "Do not ask about the same fact, even rephrased.\n\n"
            if avoid_list
            else ""
        )
        user = (
            f"{avoid_prompt}Concept: {concept_name}\n{description}\n"
            f"Target difficulty: {difficulty}\n"
            f"Question angle: {angle}\n"
            f"Write one question whose answer is stated in this sentence: "
            f"{fact.text[:1200]}\n\n"
            f"Source text:\n{source}"
        )
        try:
            request = lambda: self._llm.generate(GEN_SYSTEM, user, json_mode=True)
            raw = (
                await metrics.call_llm(
                    "generation",
                    attempt_number,
                    request,
                    lambda: getattr(self._llm, "last_stats", None),
                )
                if metrics
                else await request()
            )
            d = Draft.model_validate(json.loads(raw))
        except (json.JSONDecodeError, ValidationError):
            report.reasons["unparseable"] += 1
            if metrics:
                metrics.record_candidate(False, ["unparseable"], attempt_number)
            else:
                log.info("Draft rejected (unparseable)")
            return active, False, "unparseable", None

        options, correct = shuffle_options(d.options, d.correct_index, self._rng)
        d = d.model_copy(update={"options": options, "correct_index": correct})
        shape = check_shape(d.stem, d.options, d.correct_index)
        grounded = quote_in_source(d.evidence_quote, source, self._quote_min)
        if shape or not grounded:
            reasons = list(shape)
            if not grounded:
                reasons.append("grounded")
            verdict = Verdict(
                False,
                reasons,
                {"shape": not shape, "grounded": grounded},
            )
        else:
            if metrics:
                vecs = await metrics.embed(
                    self._emb, [d.stem] + d.options, "candidate_vectors", attempt_number
                )
            else:
                vecs = await asyncio.to_thread(
                    self._emb.embed_passages, [d.stem] + d.options
                )
            stem_vec, option_vecs = vecs[0], vecs[1:]
            max_duplicate_similarity = max(
                (cosine(stem_vec, existing_vec) for existing_vec in existing_vecs),
                default=0.0,
            )
            max_option_similarity = max(
                (
                    cosine(option_vecs[i], option_vecs[j])
                    for i in range(len(option_vecs))
                    for j in range(i + 1, len(option_vecs))
                ),
                default=0.0,
            )
            embedding_checks = {
                "options_distinct": max_pairwise_similarity(option_vecs) < self._opt,
                "not_duplicate": not is_duplicate(stem_vec, existing_vecs, self._dup),
            }
            if not all(embedding_checks.values()):
                reasons = [name for name, passed in embedding_checks.items() if not passed]
                verdict = Verdict(
                    False,
                    reasons,
                    {"shape": True, "grounded": True, **embedding_checks},
                    {
                        "max_duplicate_similarity": max_duplicate_similarity,
                        "max_option_similarity": max_option_similarity,
                    },
                )
            else:
                solver = await self._solve(source, d, metrics, attempt_number)
                verdict = evaluate_candidate(
                    stem=d.stem,
                    options=d.options,
                    correct_index=d.correct_index,
                    evidence_quote=d.evidence_quote,
                    source_text=source,
                    solver_index=solver,
                    stem_vec=stem_vec,
                    option_vecs=option_vecs,
                    existing_stem_vecs=existing_vecs,
                    quote_min_chars=self._quote_min,
                    dup_similarity=self._dup,
                    option_max_similarity=self._opt,
                )
        status = "active" if verdict.ok else "rejected"
        await self._sink_call(
            report,
            metrics,
            self._sink.save_question,
            concept_id,
            d.model_dump(),
            status,
            {
                "checks": verdict.checks,
                "reasons": verdict.reasons,
                "scores": verdict.scores,
            },
            chunk_ids,
        )
        if metrics:
            metrics.record_candidate(
                verdict.ok, verdict.reasons, attempt_number, verdict.scores
            )
        if verdict.ok:
            active += 1
            report.active += 1
            existing_vecs.append(vecs[0])
            existing_stems.append(d.stem)
            del existing_stems[:-8]
            return active, True, None, d.evidence_quote
        else:
            report.rejected += 1
            report.reasons.update(verdict.reasons)
            if "not_duplicate" in verdict.reasons and d.stem not in existing_stems:
                existing_stems.append(d.stem)
                del existing_stems[:-8]
            return (
                active,
                False,
                verdict.reasons[0] if verdict.reasons else "rejected",
                d.evidence_quote if "not_duplicate" in verdict.reasons else None,
            )
