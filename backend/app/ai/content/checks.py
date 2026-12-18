"""checks (merged module).
- code_verifier: Deterministic Python code verification (Notebook Layer 4) and AST pedagogical
"""
import ast
import difflib
import math
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from collections import Counter
from dataclasses import (dataclass, field)
from typing import (Sequence)


# ==================== code_verifier ====================
SAFE_IMPORTS = frozenset({
    "math", "collections", "itertools", "functools", "string",
    "json", "operator", "decimal", "fractions",
})
BANNED_NAMES = frozenset({
    "open", "exec", "eval", "compile", "__import__", "input", "globals",
    "locals", "vars", "getattr", "setattr", "delattr", "breakpoint",
    "exit", "quit", "help", "memoryview", "dir",
})
ALLOWED_DUNDERS = frozenset({
    "__init__", "__str__", "__repr__", "__len__", "__eq__", "__name__",
    "__iter__", "__next__", "__getitem__", "__call__", "__add__", "__lt__",
    "__enter__", "__exit__", "__class__",
})
OUTPUT_Q_RE = re.compile(
    r"\b(output|prints?|printed|displayed?|result|evaluates?|returns?|value)\b", re.I
)
PYTHON_FENCE_RE = re.compile(r"```(?:python|py)\s*\n([\s\S]*?)```", re.I)

LINE_BUDGET = {0.3: 8, 0.5: 12, 0.7: 18}
NODE_BUDGET = {0.3: 80, 0.5: 150, 0.7: 260}
TEXT_BUDGET = {0.3: 320, 0.5: 480, 0.7: 600}


def _nrm(text: str) -> str:
    return " ".join(str(text).split())


def extract_python_code(stem: str) -> str:
    m = PYTHON_FENCE_RE.search(stem or "")
    return m.group(1).strip("\n") if m else ""


def code_is_safe(code: str) -> tuple[bool, str]:
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return False, f"code_syntax_error:{exc.msg}"
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] not in SAFE_IMPORTS:
                    return False, f"unsafe_import:{alias.name}"
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] not in SAFE_IMPORTS:
                return False, f"unsafe_import:{node.module}"
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            return False, f"banned_builtin:{node.id}"
        elif (
            isinstance(node, ast.Attribute)
            and node.attr.startswith("__")
            and node.attr not in ALLOWED_DUNDERS
        ):
            return False, f"banned_attribute:{node.attr}"
    return True, ""


def run_code_sandboxed(code: str, timeout: int = 5):
    def _limits() -> None:
        try:
            import resource
            resource.setrlimit(resource.RLIMIT_CPU, (4, 4))
            resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 * 1024, 768 * 1024 * 1024))
        except Exception:
            pass

    with tempfile.TemporaryDirectory() as tmp:
        try:
            proc = subprocess.run(
                [sys.executable, "-B", "-s", "-c", code],
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=tmp,
                env={"PATH": os.environ.get("PATH", ""), "PYTHONHASHSEED": "0"},
                preexec_fn=_limits if os.name == "posix" else None,
            )
            return proc, ""
        except subprocess.TimeoutExpired:
            return None, "code_timeout"
        except Exception as exc:
            return None, f"code_exec_error:{exc}"


def verify_code_answer(
    stem: str, options: list[str], correct_index: int
) -> tuple[bool | None, list[str]]:
    """Returns (verified_or_none, failure_reasons).
    None means this is not a verifiable Python code-output question."""
    code = extract_python_code(stem)
    if not code or not OUTPUT_Q_RE.search(stem):
        return None, []
    safe, why = code_is_safe(code)
    if not safe:
        return False, [why]
    proc, err = run_code_sandboxed(code)
    if proc is None:
        return False, [err]
    norm_opts = [_nrm(o) for o in options]
    if proc.returncode == 0:
        actual = _nrm(proc.stdout)
        matches = [i for i, opt in enumerate(norm_opts) if opt == actual]
    else:
        lines = [ln for ln in proc.stderr.strip().splitlines() if ln.strip()]
        exc_name = lines[-1].split(":")[0].strip() if lines else ""
        matches = [i for i, opt in enumerate(norm_opts) if opt.lower() == exc_name.lower()]
    if not matches:
        return False, ["code_output_matches_no_option"]
    if len(matches) > 1:
        return False, ["ambiguous_code_options"]
    if matches[0] != correct_index:
        return False, ["code_answer_mismatch"]
    return True, []


def check_pedagogical_fit(stem: str, difficulty: float) -> list[str]:
    """Layer 9 complexity budget check based on target difficulty tier (0.3/0.5/0.7)."""
    reasons: list[str] = []
    tier = min(LINE_BUDGET, key=lambda t: abs(t - difficulty))
    if len(stem) > TEXT_BUDGET[tier]:
        reasons.append("stem_too_complex_for_difficulty")
    code = extract_python_code(stem)
    if code:
        if len(code.strip().splitlines()) > LINE_BUDGET[tier]:
            reasons.append("code_too_long_for_difficulty")
        try:
            if sum(1 for _ in ast.walk(ast.parse(code))) > NODE_BUDGET[tier]:
                reasons.append("code_ast_too_complex_for_difficulty")
        except SyntaxError:
            reasons.append("code_syntax_error")
    return reasons


# ==================== validators ====================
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


def options_are_short(options: Sequence[str], max_len: int = 40) -> bool:
    """Numbers, identifiers and one-line code snippets: E5 gives them cosines near 1.0 even when
    they are clearly different answers (0.1 vs 0.30000000000000004), so embeddings say nothing."""
    return bool(options) and all(len(str(o).strip()) <= max_len for o in options)


def options_distinct(options: Sequence[str], option_vecs: Sequence[Sequence[float]],
                     threshold: float) -> bool:
    """Exact/near-identical options are already caught by check_shape (normalised equality and
    difflib). The embedding test only runs for PROSE options."""
    if options and options_are_short(options):
        return True
    return max_pairwise_similarity(option_vecs) < threshold


def is_duplicate(vec: Sequence[float], existing: Sequence[Sequence[float]], max_sim: float) -> bool:
    return any(cosine(vec, e) >= max_sim for e in existing)


# ---- duplicate detection that does not depend only on (compressed) E5 cosines ----
def _grams(text: str) -> Counter:
    t = normalize_for_match(text)
    words = t.split()
    g: Counter = Counter(words)
    g.update(f"{a} {b}" for a, b in zip(words, words[1:]))
    compact = t.replace(" ", "")
    g.update(compact[i:i + 4] for i in range(max(0, len(compact) - 3)))
    return g


def lexical_similarity(a: str, b: str) -> float:
    """Cosine over words + word bigrams + char 4-grams. Pure python, no model, no vectors:
    the fallback when embeddings are missing, and a second opinion next to E5 (whose cosines
    sit in a narrow 0.7-0.9 band even for unrelated sentences)."""
    ga, gb = _grams(a), _grams(b)
    if not ga or not gb:
        return 0.0
    dot = sum(v * gb.get(k, 0) for k, v in ga.items())
    na = math.sqrt(sum(v * v for v in ga.values()))
    nb = math.sqrt(sum(v * v for v in gb.values()))
    return dot / (na * nb) if na and nb else 0.0


def judge_duplicate(
    stem: str,
    stem_vec: Sequence[float] | None,
    known_stems: Sequence[str],
    known_vecs: Sequence[Sequence[float]],
    *,
    hi: float = 0.95,
    lo: float = 0.90,
    lex_with_vec: float = 0.55,
    lex_only: float = 0.85,
) -> tuple[bool, dict[str, float]]:
    """A stem is a duplicate when ANY of:
      - embedding cosine >= hi                      (near-identical meaning)
      - embedding cosine >= lo AND lexical >= lex_with_vec  (same words AND similar meaning)
      - lexical >= lex_only                         (almost the same text; also the no-vector path)
    Returns (is_duplicate, {"max_duplicate_similarity", "max_lexical_similarity"})."""
    best_emb = best_lex = 0.0
    dup = False
    for i, other in enumerate(known_stems):
        lex = lexical_similarity(stem, other)
        emb = 0.0
        if stem_vec and i < len(known_vecs) and known_vecs[i]:
            emb = cosine(stem_vec, known_vecs[i])
        best_emb, best_lex = max(best_emb, emb), max(best_lex, lex)
        if emb >= hi or (emb >= lo and lex >= lex_with_vec) or lex >= lex_only:
            dup = True
    return dup, {"max_duplicate_similarity": best_emb, "max_lexical_similarity": best_lex}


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
                    # short options (numbers/code) legitimately differ by one character
                    limit = 0.985 if options_are_short(options) else 0.92
                    if difflib.SequenceMatcher(None, norm[i], norm[j]).ratio() > limit:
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
    existing_stems: Sequence[str] | None = None, dup_low: float = 0.90,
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
    distinct = options_distinct(options, option_vecs, option_max_similarity)
    max_lexical = 0.0
    if existing_stems is not None:
        is_dup, dscores = judge_duplicate(
            stem, stem_vec, existing_stems, existing_stem_vecs,
            hi=dup_similarity, lo=dup_low)
        unique = not is_dup
        max_duplicate_similarity = dscores["max_duplicate_similarity"]
        max_lexical = dscores["max_lexical_similarity"]
    else:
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
            "max_lexical_similarity": max_lexical,
        },
    )



