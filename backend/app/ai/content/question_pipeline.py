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

from app.ai.content.code_verifier import check_pedagogical_fit, verify_code_answer
from app.ai.content.processing_metrics import ProcessingMetrics
from app.ai.content.validators import (
    Verdict,
    check_shape,
    cosine,
    evaluate_candidate,
    is_duplicate,
    max_pairwise_similarity,
    normalize_for_match,
    remap_letters,
    validate_explanation,
)
from app.ai.llm.base import LLMProvider
from app.core.config import get_settings

log = logging.getLogger(__name__)
T = TypeVar("T")

GEN_MAX_TOKENS = 900
GEN_BATCH_MAX_TOKENS = 3000
SOLVER_MAX_TOKENS = 20
SOLVER_BATCH_MAX_TOKENS = 60
_LETTERS = ("A", "B", "C", "D")

GEN_SYSTEM = (
    "You write ONE multiple-choice question strictly from the provided source text. "
    'Write in the same language as the source. Return JSON: {"stem": str, '
    '"options": [exactly 4 distinct strings], "correct_index": 0-3, '
    '"difficulty": number 0-1, "evidence_quote": an exact sentence copied verbatim from the '
    'source that proves the correct option, "explanation": str}. '
    "Do not refer to option letters (A/B/C/D) inside the explanation. "
    "Exactly one option is correct. No 'all of the above' or 'none of the above'."
)
GEN_BATCH_SYSTEM = (
    "You write multiple-choice questions strictly from the provided numbered facts. "
    "Write in the same language as the source. Return JSON: "
    '{"questions": [{"stem": str, "options": [exactly 4 distinct strings], '
    '"correct_index": 0-3, "difficulty": number 0-1, '
    '"evidence_quote": an exact sentence copied verbatim from the source that proves the correct option, '
    '"explanation": str}]}. '
    "Write ONE distinct question per numbered fact. Do not refer to option letters (A/B/C/D) "
    "inside the explanation. No 'all of the above' or 'none of the above'."
)
SOLVER_SYSTEM = (
    "Answer the multiple-choice question using ONLY the source text. "
    'Return JSON: {"answer_index": 0-3}.'
)
SOLVER_BATCH_SYSTEM = (
    "Answer each multiple-choice question using ONLY the source text. "
    'Return JSON: {"answers": [0-3 for each question in exact order]}.'
)
_QUESTION_PROPS = {
    "stem": {"type": "string"},
    "options": {
        "type": "array",
        "items": {"type": "string"},
        "minItems": 4,
        "maxItems": 4,
    },
    "correct_index": {"type": "integer", "minimum": 0, "maximum": 3},
    "difficulty": {"type": "number"},
    "evidence_quote": {"type": "string"},
    "explanation": {"type": "string"},
}
_QUESTION_REQUIRED = ["stem", "options", "correct_index", "evidence_quote"]
# JSON schemas for the model's structured output (Ollama `format`): the reply cannot be malformed
GEN_SCHEMA = {
    "type": "object",
    "properties": _QUESTION_PROPS,
    "required": _QUESTION_REQUIRED,
}
GEN_BATCH_SCHEMA = {
    "type": "object",
    "properties": {"questions": {"type": "array", "items": GEN_SCHEMA}},
    "required": ["questions"],
}
SOLVER_SCHEMA = {
    "type": "object",
    "properties": {"answer_index": {"type": "integer", "minimum": 0, "maximum": 3}},
    "required": ["answer_index"],
}
SOLVER_BATCH_SCHEMA = {
    "type": "object",
    "properties": {
        "answers": {
            "type": "array",
            "items": {"type": "integer", "minimum": 0, "maximum": 3},
        }
    },
    "required": ["answers"],
}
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


def extract_json(text: str) -> dict | None:
    if not isinstance(text, str):
        return None
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except ValueError:
        pass
    cleaned = re.sub(r"```(?:json)?", "", text)
    dec = json.JSONDecoder()
    for match in re.finditer(r"\{", cleaned):
        try:
            obj, _ = dec.raw_decode(cleaned[match.start() :])
            if isinstance(obj, dict):
                return obj
        except ValueError:
            continue
    return None


class Draft(BaseModel):
    stem: str = Field(min_length=5)
    options: list[str] = Field(min_length=4, max_length=4)
    correct_index: int = Field(ge=0, le=3)
    difficulty: float = 0.5  # Field(ge=0, le=1)
    evidence_quote: str = Field(min_length=5)
    explanation: str = ""


class QuestionSink(Protocol):
    def active_stems(self, concept_id: str) -> list[str]: ...
    def active_evidence(self, concept_id: str) -> list[str]: ...
    def count_active(self, concept_id: str) -> int: ...
    def save_question(
        self,
        concept_id: str,
        draft: dict,
        status: str,
        verification: dict,
        chunk_ids: list[str],
    ) -> str: ...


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
        if (
            self.after
            and sum(map(len, parts)) + len(self.after) + 4 * len(parts) <= max_chars
        ):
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

    code_lines: list[str] = []
    in_code = False
    for line in text.splitlines():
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


def shuffle_options(
    options: list[str],
    correct_index: int,
    rng: random.Random,
    explanation: str = "",
) -> tuple[list[str], int, str]:
    idx = list(range(len(options)))
    rng.shuffle(idx)
    new_opts = [options[i] for i in idx]
    new_correct = idx.index(correct_index)
    if explanation and len(options) == len(_LETTERS):
        mapping = {
            _LETTERS[old_pos]: _LETTERS[new_pos] for new_pos, old_pos in enumerate(idx)
        }
        explanation = remap_letters(explanation, mapping)
    return new_opts, new_correct, explanation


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
    SUPPORTS_BATCH = True

    def __init__(
        self,
        llm: LLMProvider,
        embedder: EmbedderLike,
        sink: QuestionSink,
        *,
        quote_min_chars: int,
        dup_similarity: float,
        option_max_similarity: float,
        seed: int = 7,
        consecutive_failure_cap: int | None = None,
    ) -> None:
        self._llm, self._emb, self._sink = llm, embedder, sink
        self._quote_min, self._dup, self._opt = (
            quote_min_chars,
            dup_similarity,
            option_max_similarity,
        )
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

    def _save_question_sync(
        self,
        concept_id: str,
        draft: dict,
        status: str,
        verification: dict,
        chunk_ids: list[str],
        stem_vec: list[float] | None = None,
    ) -> str:
        save_with_vec = getattr(self._sink, "save_question_with_embedding", None)
        if callable(save_with_vec):
            return save_with_vec(
                concept_id, draft, status, verification, chunk_ids, stem_vec
            )
        return self._sink.save_question(
            concept_id, draft, status, verification, chunk_ids
        )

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
            json_mode=SOLVER_SCHEMA,
            max_tokens=SOLVER_MAX_TOKENS,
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
            parsed = extract_json(raw) or {}
            val = parsed.get("answer_index")
            return val if type(val) is int and 0 <= val < len(d.options) else None
        except (AttributeError, ValueError):
            return None

    async def _solve_many(
        self,
        source: str,
        drafts: list[Draft],
        metrics: ProcessingMetrics | None = None,
        attempt: int = 0,
    ) -> list[int | None]:
        if len(drafts) == 1:
            return [await self._solve(source, drafts[0], metrics, attempt)]
        blocks = [
            f"Question {idx}: {d.stem}\nOptions:\n"
            + "\n".join(f"{i}. {o}" for i, o in enumerate(d.options))
            for idx, d in enumerate(drafts, 1)
        ]
        user = f"Source:\n{source}\n\n" + "\n\n".join(blocks)
        request = lambda: self._llm.generate(
            SOLVER_BATCH_SYSTEM,
            user,
            json_mode=SOLVER_BATCH_SCHEMA,
            max_tokens=SOLVER_BATCH_MAX_TOKENS,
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
        parsed = extract_json(raw) or {}
        answers = parsed.get("answers")
        if (
            isinstance(answers, list)
            and len(answers) == len(drafts)
            and all(type(v) is int and 0 <= v < 4 for v in answers)
        ):
            return list(answers)
        return [await self._solve(source, d, metrics, attempt) for d in drafts]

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
        preferred_difficulty: float | None = None,
        batch_size: int = 1,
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
                preferred_difficulty,
                batch_size,
            )
        finally:
            if metrics:
                metrics.concept_finished()

    async def _load_existing_stems_and_vecs(
        self, concept_id: str, report: PipelineReport, metrics: ProcessingMetrics | None
    ) -> tuple[list[str], list[list[float]]]:
        loader = getattr(self._sink, "active_stem_vectors", None)
        if callable(loader):
            pairs = list(await self._sink_call(report, metrics, loader, concept_id))
            stems = [s for s, _ in pairs]
            missing_idx = [i for i, (_, v) in enumerate(pairs) if v is None]
            vecs = [list(v) if v is not None else [] for _, v in pairs]
            if missing_idx:
                missing = [stems[i] for i in missing_idx]
                computed = (
                    await metrics.embed(self._emb, missing, "existing_stems")
                    if metrics
                    else await asyncio.to_thread(self._emb.embed_passages, missing)
                )
                for idx, vec in zip(missing_idx, computed):
                    vecs[idx] = vec
            return stems, [v for v in vecs if v]

        stems = list(
            await self._sink_call(report, metrics, self._sink.active_stems, concept_id)
        )
        if not stems:
            return [], []
        existing_vecs = (
            await metrics.embed(self._emb, stems, "existing_stems")
            if metrics
            else await asyncio.to_thread(self._emb.embed_passages, stems)
        )
        return stems, existing_vecs

    async def _generate_for_concept(
        self,
        concept_id: str,
        concept_name: str,
        description: str,
        chunks: list[ChunkText],
        target: int,
        max_attempts: int,
        metrics: ProcessingMetrics | None = None,
        on_progress: Callable[[], Awaitable[bool | None]] | None = None,
        preferred_difficulty: float | None = None,
        batch_size: int = 1,
    ) -> PipelineReport:
        report = PipelineReport()
        facts = split_facts(chunks, self._quote_min)
        if not facts:
            report.stop_reason = "concept_exhausted"
            report.exhaustion_reason = "no_uncovered_facts"
            return report
        active_evidence = getattr(self._sink, "active_evidence", None)
        evidence_quotes = (
            list(await self._sink_call(report, metrics, active_evidence, concept_id))
            if active_evidence is not None
            else []
        )
        covered_facts = {
            normalize_for_match(f.text)
            for f in facts
            if is_fact_covered(f.text, evidence_quotes)
        }
        uncovered = lambda f: normalize_for_match(f.text) not in covered_facts
        if not any(uncovered(f) for f in facts):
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

        stems, existing_vecs = await self._load_existing_stems_and_vecs(
            concept_id, report, metrics
        )
        avoid_stems = list(dict.fromkeys(stems))[-8:]

        consecutive_failures = 0
        duplicate_streak = 0
        same_reason_count = 0
        last_reason: str | None = None
        last_feedback = ""
        difficulty_offset = 0

        for attempt in range(max_attempts):
            if active >= target:
                break
            remaining = [f for f in facts if uncovered(f)]
            if not remaining:
                report.stop_reason = "concept_exhausted"
                report.exhaustion_reason = "no_uncovered_facts"
                break
            report.attempts += 1
            should_stop = False
            dup_before = report.reasons["not_duplicate"]
            batch_n = min(max(1, batch_size), target - active, len(remaining))
            try:
                active, accepted, top_reason, new_quotes = await self._run_step(
                    concept_id,
                    concept_name,
                    description,
                    remaining[:batch_n],
                    attempt,
                    active,
                    report,
                    existing_vecs,
                    metrics,
                    avoid_stems,
                    difficulty_offset,
                    preferred_difficulty,
                    last_feedback,
                )
            finally:
                if on_progress is not None:
                    should_stop = bool(await on_progress())

            for q_txt in new_quotes:
                evidence_quotes.append(q_txt)
                covered_facts.update(
                    normalize_for_match(c.text)
                    for c in facts
                    if is_fact_covered(c.text, [q_txt])
                )

            if accepted:
                consecutive_failures = 0
                duplicate_streak = 0
                same_reason_count = 0
                last_reason = None
                last_feedback = ""
                if batch_n == 1 and not new_quotes:
                    covered_facts.add(normalize_for_match(remaining[0].text))
            else:
                consecutive_failures += 1
                last_feedback = top_reason or "rejected"
                if report.reasons["not_duplicate"] > dup_before:
                    duplicate_streak += 1
                    for f in remaining[:batch_n]:
                        covered_facts.add(normalize_for_match(f.text))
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

            if not any(uncovered(c) for c in facts):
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

        if report.stop_reason is None and not any(uncovered(c) for c in facts):
            report.stop_reason = "concept_exhausted"
            report.exhaustion_reason = "no_uncovered_facts"
        report.target_met = active >= target
        return report

    async def _run_step(
        self,
        concept_id: str,
        concept_name: str,
        description: str,
        facts: list[SourceFact],
        attempt: int,
        active: int,
        report: PipelineReport,
        existing_vecs: list[list[float]],
        metrics: ProcessingMetrics | None,
        existing_stems: list[str],
        difficulty_offset: int,
        preferred_difficulty: float | None = None,
        feedback: str = "",
    ) -> tuple[int, bool, str | None, list[str]]:
        """Unified pipeline step for 1 or N facts (removes duplicated single/batch code)."""
        attempt_number = attempt + 1
        is_batch = len(facts) >= 2
        source = (
            "\n\n".join(dict.fromkeys(f.source(max_chars=900) for f in facts))[:2800]
            if is_batch
            else facts[0].source()
        )
        chunk_ids = list(dict.fromkeys(f.chunk_id for f in facts))
        start_tier = (
            min(
                range(len(DIFFICULTIES)),
                key=lambda i: abs(DIFFICULTIES[i] - preferred_difficulty),
            )
            if preferred_difficulty is not None
            else None
        )
        base_diff = DIFFICULTIES[
            ((attempt if start_tier is None else start_tier) + difficulty_offset)
            % len(DIFFICULTIES)
        ]

        avoid_list = "\n".join(f"- {stem[:200]}" for stem in existing_stems[:8])
        avoid_prompt = (
            "Do not repeat or rephrase these questions:\n"
            f"{avoid_list}\n"
            "Do not ask about the same fact, even rephrased.\n\n"
            if avoid_list
            else ""
        )
        feedback_prompt = (
            f"Note: your previous attempt was rejected ({feedback}). Fix that issue.\n\n"
            if feedback
            else ""
        )

        if is_batch:
            facts_block = "\n".join(
                f"[{i}] {f.text[:600]}" for i, f in enumerate(facts, 1)
            )
            system, schema = GEN_BATCH_SYSTEM, GEN_BATCH_SCHEMA
            max_tok = min(GEN_BATCH_MAX_TOKENS, 750 * len(facts))
            user = (
                f"{avoid_prompt}{feedback_prompt}Concept: {concept_name}\n{description}\n"
                f"Target difficulty: {base_diff}\n"
                f"Write {len(facts)} distinct questions (one for each numbered fact):\n{facts_block}\n\n"
                f"Source text:\n{source}"
            )
        else:
            system, schema = GEN_SYSTEM, GEN_SCHEMA
            max_tok = GEN_MAX_TOKENS
            angle = QUESTION_ANGLES[attempt % len(QUESTION_ANGLES)]
            user = (
                f"{avoid_prompt}{feedback_prompt}Concept: {concept_name}\n{description}\n"
                f"Target difficulty: {base_diff}\n"
                f"Question angle: {angle}\n"
                f"Write one question whose answer is stated in this sentence: "
                f"{facts[0].text[:1200]}\n\nSource text:\n{source}"
            )

        try:
            request = lambda: self._llm.generate(
                system, user, json_mode=schema, max_tokens=max_tok
            )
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
            obj = extract_json(raw)
            if obj is None:
                raise ValueError("no JSON object")
            raw_items = (
                obj.get("questions")
                if is_batch and isinstance(obj.get("questions"), list)
                else [obj]
            )
            drafts: list[Draft] = []
            for item in raw_items[: len(facts)]:
                try:
                    drafts.append(Draft.model_validate(item))
                except ValidationError:
                    continue
            if not drafts:
                raise ValueError("no valid drafts")
        except (ValueError, ValidationError)as exc:
            log.warning("unparseable: %s | %r", exc, raw[-300:])
            report.reasons["unparseable"] += 1
            if metrics:
                metrics.record_candidate(False, ["unparseable"], attempt_number)
            return active, False, "unparseable", []

        prepared: list[tuple[Draft, bool | None]] = []
        pre_rejected: list[tuple[Draft, Verdict, bool | None]] = []
        for idx, raw_d in enumerate(drafts):
            diff = DIFFICULTIES[
                (
                    (attempt + idx if start_tier is None else start_tier)
                    + difficulty_offset
                )
                % len(DIFFICULTIES)
            ]
            opts, correct, expl = shuffle_options(
                raw_d.options, raw_d.correct_index, self._rng, raw_d.explanation
            )
            d = raw_d.model_copy(
                update={
                    "options": opts,
                    "correct_index": correct,
                    "explanation": expl,
                    "difficulty": diff,
                }
            )
            shape = check_shape(d.stem, d.options, d.correct_index)
            pre_reasons = (
                list(shape)
                + validate_explanation(d.explanation, d.correct_index)
                + check_pedagogical_fit(d.stem, diff)
            )
            code_verified, code_reasons = await asyncio.to_thread(
                verify_code_answer, d.stem, d.options, d.correct_index
            )
            pre_reasons.extend(code_reasons)
            if pre_reasons:
                pre_rejected.append(
                    (
                        d,
                        Verdict(False, pre_reasons, {"shape": not shape}),
                        code_verified,
                    )
                )
            else:
                prepared.append((d, code_verified))

        for d, verdict, code_verified in pre_rejected:
            v_payload = {
                "checks": verdict.checks,
                "reasons": verdict.reasons,
                "scores": verdict.scores,
            }
            if code_verified is not None:
                v_payload["code_verified"] = bool(code_verified)
            await self._sink_call(
                report,
                metrics,
                self._save_question_sync,
                concept_id,
                d.model_dump(),
                "rejected",
                v_payload,
                chunk_ids,
                None,
            )
            report.rejected += 1
            report.reasons.update(verdict.reasons)
            if metrics:
                metrics.record_candidate(
                    False, verdict.reasons, attempt_number, verdict.scores
                )

        if not prepared:
            top = pre_rejected[0][1].reasons[0] if pre_rejected else "rejected"
            return active, False, top, []

        all_texts = [t for d, _ in prepared for t in ([d.stem] + d.options)]
        all_vecs = (
            await metrics.embed(
                self._emb, all_texts, "candidate_vectors", attempt_number
            )
            if metrics
            else await asyncio.to_thread(self._emb.embed_passages, all_texts)
        )

        survivors: list[tuple[Draft, bool | None, list[float], list[list[float]]]] = []
        batch_seen_vecs: list[list[float]] = []
        rejected_quotes: list[str] = []
        first_fail: str | None = None

        for idx, (d, code_verified) in enumerate(prepared):
            block = all_vecs[idx * 5 : (idx + 1) * 5]
            stem_vec, opt_vecs = block[0], block[1:]
            distinct = max_pairwise_similarity(opt_vecs) < self._opt
            unique = not is_duplicate(
                stem_vec, existing_vecs + batch_seen_vecs, self._dup
            )
            if distinct and unique:
                survivors.append((d, code_verified, stem_vec, opt_vecs))
                batch_seen_vecs.append(stem_vec)
            else:
                max_dup = max((cosine(stem_vec, e) for e in existing_vecs), default=0.0)
                max_opt = max_pairwise_similarity(opt_vecs)
                reasons = [
                    r
                    for r, ok in (
                        ("options_distinct", distinct),
                        ("not_duplicate", unique),
                    )
                    if not ok
                ]
                v = Verdict(
                    False,
                    reasons,
                    {
                        "shape": True,
                        "options_distinct": distinct,
                        "not_duplicate": unique,
                    },
                    {
                        "max_duplicate_similarity": max_dup,
                        "max_option_similarity": max_opt,
                    },
                )
                await self._sink_call(
                    report,
                    metrics,
                    self._save_question_sync,
                    concept_id,
                    d.model_dump(),
                    "rejected",
                    {"checks": v.checks, "reasons": v.reasons, "scores": v.scores},
                    chunk_ids,
                    None,
                )
                report.rejected += 1
                report.reasons.update(reasons)
                if metrics:
                    metrics.record_candidate(False, reasons, attempt_number, v.scores)
                if first_fail is None and reasons:
                    first_fail = reasons[0]
                if not unique:
                    rejected_quotes.append(d.evidence_quote)
                    if d.stem not in existing_stems:
                        existing_stems.append(d.stem)
                        del existing_stems[:-8]

        accepted_quotes: list[str] = []
        if survivors:
            solver_answers = await self._solve_many(
                source, [s[0] for s in survivors], metrics, attempt_number
            )
            for (d, code_verified, stem_vec, opt_vecs), solver_idx in zip(
                survivors, solver_answers
            ):
                verdict = evaluate_candidate(
                    stem=d.stem,
                    options=d.options,
                    correct_index=d.correct_index,
                    solver_index=solver_idx,
                    stem_vec=stem_vec,
                    option_vecs=opt_vecs,
                    existing_stem_vecs=existing_vecs,
                    dup_similarity=self._dup,
                    option_max_similarity=self._opt,
                )
                status = "active" if verdict.ok else "rejected"
                v_payload = {
                    "checks": verdict.checks,
                    "reasons": verdict.reasons,
                    "scores": verdict.scores,
                }
                if code_verified is not None:
                    v_payload["code_verified"] = bool(code_verified)
                await self._sink_call(
                    report,
                    metrics,
                    self._save_question_sync,
                    concept_id,
                    d.model_dump(),
                    status,
                    v_payload,
                    chunk_ids,
                    stem_vec if verdict.ok else None,
                )
                if metrics:
                    metrics.record_candidate(
                        verdict.ok, verdict.reasons, attempt_number, verdict.scores
                    )
                if verdict.ok:
                    active += 1
                    report.active += 1
                    existing_vecs.append(stem_vec)
                    existing_stems.append(d.stem)
                    del existing_stems[:-8]
                    accepted_quotes.append(d.evidence_quote)
                else:
                    report.rejected += 1
                    report.reasons.update(verdict.reasons)
                    if first_fail is None and verdict.reasons:
                        first_fail = verdict.reasons[0]

        return (
            active,
            bool(accepted_quotes),
            first_fail,
            accepted_quotes or rejected_quotes,
        )
