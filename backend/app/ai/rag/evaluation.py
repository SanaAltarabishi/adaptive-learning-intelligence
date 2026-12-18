"""evaluation (merged module).
- run_eval: Usage: python -m app.ai.rag.evaluation eval_set.json
"""
import json
import sys
from app.api.deps import (get_retriever)
from collections.abc import (Sequence)
from math import (log2)
from pathlib import (Path)
from pydantic import (BaseModel, Field, ValidationError, model_validator)
from typing import (Literal)


# ==================== models ====================
class GradedRelevance(BaseModel):
    chunk_id: str
    grade: int = Field(ge=0, le=3, strict=True)


class ExpectedFacet(BaseModel):
    id: str
    fact: str
    supported: bool
    evidence_chunk_ids: list[str]


class FacetPrediction(BaseModel):
    facet_id: str
    asserted: bool
    cited_chunk_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_unique_citations(self):
        if len(set(self.cited_chunk_ids)) != len(self.cited_chunk_ids):
            raise ValueError("cited_chunk_ids must not contain duplicates")
        return self


class EvaluationCase(BaseModel):
    course_id: str
    question: str
    relevant_chunk_ids: list[str]
    case_id: str | None = None
    group_id: str | None = None
    answerability: Literal["answerable", "partial", "unanswerable"] | None = None
    query_form: Literal["direct", "paraphrased"] | None = None
    graded_relevance: list[GradedRelevance] | None = None
    expected_facets: list[ExpectedFacet] | None = None
    relevance_complete: bool | None = None

    @model_validator(mode="after")
    def validate_annotations(self):
        relevant_ids = set(self.relevant_chunk_ids)
        if len(relevant_ids) != len(self.relevant_chunk_ids):
            raise ValueError("relevant_chunk_ids must not contain duplicates")

        if self.graded_relevance is not None:
            grade_by_id = {item.chunk_id: item.grade for item in self.graded_relevance}
            if len(grade_by_id) != len(self.graded_relevance):
                raise ValueError("graded_relevance must not contain duplicate chunk_ids")
            positive_ids = {chunk_id for chunk_id, grade in grade_by_id.items() if grade > 0}
            if positive_ids != relevant_ids:
                raise ValueError(
                    "relevant_chunk_ids must match chunk_ids with positive graded relevance"
                )

        if self.expected_facets is not None:
            facet_ids = [facet.id for facet in self.expected_facets]
            if len(set(facet_ids)) != len(facet_ids):
                raise ValueError("expected_facets must not contain duplicate IDs")

            for facet in self.expected_facets:
                evidence_ids = set(facet.evidence_chunk_ids)
                if facet.supported and not evidence_ids:
                    raise ValueError("supported facets must include evidence chunk IDs")
                if not facet.supported and evidence_ids:
                    raise ValueError("unsupported facets must not include evidence chunk IDs")
                if not evidence_ids.issubset(relevant_ids):
                    raise ValueError("facet evidence must be listed in relevant_chunk_ids")

            support_flags = {facet.supported for facet in self.expected_facets}
            if self.answerability == "partial" and support_flags != {False, True}:
                raise ValueError(
                    "partial cases with expected_facets need supported and unsupported facets"
                )
            if self.answerability == "answerable" and False in support_flags:
                raise ValueError("answerable cases cannot contain unsupported expected facets")
            if self.answerability == "unanswerable" and True in support_flags:
                raise ValueError("unanswerable cases cannot contain supported expected facets")

        if self.answerability == "unanswerable" and relevant_ids:
            raise ValueError("unanswerable cases must not list relevant chunks")

        return self


# ==================== metrics ====================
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


# ==================== run_eval ====================
def load_cases(path: str) -> list[EvaluationCase]:
    with Path(path).open(encoding="utf-8") as dataset_file:
        data = json.load(dataset_file)
    if not isinstance(data, list):
        raise TypeError("Evaluation dataset must be a JSON array")

    cases = []
    for row_index, row in enumerate(data, start=1):
        try:
            cases.append(EvaluationCase.model_validate(row))
        except ValidationError as exc:
            raise ValueError(f"Invalid evaluation dataset row {row_index}: {exc}") from exc
    return cases


def _format_metric(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def _format_report(cases: list[EvaluationCase], results: list[list[str]]) -> str:
    relevant = [set(case.relevant_chunk_ids) for case in cases]
    legacy_hit_5 = hit_rate_at_k(results, relevant, 5)
    legacy_hit_10 = hit_rate_at_k(results, relevant, 10)
    legacy_mrr = mrr(results, relevant)

    lines = [
        "Legacy retrieval aggregates (all rows; existing Hit@K/MRR semantics):",
        f"hit@5={legacy_hit_5:.3f} hit@10={legacy_hit_10:.3f} mrr={legacy_mrr:.3f}",
        "Annotation-dependent retrieval aggregates (eligible judged cases only):",
    ]
    for k in (5, 10):
        lines.append(
            f"precision@{k}={_format_metric(precision_at_k(results, cases, k))} "
            f"recall@{k}={_format_metric(recall_at_k(results, cases, k))} "
            f"ndcg@{k}={_format_metric(ndcg_at_k(results, cases, k))}"
        )

    lines.append("Per-case results:")
    for row_index, (case, retrieved, rel) in enumerate(
        zip(cases, results, relevant), start=1
    ):
        legacy = (
            f"hit@5={hit_rate_at_k([retrieved], [rel], 5):.3f} "
            f"hit@10={hit_rate_at_k([retrieved], [rel], 10):.3f} "
            f"mrr={mrr([retrieved], [rel]):.3f}"
        )
        annotation_metrics = " ".join(
            f"{name}@{k}={_format_metric(metric([retrieved], [case], k))}"
            for k in (5, 10)
            for name, metric in (
                ("precision", precision_at_k),
                ("recall", recall_at_k),
                ("ndcg", ndcg_at_k),
            )
        )
        case_id = json.dumps(case.case_id) if case.case_id is not None else "n/a"
        question = json.dumps(case.question, ensure_ascii=False)
        retrieved_ids = json.dumps(retrieved, ensure_ascii=False)
        lines.append(
            f"row={row_index} case_id={case_id} course_id={json.dumps(case.course_id)} "
            f"question={question} retrieved_chunk_ids={retrieved_ids} "
            f"{legacy} {annotation_metrics}"
        )

    return "\n".join(lines)


def main(path: str) -> None:
    cases = load_cases(path)
    retriever = get_retriever()
    results = []
    for case in cases:
        got = retriever.retrieve(case.course_id, case.question)
        results.append([c.id for c in got])
    print(_format_report(cases, results))


if __name__ == "__main__":
    main(sys.argv[1])
