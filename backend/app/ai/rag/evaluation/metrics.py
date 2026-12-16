from collections.abc import Sequence
from math import log2

from .models import EvaluationCase, FacetPrediction


def hit_rate_at_k(results: list[list[str]], relevant: list[set[str]], k: int) -> float:
    if not results:
        return 0.0
    hits = sum(1 for r, rel in zip(results, relevant) if rel & set(r[:k]))
    return hits / len(results)


def mrr(results: list[list[str]], relevant: list[set[str]]) -> float:
    if not results:
        return 0.0
    total = 0.0
    for r, rel in zip(results, relevant):
        for rank, cid in enumerate(r, start=1):
            if cid in rel:
                total += 1.0 / rank
                break
    return total / len(results)


def _validate_k(k: int) -> None:
    if k < 1:
        raise ValueError("k must be at least 1")


def _validate_alignment(
    results: Sequence[Sequence[str]], cases: Sequence[EvaluationCase]
) -> None:
    if len(results) != len(cases):
        raise ValueError("results and cases must have the same length")


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def precision_at_k(
    results: Sequence[Sequence[str]], cases: Sequence[EvaluationCase], k: int
) -> float | None:
    """Macro-averaged P@K; excludes cases with unjudged retrieved chunks.

    A complete relevance annotation explicitly treats unlisted chunks as
    irrelevant. Otherwise every retrieved chunk in the top K must be explicitly
    judged by a grade or listed as relevant. Missing result slots count as
    non-relevant, and the denominator is always K. Returns None if no cases
    have sufficient judgments.
    """
    _validate_k(k)
    _validate_alignment(results, cases)
    scores = []

    for retrieved, case in zip(results, cases):
        top_k = retrieved[:k]
        relevant = set(case.relevant_chunk_ids)
        if case.relevance_complete is True:
            scores.append(len(set(top_k) & relevant) / k)
            continue

        grade_by_id = {
            item.chunk_id: item.grade for item in case.graded_relevance or []
        }
        judged_ids = relevant | set(grade_by_id)
        has_annotations = bool(judged_ids) or case.relevance_complete is not None
        if has_annotations and all(chunk_id in judged_ids for chunk_id in top_k):
            scores.append(len(set(top_k) & relevant) / k)

    return _mean(scores)


def recall_at_k(
    results: Sequence[Sequence[str]], cases: Sequence[EvaluationCase], k: int
) -> float | None:
    """Macro-averaged Recall@K over cases with complete, non-empty judgments.

    Returns None when no case has a non-zero, complete relevant set.
    """
    _validate_k(k)
    _validate_alignment(results, cases)
    scores = []

    for retrieved, case in zip(results, cases):
        relevant = set(case.relevant_chunk_ids)
        if case.relevance_complete is not True or not relevant:
            continue
        scores.append(len(set(retrieved[:k]) & relevant) / len(relevant))

    return _mean(scores)


def ndcg_at_k(
    results: Sequence[Sequence[str]], cases: Sequence[EvaluationCase], k: int
) -> float | None:
    """Macro-averaged graded nDCG@K for complete judgments with positive IDCG.

    Uses gain 2**grade - 1 and logarithmic rank discount. Completeness makes
    unlisted chunks explicitly grade 0; cases without graded annotations or a
    positive ideal DCG are excluded. Returns None if no cases qualify.
    """
    _validate_k(k)
    _validate_alignment(results, cases)
    scores = []

    for retrieved, case in zip(results, cases):
        if case.relevance_complete is not True or case.graded_relevance is None:
            continue

        grade_by_id = {
            item.chunk_id: item.grade for item in case.graded_relevance
        }
        ideal_grades = sorted(grade_by_id.values(), reverse=True)[:k]
        ideal_dcg = sum(
            (2**grade - 1) / log2(rank + 1)
            for rank, grade in enumerate(ideal_grades, start=1)
        )
        if ideal_dcg == 0:
            continue

        deduplicated = list(dict.fromkeys(retrieved))[:k]
        dcg = sum(
            (2 ** grade_by_id.get(chunk_id, 0) - 1) / log2(rank + 1)
            for rank, chunk_id in enumerate(deduplicated, start=1)
        )
        scores.append(min(1.0, max(0.0, dcg / ideal_dcg)))

    return _mean(scores)


def _facet_cases(
    cases: Sequence[EvaluationCase],
    predictions: Sequence[Sequence[FacetPrediction] | None],
):
    if len(cases) != len(predictions):
        raise ValueError("cases and predictions must have the same length")

    for case, case_predictions in zip(cases, predictions):
        if case.expected_facets is None or case_predictions is None:
            continue
        predictions_by_id = {item.facet_id: item for item in case_predictions}
        if len(predictions_by_id) != len(case_predictions):
            raise ValueError("predictions must not contain duplicate facet_ids")
        yield case.expected_facets, predictions_by_id


def supported_facet_coverage(
    cases: Sequence[EvaluationCase],
    predictions: Sequence[Sequence[FacetPrediction] | None],
) -> float | None:
    """Micro-average of supported facets asserted; None if no facets are judged."""
    covered = 0
    total = 0
    for facets, predicted in _facet_cases(cases, predictions):
        for facet in facets:
            if facet.supported:
                total += 1
                covered += int(
                    facet.id in predicted and predicted[facet.id].asserted
                )
    return covered / total if total else None


def unsupported_facet_assertion_rate(
    cases: Sequence[EvaluationCase],
    predictions: Sequence[Sequence[FacetPrediction] | None],
) -> float | None:
    """Micro-average of unsupported facets asserted; None if none are judged."""
    asserted = 0
    total = 0
    for facets, predicted in _facet_cases(cases, predictions):
        for facet in facets:
            if not facet.supported:
                total += 1
                asserted += int(
                    facet.id in predicted and predicted[facet.id].asserted
                )
    return asserted / total if total else None


def citation_precision(
    cases: Sequence[EvaluationCase],
    predictions: Sequence[Sequence[FacetPrediction] | None],
) -> float | None:
    """Share of emitted facet citations that support the claim.

    Returns None if there are no citations in cases with facet annotations.
    """
    valid = 0
    total = 0
    for facets, predicted in _facet_cases(cases, predictions):
        facets_by_id = {facet.id: facet for facet in facets}
        for prediction in predicted.values():
            for chunk_id in prediction.cited_chunk_ids:
                total += 1
                facet = facets_by_id.get(prediction.facet_id)
                valid += int(
                    prediction.asserted
                    and facet is not None
                    and facet.supported
                    and chunk_id in facet.evidence_chunk_ids
                )
    return valid / total if total else None


def citation_recall(
    cases: Sequence[EvaluationCase],
    predictions: Sequence[Sequence[FacetPrediction] | None],
) -> float | None:
    """Share of supported facets asserted with a valid citation.

    Returns None if no supported facets are annotated.
    """
    cited = 0
    total = 0
    for facets, predicted in _facet_cases(cases, predictions):
        predictions_by_id = predicted
        for facet in facets:
            if not facet.supported:
                continue
            total += 1
            prediction = predictions_by_id.get(facet.id)
            if prediction is not None and prediction.asserted:
                cited += int(
                    any(
                        chunk_id in facet.evidence_chunk_ids
                        for chunk_id in prediction.cited_chunk_ids
                    )
                )
    return cited / total if total else None


