from dataclasses import dataclass
from typing import Mapping, Iterable

from app.learning.graph import topological_order


@dataclass(frozen=True)
class PathItem:
    concept_id: str
    p_known: float
    ready: bool
    missing_prereqs: tuple[str, ...]


def build_path(
    prereqs: Mapping[str, Iterable[str]],
    mastery: Mapping[str, float],
    threshold: float = 0.95,
) -> list[PathItem]:
    """Unmastered concepts in prerequisite order; `ready` if all prerequisites are mastered."""
    order = topological_order(prereqs)
    items: list[PathItem] = []
    for cid in order:
        p = mastery.get(cid, 0.0)
        if p >= threshold:
            continue
        missing = tuple(d for d in prereqs.get(cid, ()) if mastery.get(d, 0.0) < threshold)
        items.append(PathItem(cid, p, not missing, missing))
    return items
