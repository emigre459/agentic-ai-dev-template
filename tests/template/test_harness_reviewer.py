"""The harness reviewer's loader seam: a local-only adapter kind.

The scripts are loaded by path (they live outside any package).
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_SCRIPTS = _ROOT / ".agents" / "skills" / "resolve-pr-concerns" / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


reviewer_state = _load("reviewer_state")
human_review = _load("human_review")


def _write(tmp_path: Path, reviewers: dict[str, Any]) -> Path:
    path = tmp_path / "pr-reviewer.json"
    path.write_text(json.dumps({"active": "h", "reviewers": reviewers}))
    return path


def load(tmp_path: Path, entry: dict[str, Any]) -> Any:
    return reviewer_state.load_reviewer(_write(tmp_path, {"h": entry}))


def test_a_local_adapter_loads(tmp_path: Path) -> None:
    a = load(
        tmp_path, {"kind": "local", "display_name": "Harness reviewer", "notes": None}
    )
    assert a.kind == "local" and a.key == "h"
    assert a.display_name == "Harness reviewer"
    assert a.bot_logins == frozenset() and a.final_review_comment is None
    assert a.local_review is None and a.local_preflight is None
    assert a.check_name == "" and a.trigger_comment == ""


@pytest.mark.parametrize(
    "key",
    [
        "check_name",
        "trigger_comment",
        "bot_logins",
        "local_review",
        "final_review_comment",
    ],
)
def test_a_bot_key_on_a_local_adapter_is_rejected(tmp_path: Path, key: str) -> None:
    with pytest.raises(ValueError, match=key):
        load(tmp_path, {"kind": "local", "display_name": "H", key: "x"})


def test_a_local_adapter_needs_a_display_name(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="display_name"):
        load(tmp_path, {"kind": "local"})


def test_a_local_adapter_validates_notes(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="notes"):
        load(tmp_path, {"kind": "local", "display_name": "H", "notes": "/abs"})


def test_an_unknown_kind_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="kind"):
        load(tmp_path, {"kind": "remote", "display_name": "H"})


def test_shipped_bot_adapters_still_load_as_pr() -> None:
    assert reviewer_state.load_reviewer(key="coderabbit").kind == "pr"


def test_bot_logins_tolerate_a_local_adapter(tmp_path: Path) -> None:
    shipped = json.loads((_ROOT / ".github" / "pr-reviewer.json").read_text())
    bot = shipped["reviewers"]["bugbot"]
    path = _write(
        tmp_path,
        {"h": {"kind": "local", "display_name": "H", "notes": None}, "bugbot": bot},
    )
    assert human_review.load_bot_logins(path) == frozenset(bot["bot_logins"])
