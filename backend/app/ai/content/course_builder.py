"""course_builder (merged module).

"""
import asyncio
import logging
import numpy as np
import time
from app.ai.content.processing_metrics import (ProcessingMetrics)
from app.ai.content.question_pipeline import (extract_json)
from app.ai.content.checks import (normalize_for_match)
from app.ai.llm import (LLMProvider)
from app.core.config import (get_settings)
from app.learning.rules import (CycleDetected, topological_order)
from app.learning.placement import (MIN_STAGES_FOR_PLACEMENT)
from app.learning.placement_service import (prepare_placement)
from app.learning.rules import (stable_order)
from app.repositories.jobs_repo import (PRIORITY_QUESTIONS)
from dataclasses import (dataclass)
from typing import (Mapping, Sequence)


# ==================== concept_extractor ====================
log = logging.getLogger(__name__)

EXTRACT_MAX_TOKENS = 3500

SYSTEM = (
    "You analyze the outline of course material and split it into learnable concepts. "
    'Return JSON: {"concepts": [{"name": str, "description": str, '
    '"prerequisites": [concept names]}]}. Rules: cover EVERY major chapter and topic in the '
    "outline, do not stop early; merge tiny related sections into one concept "
    "(for example pass, break and continue); each concept is a unit a student can master "
    "in one sitting; order concepts in the logical learning order from fundamentals to advanced, "
    "NOT in the order of the outline; prerequisites must be names that appear "
    "in your own list; use the same language as the material; no duplicates."
)


@dataclass
class ConceptDraft:
    name: str
    description: str
    prerequisites: list[str]


def build_outline(
    items: list[tuple[list[str], str]],
    max_chars: int = 9000,
    max_depth: int = 2,
    snippet_chars: int = 70,
) -> str:
    seen: set[tuple[str, ...]] = set()
    groups: dict[str, list[str]] = {}
    for heading, text in items:
        path = tuple(heading[:max_depth])
        if path in seen:
            continue
        seen.add(path)
        top = path[0] if path else "(no heading)"
        title = " > ".join(path) if path else "(no heading)"
        snippet = " ".join(text.split())[:snippet_chars]
        groups.setdefault(top, []).append(f"- {title}: {snippet}")
    if not groups:
        return ""

    total = sum(len(e) + 1 for entries in groups.values() for e in entries)
    budget = max_chars if total <= max_chars else max_chars // len(groups)
    lines: list[str] = []
    for entries in groups.values():
        used = 0
        for entry in entries:
            if total > max_chars and used + len(entry) + 1 > budget:
                break
            lines.append(entry)
            used += len(entry) + 1
    return "\n".join(lines)


def parse_concepts(raw: str, max_concepts: int) -> list[ConceptDraft]:
    data = extract_json(raw)
    rows = data.get("concepts") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    drafts: list[ConceptDraft] = []
    by_key: dict[str, ConceptDraft] = {}
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("name"), str):
            continue
        name = " ".join(r["name"].split())[:120]
        key = normalize_for_match(name)
        if not key or key in by_key:
            continue
        prereqs = [p for p in (r.get("prerequisites") or []) if isinstance(p, str)]
        d = ConceptDraft(name, str(r.get("description") or "")[:500], prereqs)
        by_key[key] = d
        drafts.append(d)
        if len(drafts) >= max_concepts:
            break

    graph: dict[str, list[str]] = {normalize_for_match(d.name): [] for d in drafts}
    for d in drafts:
        me = normalize_for_match(d.name)
        kept: list[str] = []
        for p in d.prerequisites:
            pk = normalize_for_match(p)
            if pk == me or pk not in by_key or by_key[pk].name in kept:
                continue
            graph[me].append(pk)
            try:
                topological_order(graph)
                kept.append(by_key[pk].name)
            except CycleDetected:
                graph[me].remove(pk)
                log.info("Dropped cyclic prerequisite %s -> %s", d.name, p)
        d.prerequisites = kept
    return drafts


async def extract_concepts(
    llm: LLMProvider,
    outline: str,
    max_concepts: int,
    metrics: ProcessingMetrics | None = None,
) -> list[ConceptDraft]:
    user = (
        f"Use at most {max_concepts} concepts and cover the whole outline.\n\n"
        f"Material outline:\n{outline}"
    )
    for attempt in range(1, 3):
        request = lambda: llm.generate(SYSTEM, user, json_mode=True, max_tokens=EXTRACT_MAX_TOKENS)
        raw = (
            await metrics.call_llm("concept_extraction", attempt, request)
            if metrics
            else await request()
        )
        drafts = parse_concepts(raw, max_concepts)
        if drafts:
            return drafts
        if metrics:
            metrics.emit(
                "CONCEPT",
                "extraction_attempt_rejected",
                attempt=attempt,
                reason="no_valid_concepts",
            )
    return []


# ==================== concept_linker ====================
def assign_chunks(chunk_vecs: Mapping[str, Sequence[float]],
                  concept_vecs: Mapping[str, Sequence[float]],
                  min_similarity: float = 0.0,
                  ensure_coverage: bool = True,
                  min_chunks: int = 1) -> dict[str, str]:
    """Assign each chunk to its most similar concept (cosine). E5 similarities are compressed
    into a narrow band, so the default keeps the argmax rather than using an absolute cutoff.

    ensure_coverage: plain argmax leaves some concepts with NO chunk (a few chunks attract
    all the concepts), and a concept with no source text can never get questions - its stage
    stays "preparing" forever and blocks everything after it. So every concept that got
    nothing takes the most similar chunk from a concept that has more than one.

    min_chunks: a single title-only chunk ("THE WATER CYCLE", 15 characters) is no better than
    none: the lesson is rejected for lack of material and the stage never opens. Every concept
    below this count takes the most similar chunks from concepts that keep at least this many."""
    if not chunk_vecs or not concept_vecs:
        return {}
    cids = list(concept_vecs)
    kids = list(chunk_vecs)
    c = np.asarray([concept_vecs[k] for k in cids], dtype=float)
    c /= np.linalg.norm(c, axis=1, keepdims=True) + 1e-12
    v = np.asarray([chunk_vecs[k] for k in kids], dtype=float)
    v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-12
    sims = v @ c.T  # (chunks, concepts)

    owner = {i: int(np.argmax(sims[i])) for i in range(len(kids))}
    owner = {i: j for i, j in owner.items() if float(sims[i, j]) >= min_similarity}

    if ensure_coverage:
        need = max(1, min_chunks)
        counts = {j: 0 for j in range(len(cids))}
        for j in owner.values():
            counts[j] += 1
        for j in sorted(counts, key=counts.get):  # poorest concept first
            while counts[j] < need:
                donors = [i for i in range(len(kids))
                          if i in owner and owner[i] != j and counts[owner[i]] > need]
                if not donors:
                    break  # nothing left to share
                best = max(donors, key=lambda i: sims[i, j])
                counts[owner[best]] -= 1
                owner[best] = j
                counts[j] += 1
    return {kids[i]: cids[j] for i, j in owner.items()}


# ==================== processor ====================
class CourseProcessor:
    """Runs after upload: concepts -> prerequisites -> chunk linking -> queue stage 1."""

    def __init__(
        self,
        llm,
        embedder,
        content_repo,
        pipeline=None,
        *,
        max_concepts: int,
        target_questions: int = 8,
        max_attempts: int = 24,
        link_min_similarity: float = 0.0,
        model_name: str = "",
        jobs_repo=None,
        **_: object,
    ) -> None:
        self._llm, self._emb, self._repo, self._pipe = (
            llm,
            embedder,
            content_repo,
            pipeline,
        )
        self._jobs_repo = jobs_repo
        self._max_concepts = max_concepts
        self._target = target_questions
        self._max_attempts = max_attempts
        self._link_min = link_min_similarity
        self._model_name = model_name
        self._max_questions_per_fact = max(1, get_settings().max_questions_per_fact)

    def _effective_target(self, fact_count: int) -> int:
        return min(self._target, fact_count * self._max_questions_per_fact)

    async def process_course(
        self, course_id: str, job_id: str, force: bool = False
    ) -> str:
        repo = self._repo
        metrics = ProcessingMetrics(job_id, course_id, self._model_name)
        metrics.emit("COURSE", "processing_started")
        metrics.emit("LLM", "model_configured", model_status="not_verified")
        await asyncio.to_thread(repo.set_course_status, course_id, "processing", None)
        status = "failed"
        try:
            summary = await self._run(course_id, metrics, job_id, force)
        except Exception as exc:
            metrics.emit("COURSE", "processing_failed", error_type=type(exc).__name__)
            await asyncio.to_thread(
                repo.set_course_status, course_id, "failed", str(exc)[:500]
            )
            raise
        else:
            outcome = await self._settle(course_id, summary)
            status = "failed" if outcome == "failed" else "completed"
            return summary
        finally:
            metrics.finish(status)

    async def _settle(self, course_id: str, summary: str) -> str:
        """`ready` only when the level test is complete (the repo decides). Without a job queue
        (no generation at all) the course is simply ready."""
        finalize = getattr(self._repo, "finalize_course_readiness", None)
        if self._jobs_repo is None or finalize is None:
            await asyncio.to_thread(self._repo.set_course_status, course_id, "ready", summary)
            return "ready"
        return await asyncio.to_thread(finalize, course_id, summary)

    async def _prepare_placement(self, course_id: str) -> None:
        """Select the test concepts and queue their question generation (idempotent)."""
        if self._jobs_repo is None:
            return
        order = await asyncio.to_thread(self._repo.concept_order, course_id)
        prereqs = await asyncio.to_thread(self._repo.prerequisites, course_id)
        await asyncio.to_thread(
            prepare_placement, self._repo, self._jobs_repo, course_id,
            stable_order(order, prereqs),
        )

    async def _finish_roadmap(self, course_id: str, drafts, ids: dict[str, str]) -> str:
        if self._jobs_repo is not None:
            roots = [ids[d.name] for d in drafts if not d.prerequisites][:1] or [
                ids[drafts[0].name]
            ]
            if len(drafts) < MIN_STAGES_FOR_PLACEMENT:
                # No level test is offered for so few stages: start the first stage right away.
                # Otherwise it waits for the test, so its questions can follow the level.
                for cid in roots:
                    await asyncio.to_thread(self._repo.set_concept_status, cid, "queued", None)
                    await asyncio.to_thread(
                        self._jobs_repo.enqueue_concept, cid, PRIORITY_QUESTIONS
                    )

            if len(drafts) >= MIN_STAGES_FOR_PLACEMENT:
                await self._prepare_placement(course_id)
        return f"{len(drafts)} concepts (questions are generated stage by stage)"

    async def _run(
        self,
        course_id: str,
        metrics: ProcessingMetrics,
        job_id: str | None = None,
        force: bool = False,
    ) -> str:
        repo = self._repo
        last_job_touch: float | None = None

        async def touch_job_if_due() -> None:
            nonlocal last_job_touch
            if self._jobs_repo is None or job_id is None:
                return
            now = time.monotonic()
            if last_job_touch is None or now - last_job_touch >= 30:
                await asyncio.to_thread(self._jobs_repo.touch, job_id)
                last_job_touch = time.monotonic()

        if force:
            await asyncio.to_thread(repo.delete_course_concepts, course_id)
        if not force and self._jobs_repo is not None:
            existing = await asyncio.to_thread(repo.prerequisites, course_id)
            if existing:
                await self._prepare_placement(course_id)  # a retry resumes the level test
                return f"{len(existing)} concepts (roadmap kept)"
        items = await asyncio.to_thread(repo.course_outline_items, course_id)
        if not items:
            raise ValueError("Course has no content to process")
        metrics.emit("CONCEPT", "extraction_started")
        started = time.perf_counter()
        concept_cap = max(3, min(self._max_concepts, len(items)))
        try:
            drafts = await extract_concepts(
                self._llm, build_outline(items), concept_cap, metrics
            )
        except Exception as exc:
            duration_ms = (time.perf_counter() - started) * 1000
            metrics.add_stage_duration("concept_extraction", duration_ms)
            metrics.emit(
                "CONCEPT",
                "extraction_failed",
                duration_ms=round(duration_ms, 1),
                error_type=type(exc).__name__,
            )
            raise
        duration_ms = (time.perf_counter() - started) * 1000
        metrics.add_stage_duration("concept_extraction", duration_ms)
        metrics.emit(
            "CONCEPT",
            "extraction_completed",
            duration_ms=round(duration_ms, 1),
            concept_count=len(drafts),
        )
        await touch_job_if_due()
        if not drafts:
            raise ValueError("Could not extract concepts from the material")

        save = getattr(repo, "save_roadmap", None)
        if save is not None:  # one transaction instead of a round trip per concept and edge
            ids = await asyncio.to_thread(save, course_id, drafts)
        else:
            ids = {}
            for i, d in enumerate(drafts):
                ids[d.name] = await asyncio.to_thread(
                    repo.upsert_concept, course_id, d.name, d.description, i
                )
            for d in drafts:
                for p in d.prerequisites:
                    await asyncio.to_thread(repo.add_prerequisite, ids[d.name], ids[p])
        try:
            topological_order(await asyncio.to_thread(repo.prerequisites, course_id))
        except CycleDetected as exc:
            raise ValueError(str(exc)) from exc

        concept_texts = [f"{d.name}. {d.description}" for d in drafts]
        cvecs = await metrics.embed(self._emb, concept_texts, "concept_vectors")
        chunk_vecs = await asyncio.to_thread(repo.chunk_embeddings, course_id)
        mapping = assign_chunks(
            chunk_vecs, {ids[d.name]: v for d, v in zip(drafts, cvecs)}, self._link_min,
            min_chunks=get_settings().concept_min_chunks,
        )
        await asyncio.to_thread(repo.assign_chunk_concepts, mapping)

        return await self._finish_roadmap(course_id, drafts, ids)
