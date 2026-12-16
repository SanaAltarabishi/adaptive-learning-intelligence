import difflib
import math
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Sequence

BANNED_OPTION_PATTERNS = [
    "all of the above", "none of the above", "both a and b", "all of these",
    "كل ما سبق", "جميع ما سبق", "لا شيء مما سبق", "جميع الاجابات", "كل الاجابات",
]
_LETTERS = ("A", "B", "C", "D")
_POS_RE = re.compile(
    r"(?i:option|choice|answer)\s*\(?([A-D])\)?\s*(?i:is|was)\s*(?i:the\s*)?(?i:correct|right)"
)
_POS2_RE = re.compile(r"(?i:correct (?:answer|option|choice) is)\s*\(?([A-D])\b")


def normalize_for_match(text: str) -> str:
    """Casefold, strip diacritics and punctuation; used for quote grounding and dedup keys."""
    t = unicodedata.normalize("NFKC", text).casefold()
    t = "".join(ch for ch in unicodedata.normalize("NFD", t) if unicodedata.category(ch) != "Mn")
    t = re.sub(r"[\W_]+", " ", t)
    return " ".join(t.split())


def quote_in_source(quote: str, source: str, min_chars: int = 20) -> bool:
    """Deterministic grounding: the evidence quote must appear verbatim in the source."""
    nq = normalize_for_match(quote)
    return len(nq) >= min_chars and nq in normalize_for_match(source)


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def max_pairwise_similarity(vectors: Sequence[Sequence[float]]) -> float:
    best = 0.0
    for i in range(len(vectors)):
        for j in range(i + 1, len(vectors)):
            best = max(best, cosine(vectors[i], vectors[j]))
    return best


def is_duplicate(vec: Sequence[float], existing: Sequence[Sequence[float]], max_sim: float) -> bool:
    return any(cosine(vec, e) >= max_sim for e in existing)


def remap_letters(text: str, mapping: dict[str, str]) -> str:
    """After shuffling options, rewrite option-letter references in an explanation."""
    if not text:
        return text

    def _sub(match: re.Match[str]) -> str:
        letter = match.group(2).upper()
        return match.group(1) + mapping.get(letter, letter)

    text = re.sub(
        r"\b((?i:correct (?:answer|option|choice) is|answer is|option is|choice is)\s*\(?)([A-D])\b",
        _sub,
        text,
    )
    return re.sub(r"\b((?i:option|choice|answer)\s*\(?)([A-D])\b", _sub, text)


def validate_explanation(explanation: str, correct_index: int) -> list[str]:
    """Notebook Layer 6: ensure explanation does not name a different option letter as correct."""
    if not explanation or not 0 <= correct_index < len(_LETTERS):
        return []
    key = _LETTERS[correct_index]
    reasons: list[str] = []
    for rx in (_POS_RE, _POS2_RE):
        for match in rx.finditer(explanation):
            if match.group(1).upper() != key:
                reasons.append("explanation_contradicts_key")
                return reasons
    if re.search(rf"(?i:option|choice)\s*\(?{key}\)?\s*(?i:is|was)\s*(?i:incorrect|wrong)", explanation):
        reasons.append("explanation_calls_key_wrong")
    return reasons


def check_shape(stem: str, options: Sequence[str], correct_index: int) -> list[str]:
    reasons: list[str] = []
    if not 0 <= correct_index < len(options):
        return ["correct_index_out_of_range"]
    norm = [normalize_for_match(o) for o in options]
    if len(set(norm)) != len(norm) or any(not n for n in norm):
        reasons.append("duplicate_or_empty_options")
    if len(stem) > 600 or any(len(o) > 300 for o in options):
        reasons.append("too_long")
    for n in norm:
        if any(normalize_for_match(p) in n for p in BANNED_OPTION_PATTERNS):
            reasons.append("banned_option_phrase")
            break
    if "```" not in stem:
        for i in range(len(norm)):
            for j in range(i + 1, len(norm)):
                if len(norm[i]) > 8 and len(norm[j]) > 8:
                    if difflib.SequenceMatcher(None, norm[i], norm[j]).ratio() > 0.92:
                        reasons.append("near_duplicate_options")
                        break
    correct = norm[correct_index]
    if correct and len(correct) >= 12 and correct in normalize_for_match(stem):
        reasons.append("answer_leaked_in_stem")
    return reasons


@dataclass
class Verdict:
    ok: bool
    reasons: list[str] = field(default_factory=list)
    checks: dict[str, bool] = field(default_factory=dict)
    scores: dict[str, float] = field(default_factory=dict)


def evaluate_candidate(
    *, stem: str, options: Sequence[str], correct_index: int, solver_index: int | None,
    stem_vec: Sequence[float], option_vecs: Sequence[Sequence[float]],
    existing_stem_vecs: Sequence[Sequence[float]], dup_similarity: float,
    option_max_similarity: float, evidence_quote: str | None = None,
    source_text: str | None = None, quote_min_chars: int = 20,
) -> Verdict:
    """Automatic publication gate. Every check must pass; nothing here calls an LLM.

    Grounding is proven by the solver, which sees only the source text. A verbatim quote check
    runs only when the caller passes `source_text` (small models paraphrase quotes, so the
    pipeline does not)."""
    shape = check_shape(stem, options, correct_index)
    solved = solver_index is not None and solver_index == correct_index
    max_duplicate_similarity = max(
        (cosine(stem_vec, existing_vec) for existing_vec in existing_stem_vecs),
        default=0.0,
    )
    max_option_similarity = max(
        (
            cosine(option_vecs[i], option_vecs[j])
            for i in range(len(option_vecs))
            for j in range(i + 1, len(option_vecs))
        ),
        default=0.0,
    )
    distinct = max_pairwise_similarity(option_vecs) < option_max_similarity
    unique = not is_duplicate(stem_vec, existing_stem_vecs, dup_similarity)
    # Without a source text, "grounded" is what the solver proved: it saw only the source.
    grounded = (
        quote_in_source(evidence_quote or "", source_text, quote_min_chars)
        if source_text is not None else solved
    )
    checks = {"shape": not shape, "grounded": grounded, "solver_agrees": solved,
              "options_distinct": distinct, "not_duplicate": unique}
    reasons = list(shape)
    reasons += [
        name for name, ok in checks.items()
        if not ok and name != "shape" and not (name == "grounded" and source_text is None)
    ]
    return Verdict(
        all(checks.values()),
        reasons,
        checks,
        {
            "max_duplicate_similarity": max_duplicate_similarity,
            "max_option_similarity": max_option_similarity,
        },
    )
