import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.ai.rag.evaluation import run_eval
from app.ai.rag.evaluation.metrics import (
    citation_precision,
    citation_recall,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
    supported_facet_coverage,
    unsupported_facet_assertion_rate,
)
from app.ai.rag.evaluation.models import EvaluationCase, FacetPrediction


def test_all_existing_eval_set_records_remain_valid():
    dataset_path = Path(__file__).resolve().parents[2] / "eval_set.json"
    records = json.loads(dataset_path.read_text(encoding="utf-8"))

    cases = [EvaluationCase.model_validate(record) for record in records]

    assert len(cases) == len(records)
    assert all(
        case.answerability is None
        for case in cases
        if not case.relevant_chunk_ids
    )


def _case(**overrides):
    data = {
        "course_id": "course-1",
        "question": "What does the document say?",
        "relevant_chunk_ids": ["chunk-1"],
    }
    data.update(overrides)
    return data


def test_legacy_record_without_optional_fields_remains_valid():
    case = EvaluationCase.model_validate(_case())

    assert case.course_id == "course-1"
    assert case.relevant_chunk_ids == ["chunk-1"]
    assert case.case_id is None
    assert case.group_id is None
    assert case.answerability is None
    assert case.query_form is None
    assert case.graded_relevance is None
    assert case.expected_facets is None


@pytest.mark.parametrize("answerability", ["answerable", "partial", "unanswerable"])
def test_accepts_answerability_labels(answerability):
    relevant_ids = [] if answerability == "unanswerable" else ["chunk-1"]

    case = EvaluationCase.model_validate(
        _case(answerability=answerability, relevant_chunk_ids=relevant_ids)
    )

    assert case.answerability == answerability


@pytest.mark.parametrize("query_form", ["direct", "paraphrased"])
def test_accepts_query_forms(query_form):
    case = EvaluationCase.model_validate(_case(query_form=query_form))

    assert case.query_form == query_form


def test_empty_relevant_ids_do_not_infer_unanswerable():
    case = EvaluationCase.model_validate(_case(relevant_chunk_ids=[]))

    assert case.relevant_chunk_ids == []
    assert case.answerability is None
    assert case.relevance_complete is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"answerability": "paraphrased"},
        {"query_form": "indirect"},
        {"graded_relevance": [{"chunk_id": "chunk-1", "grade": -1}]},
        {"graded_relevance": [{"chunk_id": "chunk-1", "grade": 4}]},
        {"graded_relevance": [{"chunk_id": "chunk-1", "grade": 1.5}]},
    ],
)
def test_rejects_invalid_labels_and_grades(overrides):
    with pytest.raises(ValidationError):
        EvaluationCase.model_validate(_case(**overrides))


def test_partial_case_can_include_supported_and_unsupported_facets():
    case = EvaluationCase.model_validate(
        _case(
            answerability="partial",
            expected_facets=[
                {
                    "id": "known",
                    "fact": "The document gives the setup steps.",
                    "supported": True,
                    "evidence_chunk_ids": ["chunk-1"],
                },
                {
                    "id": "unknown",
                    "fact": "The document gives the battery capacity.",
                    "supported": False,
                    "evidence_chunk_ids": [],
                },
            ],
        )
    )

    assert [facet.supported for facet in case.expected_facets] == [True, False]


@pytest.mark.parametrize(
    "facet",
    [
        {
            "id": "missing-evidence",
            "fact": "A supported fact.",
            "supported": True,
            "evidence_chunk_ids": [],
        },
        {
            "id": "unsupported-with-evidence",
            "fact": "An unsupported fact.",
            "supported": False,
            "evidence_chunk_ids": ["chunk-1"],
        },
        {
            "id": "unknown-chunk",
            "fact": "A supported fact.",
            "supported": True,
            "evidence_chunk_ids": ["chunk-2"],
        },
    ],
)
def test_rejects_invalid_facet_evidence_references(facet):
    with pytest.raises(ValidationError):
        EvaluationCase.model_validate(_case(expected_facets=[facet]))


def test_rejects_inconsistent_graded_relevance():
    with pytest.raises(ValidationError):
        EvaluationCase.model_validate(
            _case(graded_relevance=[{"chunk_id": "chunk-2", "grade": 2}])
        )


def test_rejects_unanswerable_case_with_relevant_chunks():
    with pytest.raises(ValidationError):
        EvaluationCase.model_validate(_case(answerability="unanswerable"))


def test_precision_skips_unjudged_results_and_scores_mixed_judgments():
    unannotated = EvaluationCase.model_validate(_case(relevant_chunk_ids=[]))
    incomplete = EvaluationCase.model_validate(
        _case(graded_relevance=[{"chunk_id": "chunk-1", "grade": 2}])
    )
    complete = EvaluationCase.model_validate(
        _case(
            graded_relevance=[
                {"chunk_id": "chunk-1", "grade": 2},
                {"chunk_id": "chunk-2", "grade": 0},
            ],
            relevance_complete=True,
        )
    )

    assert precision_at_k([["unknown"]], [unannotated], 1) is None
    assert precision_at_k([["unknown", "chunk-1"]], [incomplete], 2) is None
    assert precision_at_k([["chunk-1", "chunk-2"]], [complete], 2) == 0.5


def test_recall_requires_complete_nonempty_relevance_judgments():
    incomplete = EvaluationCase.model_validate(_case())
    complete = EvaluationCase.model_validate(_case(relevance_complete=True))

    assert recall_at_k([["chunk-1"]], [incomplete], 1) is None
    assert recall_at_k([["other"]], [complete], 1) == 0.0
    assert recall_at_k(
        [[]], [EvaluationCase.model_validate(_case(relevant_chunk_ids=[], relevance_complete=True))], 1
    ) is None


def test_graded_ndcg_uses_explicit_grades_and_complete_judgments():
    case = EvaluationCase.model_validate(
        _case(
            relevant_chunk_ids=["chunk-1", "chunk-2"],
            graded_relevance=[
                {"chunk_id": "chunk-1", "grade": 1},
                {"chunk_id": "chunk-2", "grade": 3},
            ],
            relevance_complete=True,
        )
    )
    incomplete = EvaluationCase.model_validate(
        _case(
            relevant_chunk_ids=["chunk-1", "chunk-2"],
            graded_relevance=[
                {"chunk_id": "chunk-1", "grade": 1},
                {"chunk_id": "chunk-2", "grade": 3},
            ],
        )
    )

    assert ndcg_at_k([["chunk-1", "chunk-2"]], [case], 2) == pytest.approx(
        (1 + 7 / 1.584962500721156) / (7 + 1 / 1.584962500721156)
    )
    assert ndcg_at_k([["chunk-1"]], [incomplete], 1) is None

    no_positive_gain = EvaluationCase.model_validate(
        _case(
            relevant_chunk_ids=[],
            graded_relevance=[{"chunk_id": "chunk-2", "grade": 0}],
            relevance_complete=True,
        )
    )
    assert ndcg_at_k([["chunk-2"]], [no_positive_gain], 1) is None


def test_precision_at_k_uses_k_as_denominator_when_results_are_short():
    case = EvaluationCase.model_validate(
        _case(relevance_complete=True)
    )

    assert precision_at_k([["chunk-1"]], [case], 3) == pytest.approx(1 / 3)
    assert precision_at_k([[]], [case], 3) == 0.0


def test_ndcg_deduplicates_retrieved_chunks_before_scoring():
    case = EvaluationCase.model_validate(
        _case(
            relevant_chunk_ids=["best", "other"],
            graded_relevance=[
                {"chunk_id": "best", "grade": 3},
                {"chunk_id": "other", "grade": 1},
            ],
            relevance_complete=True,
        )
    )

    score = ndcg_at_k([["best", "best"]], [case], 2)

    assert score == pytest.approx(7 / (7 + 1 / 1.584962500721156))
    assert 0.0 <= score <= 1.0


def test_retrieval_metrics_are_macro_averaged_across_cases():
    first = EvaluationCase.model_validate(
        _case(
            relevant_chunk_ids=["first"],
            graded_relevance=[{"chunk_id": "first", "grade": 3}],
            relevance_complete=True,
        )
    )
    second = EvaluationCase.model_validate(
        _case(
            relevant_chunk_ids=["second-1", "second-2", "second-3"],
            graded_relevance=[
                {"chunk_id": "second-1", "grade": 1},
                {"chunk_id": "second-2", "grade": 2},
                {"chunk_id": "second-3", "grade": 3},
            ],
            relevance_complete=True,
        )
    )
    cases = [first, second]
    results = [["first"], ["irrelevant"]]

    assert precision_at_k(results, cases, 1) == 0.5
    assert recall_at_k(results, cases, 1) == 0.5
    assert ndcg_at_k(results, cases, 1) == 0.5


def test_partial_facet_and_citation_metrics_handle_mixed_answer():
    case = EvaluationCase.model_validate(
        _case(
            answerability="partial",
            expected_facets=[
                {
                    "id": "supported",
                    "fact": "The source gives the setup steps.",
                    "supported": True,
                    "evidence_chunk_ids": ["chunk-1"],
                },
                {
                    "id": "unsupported",
                    "fact": "The source gives a battery capacity.",
                    "supported": False,
                    "evidence_chunk_ids": [],
                },
            ],
        )
    )
    predictions = [
        FacetPrediction(
            facet_id="supported",
            asserted=True,
            cited_chunk_ids=["chunk-1", "chunk-2"],
        ),
        FacetPrediction(
            facet_id="unsupported",
            asserted=True,
            cited_chunk_ids=["chunk-2"],
        ),
    ]

    assert supported_facet_coverage([case], [predictions]) == 1.0
    assert unsupported_facet_assertion_rate([case], [predictions]) == 1.0
    assert citation_precision([case], [predictions]) == pytest.approx(1 / 3)
    assert citation_recall([case], [predictions]) == 1.0


def test_facet_metrics_return_none_for_missing_annotations_or_zero_denominators():
    case = EvaluationCase.model_validate(_case())

    assert supported_facet_coverage([case], [[]]) is None
    assert unsupported_facet_assertion_rate([case], [[]]) is None
    assert citation_precision([case], [[]]) is None
    assert citation_recall([case], [[]]) is None


def test_facet_and_citation_metrics_are_micro_averaged_across_cases():
    first = EvaluationCase.model_validate(
        _case(
            relevant_chunk_ids=["evidence-1"],
            answerability="partial",
            expected_facets=[
                {
                    "id": "supported-1",
                    "fact": "Supported fact.",
                    "supported": True,
                    "evidence_chunk_ids": ["evidence-1"],
                },
                {
                    "id": "unsupported-1",
                    "fact": "Unsupported fact.",
                    "supported": False,
                    "evidence_chunk_ids": [],
                },
            ],
        )
    )
    second = EvaluationCase.model_validate(
        _case(
            relevant_chunk_ids=["evidence-2", "evidence-3", "evidence-4"],
            answerability="partial",
            expected_facets=[
                {
                    "id": f"supported-{index}",
                    "fact": "Supported fact.",
                    "supported": True,
                    "evidence_chunk_ids": [f"evidence-{index}"],
                }
                for index in range(2, 5)
            ]
            + [
                {
                    "id": f"unsupported-{index}",
                    "fact": "Unsupported fact.",
                    "supported": False,
                    "evidence_chunk_ids": [],
                }
                for index in range(2, 5)
            ],
        )
    )
    cases = [first, second]

    coverage_predictions = [
        [FacetPrediction(facet_id="supported-1", asserted=True)],
        [],
    ]
    unsupported_predictions = [
        [FacetPrediction(facet_id="unsupported-1", asserted=True)],
        [],
    ]
    citation_predictions = [
        [
            FacetPrediction(
                facet_id="supported-1",
                asserted=True,
                cited_chunk_ids=["evidence-1"],
            )
        ],
        [
            FacetPrediction(
                facet_id=f"supported-{index}",
                asserted=True,
                cited_chunk_ids=["wrong-evidence"],
            )
            for index in range(2, 5)
        ],
    ]

    assert supported_facet_coverage(cases, coverage_predictions) == 0.25
    assert unsupported_facet_assertion_rate(cases, unsupported_predictions) == 0.25
    assert citation_precision(cases, citation_predictions) == 0.25
    assert citation_recall(cases, citation_predictions) == 0.25


def test_citation_metrics_handle_abstention_and_missing_predictions():
    case = EvaluationCase.model_validate(
        _case(
            expected_facets=[
                {
                    "id": "supported",
                    "fact": "Supported fact.",
                    "supported": True,
                    "evidence_chunk_ids": ["chunk-1"],
                }
            ]
        )
    )

    assert citation_precision([case], [[]]) is None
    assert citation_recall([case], [[]]) == 0.0
    assert supported_facet_coverage([case], [[]]) == 0.0
    assert citation_precision([case], [None]) is None
    assert citation_recall([case], [None]) is None


@pytest.mark.parametrize(
    "metric",
    [precision_at_k, recall_at_k, ndcg_at_k],
)
def test_retrieval_metrics_reject_invalid_k(metric):
    case = EvaluationCase.model_validate(_case(relevance_complete=True))

    with pytest.raises(ValueError, match="k must be at least 1"):
        metric([["chunk-1"]], [case], 0)


@pytest.mark.parametrize(
    "metric",
    [precision_at_k, recall_at_k, ndcg_at_k],
)
def test_retrieval_metrics_reject_mismatched_input_lengths(metric):
    case = EvaluationCase.model_validate(_case(relevance_complete=True))

    with pytest.raises(ValueError, match="same length"):
        metric([], [case], 1)


@pytest.mark.parametrize(
    "metric",
    [
        supported_facet_coverage,
        unsupported_facet_assertion_rate,
        citation_precision,
        citation_recall,
    ],
)
def test_facet_metrics_reject_mismatched_input_lengths(metric):
    case = EvaluationCase.model_validate(_case(expected_facets=[]))

    with pytest.raises(ValueError, match="same length"):
        metric([case], [])


def test_runner_loads_existing_legacy_eval_set():
    dataset_path = Path(__file__).resolve().parents[2] / "eval_set.json"

    cases = run_eval.load_cases(str(dataset_path))

    assert len(cases) == 5
    assert cases[-1].relevant_chunk_ids == []
    assert cases[-1].relevance_complete is None
    assert cases[-1].answerability is None


def test_runner_reports_legacy_metrics_with_existing_semantics(
    tmp_path, monkeypatch, capsys
):
    dataset_path = tmp_path / "legacy.json"
    dataset_path.write_text(
        json.dumps(
            [
                _case(case_id="first", question="Q1", relevant_chunk_ids=["a"]),
                _case(case_id="second", question="Q2", relevant_chunk_ids=[]),
            ]
        ),
        encoding="utf-8",
    )

    class FakeRetriever:
        def retrieve(self, course_id, question):
            ids = {"Q1": ["x", "a"], "Q2": ["x"]}[question]
            return [SimpleNamespace(id=chunk_id) for chunk_id in ids]

    monkeypatch.setattr(run_eval, "get_retriever", lambda: FakeRetriever())

    run_eval.main(str(dataset_path))

    report = capsys.readouterr().out
    assert (
        "hit@5=0.500 hit@10=0.500 mrr=0.250"
        in report
    )
    assert "precision@5=n/a recall@5=n/a ndcg@5=n/a" in report
    assert 'row=1 case_id="first"' in report
    assert 'retrieved_chunk_ids=["x", "a"]' in report
    assert 'row=2 case_id="second"' in report


def test_runner_reports_new_metric_aggregates_and_per_case_alignment(
    tmp_path, monkeypatch, capsys
):
    dataset_path = tmp_path / "graded.json"
    dataset_path.write_text(
        json.dumps(
            [
                _case(
                    case_id="answerable",
                    question="Q1",
                    relevant_chunk_ids=["a"],
                    graded_relevance=[{"chunk_id": "a", "grade": 3}],
                    relevance_complete=True,
                ),
                _case(
                    case_id="miss",
                    question="Q2",
                    relevant_chunk_ids=["b"],
                    graded_relevance=[{"chunk_id": "b", "grade": 3}],
                    relevance_complete=True,
                ),
            ]
        ),
        encoding="utf-8",
    )

    class FakeRetriever:
        def retrieve(self, course_id, question):
            ids = {"Q1": ["a"], "Q2": ["x"]}[question]
            return [SimpleNamespace(id=chunk_id) for chunk_id in ids]

    monkeypatch.setattr(run_eval, "get_retriever", lambda: FakeRetriever())

    run_eval.main(str(dataset_path))

    report = capsys.readouterr().out
    assert "precision@5=0.100 recall@5=0.500 ndcg@5=0.500" in report
    assert "precision@10=0.050 recall@10=0.500 ndcg@10=0.500" in report
    assert 'row=1 case_id="answerable"' in report
    assert 'retrieved_chunk_ids=["a"]' in report
    assert 'row=2 case_id="miss"' in report
    assert 'retrieved_chunk_ids=["x"]' in report


def test_runner_excludes_incomplete_judgments_from_dependent_metrics(
    tmp_path, monkeypatch, capsys
):
    dataset_path = tmp_path / "incomplete.json"
    dataset_path.write_text(
        json.dumps(
            [
                _case(
                    question="Q1",
                    graded_relevance=[{"chunk_id": "chunk-1", "grade": 2}],
                )
            ]
        ),
        encoding="utf-8",
    )

    class FakeRetriever:
        def retrieve(self, course_id, question):
            return [
                SimpleNamespace(id="chunk-1"),
                SimpleNamespace(id="unjudged"),
            ]

    monkeypatch.setattr(run_eval, "get_retriever", lambda: FakeRetriever())

    run_eval.main(str(dataset_path))

    report = capsys.readouterr().out
    assert "precision@5=n/a recall@5=n/a ndcg@5=n/a" in report
    assert "precision@10=n/a recall@10=n/a ndcg@10=n/a" in report
    assert "relevance_complete" not in report


def test_runner_validation_error_includes_one_based_row_index(
    tmp_path, monkeypatch
):
    dataset_path = tmp_path / "invalid.json"
    dataset_path.write_text(
        json.dumps(
            [
                _case(),
                _case(answerability="invalid"),
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        run_eval,
        "get_retriever",
        lambda: pytest.fail("retriever must not be constructed for invalid data"),
    )

    with pytest.raises(ValueError, match="dataset row 2"):
        run_eval.main(str(dataset_path))


