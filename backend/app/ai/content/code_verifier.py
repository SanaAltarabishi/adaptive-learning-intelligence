"""Deterministic Python code verification (Notebook Layer 4) and AST pedagogical
complexity/concept fit checks (Notebook Layer 9).

Runs ONLY when a question contains a Python code block and asks for output/result.
Non-code or non-Python questions return (None, []) so the domain-agnostic pipeline
handles all subjects cleanly."""
import ast
import os
import re
import subprocess
import sys
import tempfile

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
