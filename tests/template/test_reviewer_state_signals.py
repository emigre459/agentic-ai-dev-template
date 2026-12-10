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


# --- check_events -----------------------------------------------------------

CheckEvent = reviewer_state.CheckEvent
check_events = reviewer_state.check_events


def _run(
    status: str = "COMPLETED",
    conclusion: str | None = "SUCCESS",
    title: str | None = "Finished",
    started: str | None = "2026-01-01T00:00:00Z",
    completed: str | None = "2026-01-01T00:05:00Z",
    name: str = "CodeRabbit",
) -> dict[str, Any]:
    return {
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "startedAt": started,
        "completedAt": completed,
        "title": title,
    }


def _commit(
    oid: str,
    runs: Any = (),
    contexts: Any = (),
    slug: str = "coderabbitai",
) -> dict[str, Any]:
    return {
        "oid": oid,
        "checkSuites": {
            "nodes": [{"app": {"slug": slug}, "checkRuns": {"nodes": list(runs)}}]
        },
        "status": {"contexts": list(contexts)} if contexts else None,
    }


def _context(
    state: str, description: str = "", login: str = "coderabbitai[bot]"
) -> dict[str, Any]:
    return {
        "context": "CodeRabbit",
        "state": state,
        "description": description,
        "createdAt": "2026-01-02T00:00:00Z",
        "creator": {"login": login},
    }


def _status_adapter() -> Any:
    adapter = load_reviewer(key="coderabbit")
    check = adapter.completion_signals.check._replace(
        sources=frozenset({"check_run", "status"})
    )
    return adapter._replace(
        completion_signals=adapter.completion_signals._replace(check=check)
    )


def _outcomes(commit: dict[str, Any], adapter: Any = None) -> list[str]:
    adapter = adapter or load_reviewer(key="coderabbit")
    return [e.outcome for e in check_events([commit], adapter)]


def test_finished_run_anchors_on_started_at() -> None:
    events = check_events([_commit("abc", [_run()])], load_reviewer(key="coderabbit"))
    assert events == [
        CheckEvent(
            "abc",
            "check_run",
            "2026-01-01T00:00:00Z",
            "2026-01-01T00:05:00Z",
            "finished",
        )
    ]


@pytest.mark.parametrize(
    ("conclusion", "outcome"),
    [
        ("FAILURE", "failed"),
        ("TIMED_OUT", "failed"),
        ("SKIPPED", "not_reviewed"),
        ("CANCELLED", "not_reviewed"),
        ("STALE", "not_reviewed"),
        ("NEUTRAL", "ignored"),
    ],
)
def test_conclusions_map_to_outcomes(conclusion: str, outcome: str) -> None:
    assert _outcomes(_commit("a", [_run(conclusion=conclusion)])) == [outcome]


@pytest.mark.parametrize("status", ["IN_PROGRESS", "QUEUED"])
def test_unfinished_runs_are_running(status: str) -> None:
    run = _run(status=status, conclusion=None, completed=None)
    assert _outcomes(_commit("a", [run])) == ["running"]


def test_success_with_skip_title_is_not_reviewed() -> None:
    run = _run(title="Review skipped: draft")
    assert _outcomes(_commit("a", [run])) == ["not_reviewed"]


def test_other_app_or_check_name_is_ignored() -> None:
    assert _outcomes(_commit("a", [_run()], slug="github-actions")) == []
    assert _outcomes(_commit("a", [_run(name="lint")])) == []


def test_anchor_falls_back_to_completed_at_and_needs_one() -> None:
    (event,) = check_events(
        [_commit("a", [_run(started=None)])], load_reviewer(key="coderabbit")
    )
    assert event.anchor == "2026-01-01T00:05:00Z"
    assert _outcomes(_commit("a", [_run(started=None, completed=None)])) == []


def test_statuses_ignored_unless_opted_in() -> None:
    commit = _commit("a", contexts=[_context("SUCCESS", "Review completed")])
    assert _outcomes(commit) == []


@pytest.mark.parametrize(
    ("state", "description", "outcome"),
    [
        ("SUCCESS", "Review rate limited", "not_reviewed"),
        ("SUCCESS", "Review completed", "finished"),
        ("PENDING", "Reviewing", "running"),
        ("ERROR", "", "failed"),
        ("FAILURE", "", "failed"),
    ],
)
def test_status_states_map_to_outcomes(
    state: str, description: str, outcome: str
) -> None:
    commit = _commit("a", contexts=[_context(state, description)])
    (event,) = check_events([commit], _status_adapter())
    assert (event.source, event.anchor, event.outcome) == (
        "status",
        "2026-01-02T00:00:00Z",
        outcome,
    )


def test_status_from_other_creator_is_ignored() -> None:
    commit = _commit("a", contexts=[_context("SUCCESS", login="someone")])
    assert _outcomes(commit, _status_adapter()) == []


def test_signals_off_yield_no_events() -> None:
    adapter = load_reviewer(key="coderabbit")._replace(
        completion_signals=reviewer_state.NO_SIGNALS
    )
    assert check_events([_commit("a", [_run()])], adapter) == []


def test_duplicate_commit_nodes_give_one_event() -> None:
    commit = _commit("a", [_run()])
    assert len(check_events([commit, commit], load_reviewer(key="coderabbit"))) == 1


def test_null_collections_are_empty() -> None:
    commit: dict[str, Any] = {"oid": "a", "checkSuites": None, "status": None}
    assert check_events([commit], _status_adapter()) == []
    commit = {"oid": "a", "checkSuites": {"nodes": None}, "status": {"contexts": None}}
    assert check_events([commit], _status_adapter()) == []
