import json
import logging
from dataclasses import dataclass

from app.ai.content.processing_metrics import ProcessingMetrics
from app.ai.content.validators import normalize_for_match
from app.ai.llm.base import LLMProvider
from app.learning.graph import CycleDetected, topological_order

log = logging.getLogger(__name__)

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
    """One short entry per distinct heading path (top `max_depth` levels).

    If everything fits, all entries are kept. Otherwise every top-level chapter gets an
    equal share of the budget, so late chapters can never be cut off entirely.
    """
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
    """Validate LLM output: dedupe, drop unknown/self prerequisites, break cycles."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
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
        request = lambda: llm.generate(SYSTEM, user, json_mode=True)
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
