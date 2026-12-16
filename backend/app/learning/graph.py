from graphlib import CycleError, TopologicalSorter
from typing import Iterable, Mapping


class CycleDetected(ValueError):
    pass


def topological_order(prereqs: Mapping[str, Iterable[str]]) -> list[str]:
    """prereqs maps concept -> its prerequisites. Returns prerequisites-first order."""
    graph = {k: set(v) for k, v in prereqs.items()}
    for deps in list(graph.values()):
        for d in deps:
            graph.setdefault(d, set())
    try:
        return list(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise CycleDetected(f"Prerequisite cycle: {exc.args[1]}") from exc


