import random

from app.ai.content.code_verifier import check_pedagogical_fit, verify_code_answer
from app.ai.content.question_pipeline import extract_json, shuffle_options
from app.ai.content.validators import validate_explanation
from app.ai.rag.models import RetrievedChunk
from app.ai.rag.retrieval.relevance import (
    answer_has_evidence_overlap,
    assess_evidence,
    contextualize_query,
)


def test_code_verifier_executes_python_and_catches_wrong_key():
    stem = "What is the output?\n```python\nx = 7\ny = 2\nprint(x // y)\n```"
    opts = ["3.5", "3", "4", "1"]
    assert verify_code_answer(stem, opts, 1) == (True, [])
    ok, reasons = verify_code_answer(stem, opts, 0)
    assert ok is False and "code_answer_mismatch" in reasons

    unsafe = "What is the output?\n```python\nimport os\nprint(os.getcwd())\n```"
    ok, reasons = verify_code_answer(unsafe, ["a", "b", "c", "d"], 0)
    assert ok is False and any("unsafe_import" in r for r in reasons)

    non_code = "What is photosynthesis?"
    assert verify_code_answer(non_code, ["A", "B", "C", "D"], 0) == (None, [])


def test_pedagogical_complexity_budget_respects_difficulty():
    long_code = "What prints?\n```python\n" + "\n".join(f"x{i}={i}" for i in range(12)) + "\nprint(x0)\n```"
    assert "code_too_long_for_difficulty" in check_pedagogical_fit(long_code, 0.3)
    assert check_pedagogical_fit(long_code, 0.7) == []


def test_shuffle_remaps_explanation_letters_and_validates_consistency():
    opts = ["Alpha", "Beta", "Gamma", "Delta"]
    expl = "The correct answer is B because Beta is true."
    new_opts, new_idx, new_expl = shuffle_options(opts, 1, random.Random(4), expl)
    assert new_opts[new_idx] == "Beta"
    assert f"correct answer is {'ABCD'[new_idx]}" in new_expl
    assert validate_explanation(new_expl, new_idx) == []
    assert validate_explanation("Option A is correct.", 2) == ["explanation_contradicts_key"]


def test_extract_json_handles_fenced_and_prose_output():
    assert extract_json('Here it is:\n```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json("invalid") is None


def test_relevance_gate_and_followup_contextualization():
    chunk = RetrievedChunk(
        "c1", "d1",
        "Python dictionaries store key-value pairs inside curly braces {}.",
        "text", ["Data Structures", "Dictionaries"], 1, 0.03,
        cross_encoder_score=0.8,
    )
    ok, cov = assess_evidence("How do dictionaries store key value pairs?", [chunk])
    assert ok and cov >= 0.5

    ok_off, _ = assess_evidence("Explain quantum entanglement qubits", [chunk])
    assert not ok_off

    low_ce = RetrievedChunk(
        "c2", "d1", "Dictionaries store key value pairs.", "text", [], 1, 0.03,
        cross_encoder_score=-5.0,
    )
    assert not assess_evidence("dictionaries", [low_ce], min_rerank_score=-2.0)[0]

    q = contextualize_query(
        "Give me another example",
        [{"role": "user", "content": "What is a Python dictionary?"}],
        stage_name="Dictionaries",
    )
    assert "dictionary" in q.lower() and "another example" in q.lower()
    assert answer_has_evidence_overlap("Dictionaries map keys to values.", [chunk])
    assert not answer_has_evidence_overlap("Football players kick the ball.", [chunk])
