"""Usage: python -m app.ai.rag.evaluation.run_eval eval_set.json
eval_set.json: [{"course_id": "...", "question": "...", "relevant_chunk_ids": ["..."]}]"""
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from app.ai.rag.evaluation.metrics import (
    hit_rate_at_k,
    mrr,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
)
from app.ai.rag.evaluation.models import EvaluationCase
from app.api.deps import get_retriever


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


