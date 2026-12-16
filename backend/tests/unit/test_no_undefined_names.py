"""Static guard: a name used inside a function but never defined only fails when that code path
runs (here: the stage-map endpoint answered 500 for every course). This finds them without
running anything."""

import builtins
import symtable
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"


def _undefined(path: Path) -> list[tuple[str, str]]:
    top = symtable.symtable(path.read_text(encoding="utf-8"), str(path), "exec")
    module_names = {s.get_name() for s in top.get_symbols()
                    if s.is_assigned() or s.is_imported() or s.is_namespace()}
    found: list[tuple[str, str]] = []

    def walk(table) -> None:
        for sym in table.get_symbols():
            name = sym.get_name()
            if (table.get_type() == "function" and sym.is_global() and sym.is_referenced()
                    and name not in module_names and not hasattr(builtins, name)):
                found.append((table.get_name(), name))
        for child in table.get_children():
            walk(child)

    walk(top)
    return found


def test_no_function_uses_an_undefined_name():
    problems = {str(p.relative_to(APP)): bad for p in APP.rglob("*.py") if (bad := _undefined(p))}
    assert problems == {}
