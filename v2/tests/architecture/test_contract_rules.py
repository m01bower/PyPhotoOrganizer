"""Architecture checks that fail the build when a contract rule is broken (Spec 5).

- Every public function in core/<module>/service.py is a @contract with a
  docstring, takes ctx: RequestContext first, and uses an approved verb.
- Each module's stand-in has exactly the same functions and parameters.
- Engine modules import other modules only through core.<module>.service.
- The engine never imports screen or web code; the web layer (api/) imports
  only core.<module>.service and core.contracts, never the database.
- The word "mark" is not used in contract function names (Spec 4).
"""
from __future__ import annotations

import ast
import importlib
import inspect
from pathlib import Path

import pytest

from core.shared.runtime import contract_functions

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "core"
SHARED_PACKAGES = {"contracts", "db", "shared"}
MODULES = sorted(p.name for p in CORE.iterdir() if (p / "service.py").exists())

VERBS = ("get_", "list_", "find_", "set_", "add_", "remove_", "create_", "update_", "delete_", "toggle_",
         "start_", "preview_",
         # added in phase 1, see docs/PHASE1_DECISIONS.md D-28
         "undo_", "approve_", "reject_", "cancel_", "pause_", "resume_", "restore_", "check_",
         # engine-only functions, never published by C17 (CC-001)
         "run_")


def _service(module: str):
    return importlib.import_module(f"core.{module}.service")


def test_there_are_modules():
    assert MODULES, "no core/<module>/service.py found"


def test_fixed_module_list_matches_the_folders():
    """core.MODULES (CC-004 item 29) is what the web layer and the job runner use: it must name every module."""
    import core
    assert sorted(core.MODULES) == MODULES, "core.MODULES differs from the core/<module>/service.py folders"
    assert len(set(core.MODULES)) == len(core.MODULES)


@pytest.mark.parametrize("module", MODULES)
def test_public_functions_are_contracts(module):
    svc = _service(module)
    for name, fn in inspect.getmembers(svc, inspect.isfunction):
        if name.startswith("_") or fn.__module__ != svc.__name__:
            continue
        assert getattr(fn, "__contract__", False), f"{module}.{name} is public but not a @contract"


@pytest.mark.parametrize("module", MODULES)
def test_contract_shape(module):
    for name, fn in contract_functions(_service(module)).items():
        assert name.startswith(VERBS), f"{module}.{name}: name must start with an approved verb"
        assert "mark" not in name.split("_"), f"{module}.{name}: the word 'mark' is not used in contracts"
        assert (fn.__doc__ or "").strip(), f"{module}.{name} has no docstring"
        params = list(inspect.signature(fn).parameters.values())
        assert params and params[0].name == "ctx", f"{module}.{name}: ctx must be the first parameter"
        assert "RequestContext" in str(params[0].annotation), f"{module}.{name}: ctx must be a RequestContext"
        assert inspect.signature(fn).return_annotation is not inspect.Signature.empty, \
            f"{module}.{name} has no return type"


@pytest.mark.parametrize("module", MODULES)
def test_standin_matches_contract(module):
    svc = contract_functions(_service(module))
    if not (CORE / module / "standin.py").exists():
        pytest.fail(f"core/{module}/standin.py is missing")
    standin = importlib.import_module(f"core.{module}.standin")
    for name, fn in svc.items():
        other = getattr(standin, name, None)
        assert other is not None, f"{module} stand-in has no {name}"
        a = [(p.name, p.kind, p.default) for p in inspect.signature(inspect.unwrap(fn)).parameters.values()]
        b = [(p.name, p.kind, p.default) for p in inspect.signature(other).parameters.values()]
        assert a == b, f"{module}.{name}: stand-in parameters differ from the contract"


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            out.append(node.module)
    return out


def test_modules_use_each_other_only_through_service():
    problems = []
    for path in CORE.rglob("*.py"):
        own = path.relative_to(CORE).parts[0]
        for name in _imports(path):
            parts = name.split(".")
            if parts[0] in ("api", "ui", "desktop", "PySide6"):
                problems.append(f"{path.relative_to(ROOT)} imports screen or web code: {name}")
            if parts[0] != "core" or len(parts) < 2 or parts[1] in SHARED_PACKAGES or parts[1] == own:
                continue
            if own == "shared" and path.name in ("fakes.py",):
                continue
            if parts[2:3] != ["service"]:
                problems.append(f"{path.relative_to(ROOT)} reaches into another module: {name}")
    assert not problems, "\n".join(problems)


def test_web_layer_imports_only_services():
    api = ROOT / "api"
    if not api.exists():
        pytest.skip("api/ (C17) not started yet")
    problems = []
    for path in api.rglob("*.py"):
        for name in _imports(path):
            parts = name.split(".")
            if parts[0] == "sqlite3" or parts[:2] == ["core", "db"]:
                problems.append(f"{path.relative_to(ROOT)} touches the database: {name}")
            elif parts[0] == "core" and not (parts[1:2] == ["contracts"] or parts[2:3] == ["service"]
                                              or parts[1:3] == ["shared", "runtime"]):
                problems.append(f"{path.relative_to(ROOT)} imports engine internals: {name}")
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("module", MODULES)
def test_names_do_not_clash_with_python(module):
    import builtins
    import keyword
    for name in contract_functions(_service(module)):
        assert not keyword.iskeyword(name) and not hasattr(builtins, name), f"{module}.{name} clashes with Python"
