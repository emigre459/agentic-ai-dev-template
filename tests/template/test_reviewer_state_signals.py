"""Tests for parsing ``completion_signals`` out of the reviewer adapter config."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

_SCRIPT = (
    Path(__file__).resolve().parents[2]
    / ".agents"
    / "skills"
    / "resolve-pr-concerns"
    / "scripts"
    / "reviewer_state.py"
)


def _load_module() -> ModuleType:
    """Load the standalone reviewer_state script as a module."""
    spec = importlib.util.spec_from_file_location("reviewer_state", _SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["reviewer_state"] = module
    spec.loader.exec_module(module)
    return module


reviewer_state = _load_module()
load_reviewer = reviewer_state.load_reviewer


def _valid_entry() -> dict[str, Any]:
    return json.loads(reviewer_state.DEFAULT_CONFIG_PATH.read_text())["reviewers"][
        "bugbot"
    ]


def _write(tmp_path: Path, config: Any) -> Path:
    path = tmp_path / "pr-reviewer.json"
    path.write_text(config if isinstance(config, str) else json.dumps(config))
    return path


def _config_with(**entry_overrides: Any) -> dict[str, Any]:
    entry = _valid_entry()
    entry.update(entry_overrides)
    return {"active": "x", "reviewers": {"x": entry}}


def _signals(tmp_path: Path, **entry_overrides: Any) -> Any:
    config = _config_with(**entry_overrides)
    return load_reviewer(_write(tmp_path, config)).completion_signals


def test_absent_field_gives_default_check_and_review(tmp_path: Path) -> None:
    adapter = load_reviewer(_write(tmp_path, _config_with()))
    sig = adapter.completion_signals
    assert sig.check.name == adapter.check_name
    assert sig.check.sources == frozenset({"check_run"})
    assert sig.check.not_reviewed_pattern.search("Review skipped")
    assert sig.review is True


def test_empty_list_turns_signals_off(tmp_path: Path) -> None:
    assert _signals(tmp_path, completion_signals=[]) == reviewer_state.NO_SIGNALS


def test_explicit_list_is_taken_as_is(tmp_path: Path) -> None:
    sig = _signals(tmp_path, completion_signals=[{"type": "review"}])
    assert sig.check is None
    assert sig.review is True


def test_status_source_requires_not_reviewed_pattern(tmp_path: Path) -> None:
    entry = [{"type": "check", "sources": ["status"]}]
    with pytest.raises(ValueError, match="completion_signals"):
        _signals(tmp_path, completion_signals=entry)


@pytest.mark.parametrize(
    "value",
    [
        "review",
        [{"type": "bogus"}],
        [{"type": "check", "extra": 1}],
        [{"type": "check", "sources": []}],
        [{"type": "check", "sources": ["bogus"]}],
        [{"type": "check", "not_reviewed_pattern": "("}],
        [{"type": "review"}, {"type": "review"}],
    ],
)
def test_invalid_entries_fail_loudly(tmp_path: Path, value: Any) -> None:
    with pytest.raises(ValueError, match=r"reviewers\.x\.completion_signals"):
        _signals(tmp_path, completion_signals=value)


def test_shipped_coderabbit_declares_check_and_review() -> None:
    sig = load_reviewer(key="coderabbit").completion_signals
    assert sig.check.name == "CodeRabbit"
    assert sig.check.sources == frozenset({"check_run"})
    assert sig.check.not_reviewed_pattern.pattern == reviewer_state.DEFAULT_NOT_REVIEWED
    assert sig.review is True


def test_shipped_bugbot_uses_the_default() -> None:
    adapter = load_reviewer(key="bugbot")
    assert adapter.completion_signals.check.name == adapter.check_name
    assert adapter.completion_signals.review is True
