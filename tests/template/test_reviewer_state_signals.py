"""Tests for the reviewer's completion signals (#156).

Covers parsing ``completion_signals`` from the adapter config, normalizing check
runs and statuses into ``CheckEvent``s, deciding a request's window from them
(``signal_outcome`` and the ambiguity guard), and wiring that into
``final_review_outcome`` and ``finished_windows``.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Sequence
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
        [{"type": "check", "auto_skip_pattern": "("}],
        [{"type": "check", "auto_skip_pattern": ""}],
        [{"type": "check", "auto_skip_pattern": 1}],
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
    assert sig.check.auto_skip_pattern.pattern == "(?i)automatic reviews are disabled"
    assert sig.review is True


def test_shipped_bugbot_uses_the_default() -> None:
    adapter = load_reviewer(key="bugbot")
    assert adapter.completion_signals.check.name == adapter.check_name
    assert adapter.completion_signals.check.auto_skip_pattern is None
    assert adapter.completion_signals.review is True


#: CodeRabbit's check title when it skips the review a push or a PR opening would
#: have started, because the repo turned automatic reviews off (#159).
_AUTO_SKIP_TITLE = "Review skipped: automatic reviews are disabled"


def test_auto_skip_pattern_defaults_to_none(tmp_path: Path) -> None:
    """No vendor default: the default check and a bare check entry carry none."""
    assert _signals(tmp_path).check.auto_skip_pattern is None
    bare = _signals(tmp_path, completion_signals=[{"type": "check"}])
    assert bare.check.auto_skip_pattern is None
    null = [{"type": "check", "auto_skip_pattern": None}]
    assert _signals(tmp_path, completion_signals=null).check.auto_skip_pattern is None


def test_auto_skip_pattern_is_compiled(tmp_path: Path) -> None:
    entry = [
        {"type": "check", "auto_skip_pattern": "(?i)automatic reviews are disabled"}
    ]
    sig = _signals(tmp_path, completion_signals=entry)
    assert sig.check.auto_skip_pattern.search(_AUTO_SKIP_TITLE)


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


def _with_auto_skip(adapter: Any, pattern: re.Pattern[str] | None) -> Any:
    check = adapter.completion_signals.check._replace(auto_skip_pattern=pattern)
    return adapter._replace(
        completion_signals=adapter.completion_signals._replace(check=check)
    )


def _marks(commit: dict[str, Any], adapter: Any = None) -> list[tuple[str, bool]]:
    adapter = adapter or load_reviewer(key="coderabbit")
    return [(e.outcome, e.auto_skip) for e in check_events([commit], adapter)]


@pytest.mark.parametrize(
    "run",
    [
        _run(conclusion="SKIPPED", title=_AUTO_SKIP_TITLE),
        _run(title=_AUTO_SKIP_TITLE),  # a success whose title says it skipped
    ],
)
def test_a_skipped_run_with_the_auto_skip_title_is_marked(run: dict[str, Any]) -> None:
    assert _marks(_commit("a", [run])) == [("not_reviewed", True)]


def test_a_skip_with_another_title_is_not_marked() -> None:
    run = _run(conclusion="SKIPPED", title="Review skipped: draft")
    assert _marks(_commit("a", [run])) == [("not_reviewed", False)]


def test_a_finished_run_matching_the_pattern_is_not_marked() -> None:
    """Only a skip can be an auto-skip: a pattern too broad never hides a review."""
    adapter = _with_auto_skip(load_reviewer(key="coderabbit"), re.compile("Finished"))
    assert _marks(_commit("a", [_run()]), adapter) == [("finished", False)]


def test_a_status_with_the_auto_skip_description_is_marked() -> None:
    commit = _commit("a", contexts=[_context("SUCCESS", _AUTO_SKIP_TITLE)])
    assert _marks(commit, _status_adapter()) == [("not_reviewed", True)]


def test_no_pattern_marks_nothing() -> None:
    adapter = _with_auto_skip(load_reviewer(key="coderabbit"), None)
    run = _run(conclusion="SKIPPED", title=_AUTO_SKIP_TITLE)
    assert _marks(_commit("a", [run]), adapter) == [("not_reviewed", False)]


# --- signal_outcome: which request a signal answers, and how it decides ------

CODERABBIT = load_reviewer(key="coderabbit")
OFF = CODERABBIT._replace(completion_signals=reviewer_state.NO_SIGNALS)
SignalResult = reviewer_state.SignalResult

# CodeRabbit's command-reply shapes, as in test_reviewer_state.py.
_REPLY = "<!-- This is an auto-generated reply by CodeRabbit -->\n"
_FULL_DONE = (
    _REPLY + "<details>\n<summary>✅ Action performed</summary>\n\n"
    "Full review finished.\n\n</details>"
)
_FULL_FAILED = (
    _REPLY + "<details>\n<summary>❌ Action failed</summary>\n\n"
    "Review failed.\n\n</details>"
)
_NOT_COMPLETED = _REPLY + (
    "<details>\n<summary>⚠️ Action not completed</summary>\n\n"
    "Deferred architecture/priority summary could not be published.\n\n</details>"
)
_IN_PROGRESS = _REPLY + "Full review triggered."
_RATE_LIMITED_FULL = _REPLY + (
    "<details>\n<summary>⚠️ Action not completed</summary>\n\nReview rate limited.\n\n"
    "---\n\nYour included review limit is currently reached under our Fair Usage "
    "Limits Policy. This review may still proceed through usage-based billing if "
    "eligible. Your next included review will be available in 13 minutes.\n\n"
    "</details>"
)
# A findings review in the reviewer's newer layout: no verdict line the adapter's
# patterns know, only a marker comment and the findings.
_V2_FINDINGS = (
    "<!-- coderabbit-ai-generated:v1 -->\n\n## Actionable comments\n\n"
    "- Guard the empty list."
)

REQUEST = "2026-12-01T10:00:00Z"
ANCHOR = "2026-12-01T10:00:20Z"  # the request's own check starts seconds later
DONE = "2026-12-01T10:06:00Z"


def _comment(
    body: str,
    created: str,
    updated: str | None = None,
    login: str = "coderabbitai[bot]",
) -> dict[str, Any]:
    return {
        "body": body,
        "user": {"login": login},
        "created_at": created,
        "updated_at": updated or created,
    }


def _command(created: str, body: str = "@coderabbitai full review") -> dict[str, Any]:
    return _comment(body, created, login="a-human")


def _reply(body: str) -> dict[str, Any]:
    return _comment(body, "2026-12-01T10:00:08Z", DONE)


def _rabbit(
    body: str, submitted: str = "2026-12-01T10:05:00Z", state: str = "COMMENTED"
) -> dict[str, Any]:
    return {
        "body": body,
        "user": {"login": "coderabbitai[bot]"},
        "commit_id": "abc123",
        "submitted_at": submitted,
        "state": state,
    }


def _check(
    outcome: str = "finished", anchor: str = ANCHOR, completed: str | None = DONE
) -> Any:
    return CheckEvent("abc123", "check_run", anchor, completed, outcome)


def _final(
    comments: Sequence[dict[str, Any]],
    reviews: Sequence[dict[str, Any]] = (),
    checks: Sequence[Any] = (),
    adapter: Any = CODERABBIT,
) -> str:
    return str(
        reviewer_state.final_review_outcome(
            comments, list(reviews), adapter, checks=list(checks)
        )
    )


def test_request_starts_lists_both_kinds_sorted() -> None:
    comments = [
        _command("2026-12-01T10:05:00Z", "@coderabbitai review"),
        _command(REQUEST),
        _command("2026-12-01T10:07:00Z", "Next: `@coderabbitai full review`"),
        _comment(_IN_PROGRESS, "2026-12-01T10:00:08Z"),
    ]
    assert reviewer_state.request_starts(comments, CODERABBIT) == [
        REQUEST,
        "2026-12-01T10:05:00Z",
    ]


def test_no_signals_is_pending() -> None:
    assert reviewer_state.signal_outcome(REQUEST, None, [], [], CODERABBIT) == (
        SignalResult("pending", None)
    )


@pytest.mark.parametrize("outcome", ["running", "ignored"])
def test_a_review_finish_beats_an_undecided_check(outcome: str) -> None:
    review = _rabbit(_V2_FINDINGS)
    result = reviewer_state.signal_outcome(
        REQUEST, None, [review], [_check(outcome)], CODERABBIT
    )
    assert result == SignalResult("finished", review["submitted_at"])


# An auto-review on a later push, long after the request's own check said no.
_LATER_REVIEW = _rabbit(
    "**Actionable comments posted: 2**", submitted="2026-12-01T11:30:00Z"
)


@pytest.mark.parametrize("outcome", ["not_reviewed", "failed"])
def test_a_check_that_did_not_review_closes_the_window_to_later_reviews(
    outcome: str,
) -> None:
    comments = [_command(REQUEST)]
    assert _final(comments, [_LATER_REVIEW], [_check(outcome)]) == "failed"
    windows = reviewer_state.finished_windows(
        comments, CODERABBIT, reviews=[_LATER_REVIEW], checks=[_check(outcome)]
    )
    assert windows == []


def test_a_neutral_check_also_closes_the_window_to_later_reviews() -> None:
    """A rate-limited run ends neutral and decides nothing.

    A review after it is still another run's (an auto-review on a push), so the
    request stays pending rather than finishing from it.
    """
    comments = [_command(REQUEST)]
    assert _final(comments, [_LATER_REVIEW], [_check("ignored")]) == "pending"
    windows = reviewer_state.finished_windows(
        comments, CODERABBIT, reviews=[_LATER_REVIEW], checks=[_check("ignored")]
    )
    assert windows == []


def test_a_review_before_a_skipped_check_completes_still_finishes() -> None:
    review = _rabbit(_V2_FINDINGS, submitted="2026-12-01T10:05:00Z")
    result = reviewer_state.signal_outcome(
        REQUEST, None, [review], [_check("not_reviewed")], CODERABBIT
    )
    assert result == SignalResult("finished", review["submitted_at"])


def test_a_finished_check_reports_its_completion_time() -> None:
    result = reviewer_state.signal_outcome(REQUEST, None, [], [_check()], CODERABBIT)
    assert result == SignalResult("finished", DONE)


def test_a_check_completing_after_the_next_request_still_answers_its_own() -> None:
    """It started inside the window; when it ends doesn't move it to the next one."""
    late = _check(completed="2026-12-01T10:30:00Z")
    later_request = "2026-12-01T10:10:00Z"
    result = reviewer_state.signal_outcome(
        REQUEST, later_request, [], [late], CODERABBIT
    )
    assert result == SignalResult("finished", "2026-12-01T10:30:00Z")
    comments = [_command(REQUEST), _command(later_request)]
    assert _final(comments, checks=[late]) == "finished"


# Each case: (comments, reviews, checks, with signals, pre-#156 reply-only result).
_CASES: dict[str, tuple[list[Any], list[Any], list[Any], str, str]] = {
    "v2 findings review, no reply": (
        [_command(REQUEST)],
        [_rabbit(_V2_FINDINGS)],
        [],
        "finished",
        "pending",
    ),
    "finished check, no reply, no review": (
        [_command(REQUEST)],
        [],
        [_check()],
        "finished",
        "pending",
    ),
    "running check": (
        [_command(REQUEST)],
        [],
        [_check("running")],
        "pending",
        "pending",
    ),
    "not-reviewed check": (
        [_command(REQUEST)],
        [],
        [_check("not_reviewed")],
        "failed",
        "pending",
    ),
    "failed check": ([_command(REQUEST)], [], [_check("failed")], "failed", "pending"),
    "rate-limited (ignored) check": (
        [_command(REQUEST)],
        [],
        [_check("ignored")],
        "pending",
        "pending",
    ),
    "check anchored before the request": (
        [_command(REQUEST)],
        [],
        [_check(anchor="2026-12-01T09:59:00Z")],
        "pending",
        "pending",
    ),
    "check anchored after a later incremental trigger": (
        [_command(REQUEST), _command("2026-12-01T10:02:00Z", "@coderabbitai review")],
        [],
        [_check(anchor="2026-12-01T10:02:10Z")],
        "pending",
        "pending",
    ),
    "earliest check decides": (
        [_command(REQUEST)],
        [],
        [_check("finished", anchor="2026-12-01T10:03:00Z"), _check("not_reviewed")],
        "failed",
        "pending",
    ),
    "review holding only an HTML comment": (
        [_command(REQUEST)],
        [_rabbit("  <!-- x -->\n ")],
        [],
        "pending",
        "pending",
    ),
    "empty review": ([_command(REQUEST)], [_rabbit("")], [], "pending", "pending"),
    "dismissed review": (
        [_command(REQUEST)],
        [_rabbit(_V2_FINDINGS, state="DISMISSED")],
        [],
        "pending",
        "pending",
    ),
    "failed reply beats a finished check": (
        [_command(REQUEST), _reply(_FULL_FAILED)],
        [],
        [_check()],
        "failed",
        "failed",
    ),
    "done reply beats a failed check": (
        [_command(REQUEST), _reply(_FULL_DONE)],
        [],
        [_check("failed")],
        "finished",
        "finished",
    ),
    "in-progress reply hands over to the check": (
        [_command(REQUEST), _reply(_IN_PROGRESS)],
        [],
        [_check()],
        "finished",
        "pending",
    ),
    "not-completed reply with no summary hands over": (
        [_command(REQUEST), _reply(_NOT_COMPLETED)],
        [],
        [_check()],
        "finished",
        "pending",
    ),
    "rate-limit refusal ignores the check": (
        [_command(REQUEST), _reply(_RATE_LIMITED_FULL)],
        [_rabbit(_V2_FINDINGS)],
        [_check()],
        "pending",
        "pending",
    ),
}


@pytest.mark.parametrize("case", sorted(_CASES))
def test_final_review_from_signals(case: str) -> None:
    comments, reviews, checks, expected, _ = _CASES[case]
    assert _final(comments, reviews, checks) == expected


@pytest.mark.parametrize("case", sorted(_CASES))
def test_signals_off_give_the_reply_only_result(case: str) -> None:
    comments, reviews, checks, _, today = _CASES[case]
    assert _final(comments, reviews, checks, adapter=OFF) == today


# --- finished_windows: a signal finish opens a window ------------------------


def test_finished_windows_include_a_check_finish() -> None:
    windows = reviewer_state.finished_windows(
        [_command(REQUEST)], CODERABBIT, checks=[_check()]
    )
    assert (REQUEST, DONE) in windows


def test_finished_windows_include_a_review_finish() -> None:
    review = _rabbit(_V2_FINDINGS)
    windows = reviewer_state.finished_windows(
        [_command(REQUEST)], CODERABBIT, reviews=[review]
    )
    assert (REQUEST, review["submitted_at"]) in windows


def test_finished_windows_cap_a_signal_finish_at_the_next_request() -> None:
    later_request = "2026-12-01T10:03:00Z"
    comments = [_command(REQUEST), _command(later_request, "@coderabbitai review")]
    windows = reviewer_state.finished_windows(comments, CODERABBIT, checks=[_check()])
    assert (REQUEST, later_request) in windows


def test_finished_windows_keep_the_done_reply_window() -> None:
    comments = [_command(REQUEST), _reply(_FULL_DONE)]
    windows = reviewer_state.finished_windows(
        comments, CODERABBIT, checks=[_check(completed="2026-12-01T10:04:00Z")]
    )
    assert windows == [(REQUEST, DONE)]


def test_finished_windows_without_signals_are_reply_only() -> None:
    windows = reviewer_state.finished_windows(
        [_command(REQUEST)], OFF, reviews=[_rabbit(_V2_FINDINGS)], checks=[_check()]
    )
    assert windows == []


# --- Another command's review in the window: the signals don't decide ---------

_INCREMENTAL_DONE = _REPLY + (
    "<details>\n<summary>✅ Action performed</summary>\n\nReview finished.\n\n"
    "> Note: CodeRabbit is an incremental review system and does not re-review "
    "already reviewed commits.\n\n</details>"
)
_TRIGGER = "@coderabbitai review"


def _interleaved() -> list[dict[str, Any]]:
    """Return a trigger, then a full request 4 s later, both answering in its window."""
    return [
        _command(REQUEST, _TRIGGER),
        _command("2026-12-01T10:00:04Z"),
        _comment(_INCREMENTAL_DONE, "2026-12-01T10:00:08Z", "2026-12-01T10:03:00Z"),
        _comment(_IN_PROGRESS, "2026-12-01T10:00:12Z"),
    ]


def test_an_interleaved_incremental_reply_keeps_a_finished_check_pending() -> None:
    assert _final(_interleaved(), checks=[_check()]) == "pending"


def test_reposting_the_full_review_breaks_the_tie() -> None:
    retry = "2026-12-01T10:20:00Z"
    comments = [*_interleaved(), _command(retry)]
    own = _check(anchor="2026-12-01T10:20:15Z", completed="2026-12-01T10:26:00Z")
    assert _final(comments, checks=[_check(), own]) == "finished"


def test_an_unanswered_trigger_before_the_request_makes_it_ambiguous() -> None:
    comments = [_command(REQUEST, _TRIGGER), _command("2026-12-01T10:00:04Z")]
    assert _final(comments, checks=[_check()]) == "pending"


def test_a_dead_trigger_does_not_spiral_past_a_second_full_request() -> None:
    second = "2026-12-01T10:10:00Z"
    comments = [
        _command(REQUEST, _TRIGGER),
        _command("2026-12-01T10:01:00Z"),
        _command(second),
    ]
    own = _check(anchor="2026-12-01T10:10:20Z", completed="2026-12-01T10:16:00Z")
    assert _final(comments, checks=[own]) == "finished"


def test_an_answered_trigger_before_the_request_does_not_block_it() -> None:
    comments = [
        _command(REQUEST, _TRIGGER),
        _comment(_INCREMENTAL_DONE, "2026-12-01T10:00:08Z", "2026-12-01T10:03:00Z"),
        _command("2026-12-01T10:05:00Z"),
    ]
    own = _check(anchor="2026-12-01T10:05:20Z", completed="2026-12-01T10:12:00Z")
    assert _final(comments, checks=[own]) == "finished"


def test_a_trigger_answered_by_its_own_signal_does_not_block_the_request() -> None:
    comments = [_command(REQUEST, _TRIGGER), _command("2026-12-01T10:05:00Z")]
    trigger_check = _check(completed="2026-12-01T10:04:00Z")
    own = _check(anchor="2026-12-01T10:05:20Z", completed="2026-12-01T10:12:00Z")
    assert _final(comments, checks=[trigger_check, own]) == "finished"


@pytest.mark.parametrize(
    "comments",
    [
        pytest.param([_command(REQUEST), _reply(_RATE_LIMITED_FULL)], id="refused"),
        pytest.param([_command(REQUEST), _reply(_FULL_FAILED)], id="failed reply"),
        pytest.param(_interleaved()[1:], id="ambiguous"),
    ],
)
def test_finished_windows_skip_requests_the_signals_do_not_decide(
    comments: list[dict[str, Any]],
) -> None:
    start = comments[0]["created_at"]
    windows = reviewer_state.finished_windows(
        comments,
        CODERABBIT,
        reviews=[_rabbit(_V2_FINDINGS)],
        checks=[_check()],
    )
    assert not [w for w in windows if w[0] == start]


# --- incremental_review from signals -------------------------------------------


def _incremental(
    comments: Sequence[dict[str, Any]],
    reviews: Sequence[dict[str, Any]] = (),
    checks: Sequence[Any] = (),
    adapter: Any = CODERABBIT,
) -> Any:
    return reviewer_state.incremental_review(
        comments, adapter, reviews=list(reviews), checks=list(checks)
    )


def test_incremental_finishes_from_a_review() -> None:
    review = _rabbit(_V2_FINDINGS)
    result = _incremental([_command(REQUEST, _TRIGGER)], [review])
    assert result.outcome == "finished"
    assert result.replied_at == review["submitted_at"]


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        ("finished", "finished"),
        ("not_reviewed", "not_completed"),
        ("failed", "failed"),
    ],
)
def test_incremental_decides_from_a_check(outcome: str, expected: str) -> None:
    result = _incremental([_command(REQUEST, _TRIGGER)], checks=[_check(outcome)])
    assert result.outcome == expected
    assert result.replied_at == (DONE if expected == "finished" else None)


def test_incremental_reply_beats_a_failed_check() -> None:
    comments = [_command(REQUEST, _TRIGGER), _reply(_INCREMENTAL_DONE)]
    assert _incremental(comments, checks=[_check("failed")]).outcome == "finished"


def test_incremental_stays_pending_without_a_signal() -> None:
    assert _incremental([_command(REQUEST, _TRIGGER)]).outcome == "pending"
    assert _incremental([_command(REQUEST, _TRIGGER)], checks=[_check("running")]) == (
        reviewer_state.IncrementalReview("pending", REQUEST, None)
    )


def test_incremental_ignores_signals_when_they_are_off() -> None:
    result = _incremental(
        [_command(REQUEST, _TRIGGER)], [_rabbit(_V2_FINDINGS)], [_check()], OFF
    )
    assert result.outcome == "pending"


def test_incremental_is_not_tracked_for_an_adapter_without_patterns() -> None:
    bugbot = load_reviewer(key="bugbot")
    comments = [_comment("cursor review", REQUEST, login="a-human")]
    check = CheckEvent("abc123", "check_run", ANCHOR, DONE, "finished")
    result = reviewer_state.incremental_review(comments, bugbot, checks=[check])
    assert result.outcome == "not_tracked"


def test_incremental_is_pending_while_a_full_request_right_before_is_unanswered() -> (
    None
):
    comments = [_command(REQUEST), _command("2026-12-01T10:00:04Z", _TRIGGER)]
    result = _incremental(comments, [_rabbit(_V2_FINDINGS)], [_check()])
    assert result.outcome == "pending"


def test_incremental_ignores_a_check_on_another_head() -> None:
    result = reviewer_state.incremental_review(
        [_command(REQUEST, _TRIGGER)], CODERABBIT, head_sha="def456", checks=[_check()]
    )
    assert result.outcome == "pending"


def test_incremental_counts_a_check_on_the_head() -> None:
    result = reviewer_state.incremental_review(
        [_command(REQUEST, _TRIGGER)], CODERABBIT, head_sha="abc123", checks=[_check()]
    )
    assert result.outcome == "finished"


# A full review answered by a review on H1 (no reply), then a fix pushed as H2 and a
# trigger: the head filter must not hide the full review's answer from the guard.
H1 = "c1" * 20
H2 = "d2" * 20
_F_AT = "2026-12-01T10:00:00Z"
_T_AT = "2026-12-01T11:00:00Z"
_F_ANSWER = {**_rabbit(_V2_FINDINGS, submitted="2026-12-01T10:05:00Z"), "commit_id": H1}


def _trigger_on_h2(
    reviews: Sequence[dict[str, Any]] = (), checks: Sequence[Any] = ()
) -> Any:
    return reviewer_state.incremental_review(
        [_command(_F_AT), _command(_T_AT, _TRIGGER)],
        CODERABBIT,
        [_F_ANSWER, *reviews],
        H2,
        checks=list(checks),
    )


def _check_on_h2(outcome: str) -> Any:
    return CheckEvent(
        H2, "check_run", "2026-12-01T11:00:20Z", "2026-12-01T11:03:10Z", outcome
    )


def test_a_trigger_after_a_full_review_answered_on_an_older_head_finishes() -> None:
    own = {**_rabbit(_V2_FINDINGS, submitted="2026-12-01T11:03:00Z"), "commit_id": H2}
    result = _trigger_on_h2([own])
    assert result.outcome == "finished"
    assert result.replied_at == own["submitted_at"]


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [("failed", "failed"), ("not_reviewed", "not_completed")],
)
def test_a_trigger_after_a_full_review_on_an_older_head_reads_its_own_check(
    outcome: str, expected: str
) -> None:
    assert _trigger_on_h2(checks=[_check_on_h2(outcome)]).outcome == expected


# --- a review from an earlier run still in flight is not the next request's ------

_LATE_F = "2026-12-01T10:00:30Z"


def _check_on(
    sha: str, anchor: str, completed: str | None, outcome: str = "finished"
) -> Any:
    return CheckEvent(sha, "check_run", anchor, completed, outcome)


def _review_on(sha: str, submitted: str) -> dict[str, Any]:
    return {**_rabbit(_V2_FINDINGS, submitted=submitted), "commit_id": sha}


# F's own check, starting once the earlier run is done.
_F_OWN = _check_on(H1, "2026-12-01T10:01:20Z", "2026-12-01T10:06:00Z")


def test_a_trigger_review_landing_after_a_full_request_does_not_finish_it() -> None:
    """T at 10:00:00, F at 10:00:30: T's review (10:01:00) lands while T's check runs."""
    comments = [_command(REQUEST, _TRIGGER), _command(_LATE_F)]
    t_check = _check_on(H1, "2026-12-01T10:00:20Z", "2026-12-01T10:01:10Z")
    t_review = _review_on(H1, "2026-12-01T10:01:00Z")
    assert _final(comments, [t_review], [t_check]) == "pending"
    windows = reviewer_state.finished_windows(
        comments, CODERABBIT, reviews=[t_review], checks=[t_check, _F_OWN]
    )
    assert (_LATE_F, "2026-12-01T10:06:00Z") in windows
    assert _final(comments, [t_review], [t_check, _F_OWN]) == "finished"


def test_an_auto_review_started_before_a_full_request_does_not_finish_it() -> None:
    """A push at 10:00:00 starts an auto-review whose review lands after F."""
    comments = [_command("2026-12-01T09:00:00Z", _TRIGGER), _command(_LATE_F)]
    checks = [
        _check_on(H1, "2026-12-01T09:00:20Z", "2026-12-01T09:03:10Z"),
        _check_on(H2, "2026-12-01T10:00:05Z", "2026-12-01T10:01:10Z"),
    ]
    reviews = [
        _review_on(H1, "2026-12-01T09:03:00Z"),
        _review_on(H2, "2026-12-01T10:01:00Z"),
    ]
    assert _final(comments, reviews, checks) == "pending"
    own = _check_on(H2, "2026-12-01T10:01:20Z", "2026-12-01T10:06:00Z")
    windows = reviewer_state.finished_windows(
        comments, CODERABBIT, reviews=reviews, checks=[*checks, own]
    )
    assert (_LATE_F, "2026-12-01T10:06:00Z") in windows


@pytest.mark.parametrize(
    "earlier",
    [
        pytest.param([], id="no earlier check"),
        pytest.param(
            [_check_on(H1, "2026-12-01T09:00:20Z", "2026-12-01T09:03:10Z")],
            id="earlier check done before the review",
        ),
        pytest.param(
            [_check_on(H2, "2026-12-01T09:59:00Z", None, "running")],
            id="earlier check on another commit",
        ),
    ],
)
def test_a_review_with_no_earlier_run_in_flight_on_its_commit_still_counts(
    earlier: list[Any],
) -> None:
    review = _review_on(H1, "2026-12-01T10:05:00Z")
    result = reviewer_state.signal_outcome(REQUEST, None, [review], earlier, CODERABBIT)
    assert result == SignalResult("finished", review["submitted_at"])


def test_a_terminal_status_before_the_request_is_not_a_run_in_flight() -> None:
    """A status has no completion time; only a pending one is still running."""
    status = CheckEvent(H1, "status", "2026-12-01T09:00:30Z", None, "finished")
    review = _review_on(H1, "2026-12-01T10:05:00Z")
    result = reviewer_state.signal_outcome(
        REQUEST, None, [review], [status], CODERABBIT
    )
    assert result == SignalResult("finished", review["submitted_at"])


# --- a skip on the head does not shadow the run that reviewed it after ----------

# Observed downstream: marking a draft PR ready for review just as the full review
# was requested made the reviewer (auto-review off) post a check run on the head
# that ended `skipped` at once; the full review then ran as a second check run on
# the same head and submitted its review before that run completed.
_SKIP_REQUEST = "2026-12-01T04:32:28Z"
_SKIP = _check_on(H1, "2026-12-01T04:34:26Z", "2026-12-01T04:34:26Z", "not_reviewed")
_RAN_AT = "2026-12-01T04:35:03Z"
_RAN_DONE = "2026-12-01T04:47:55Z"
_RAN = _check_on(H1, _RAN_AT, _RAN_DONE)
_RAN_REVIEW = _review_on(H1, "2026-12-01T04:47:46Z")


def test_a_skip_on_the_head_does_not_shadow_the_full_review_that_ran_after_it() -> None:
    comments = [_command(_SKIP_REQUEST)]
    assert _final(comments, [_RAN_REVIEW], [_SKIP, _RAN]) == "finished"
    result = reviewer_state.signal_outcome(
        _SKIP_REQUEST, None, [_RAN_REVIEW], [_SKIP, _RAN], CODERABBIT
    )
    assert result == SignalResult("finished", _RAN_REVIEW["submitted_at"])
    windows = reviewer_state.finished_windows(
        comments, CODERABBIT, reviews=[_RAN_REVIEW], checks=[_SKIP, _RAN]
    )
    assert windows == [(_SKIP_REQUEST, _RAN_REVIEW["submitted_at"])]


def test_the_review_finishes_the_request_while_its_run_is_still_going() -> None:
    running = _check_on(H1, _RAN_AT, None, "running")
    comments = [_command(_SKIP_REQUEST)]
    assert _final(comments, [_RAN_REVIEW], [_SKIP, running]) == "finished"


def test_a_skip_then_a_run_still_going_on_the_head_is_pending_not_failed() -> None:
    running = _check_on(H1, _RAN_AT, None, "running")
    assert _final([_command(_SKIP_REQUEST)], [], [_SKIP, running]) == "pending"


def test_a_skip_then_a_run_that_failed_on_the_head_reads_failed() -> None:
    failed = _check_on(H1, _RAN_AT, _RAN_DONE, "failed")
    assert _final([_command(_SKIP_REQUEST)], [], [_SKIP, failed]) == "failed"


def test_a_run_and_review_on_a_later_push_do_not_finish_a_skipped_request() -> None:
    """The skip on H1 still closes the window to H2's auto-review on a push."""
    on_push = _check_on(H2, _RAN_AT, _RAN_DONE)
    push_review = _review_on(H2, "2026-12-01T04:47:46Z")
    comments = [_command(_SKIP_REQUEST)]
    assert _final(comments, [push_review], [_SKIP, on_push]) == "failed"
    windows = reviewer_state.finished_windows(
        comments, CODERABBIT, reviews=[push_review], checks=[_SKIP, on_push]
    )
    assert windows == []


def test_a_failed_check_still_closes_the_window_to_a_later_run_on_its_head() -> None:
    failed = _check_on(H1, "2026-12-01T04:34:26Z", "2026-12-01T04:34:26Z", "failed")
    comments = [_command(_SKIP_REQUEST)]
    assert _final(comments, [_RAN_REVIEW], [failed, _RAN]) == "failed"


def test_a_run_that_started_before_the_skip_completed_does_not_reopen_it() -> None:
    """Only a run that starts after the skip ends follows it on the head."""
    slow_skip = _check_on(
        H1, "2026-12-01T04:34:26Z", "2026-12-01T04:40:00Z", "not_reviewed"
    )
    assert _final([_command(_SKIP_REQUEST)], [_RAN_REVIEW], [slow_skip, _RAN]) == (
        "failed"
    )


def test_a_run_starting_the_second_the_skip_ends_follows_it() -> None:
    """Timestamps have one-second resolution: the same second is still after."""
    same_second = _check_on(H1, _SKIP.completed_at, _RAN_DONE)
    comments = [_command(_SKIP_REQUEST)]
    assert _final(comments, [_RAN_REVIEW], [_SKIP, same_second]) == "finished"
    assert _final(comments, [], [_SKIP, same_second]) == "finished"


_NEUTRAL = _check_on(H1, "2026-12-01T04:34:26Z", "2026-12-01T04:34:26Z", "ignored")


@pytest.mark.parametrize("outcome", ["failed", "finished"])
def test_a_neutral_first_check_closes_the_window_to_a_later_run(outcome: str) -> None:
    """Only a skip opens the follow-up exception.

    A check that ends neutral leaves the request pending, as before #160. (A passing
    "Review rate limited" check matches ``not_reviewed_pattern``: it is a skip.)
    """
    later = _check_on(H1, _RAN_AT, _RAN_DONE, outcome)
    comments = [_command(_SKIP_REQUEST)]
    assert _final(comments, [], [_NEUTRAL, later]) == "pending"
    assert _final(comments, [_RAN_REVIEW], [_NEUTRAL, later]) == "pending"


# --- an auto-review skip never answers a request (#159) -------------------------

# A PR opens with automatic reviews off and the request follows seconds later; the
# reviewer's check for the opening ends skipped 3 s after the request.
_AUTO = _check(
    "not_reviewed", anchor="2026-12-01T10:00:03Z", completed="2026-12-01T10:00:03Z"
)._replace(auto_skip=True)


def test_an_auto_skip_alone_leaves_the_request_pending() -> None:
    assert _final([_command(REQUEST)], [], [_AUTO]) == "pending"
    trigger = _incremental([_command(REQUEST, _TRIGGER)], checks=[_AUTO])
    assert trigger.outcome == "pending"


def test_an_auto_skip_then_the_requested_run_finishes() -> None:
    result = reviewer_state.signal_outcome(
        REQUEST, None, [], [_AUTO, _check()], CODERABBIT
    )
    assert result == SignalResult("finished", DONE)


def test_an_auto_skip_does_not_close_the_window_to_a_later_review() -> None:
    assert _final([_command(REQUEST)], [_LATER_REVIEW], [_AUTO]) == "finished"


def test_an_unmarked_skip_still_answers_the_request() -> None:
    """A skip without the auto-skip mark is the request's own: failed / not_completed."""
    skip = _AUTO._replace(auto_skip=False)
    assert _final([_command(REQUEST)], [], [skip]) == "failed"
    trigger = _incremental([_command(REQUEST, _TRIGGER)], checks=[skip])
    assert trigger.outcome == "not_completed"


_H1, _H2 = "1" * 40, "2" * 40


@pytest.mark.parametrize(
    ("marked", "outcome"), [(True, "finished"), (False, "not_reviewed")]
)
def test_an_auto_skip_on_a_pushed_commit_leaves_the_requested_run_to_decide(
    marked: bool, outcome: str
) -> None:
    """A push's skip on H2 lands before the request's own run on H1 starts.

    On different commits the follow-up rule can't help: only the mark keeps the
    push's skip from answering the request.
    """
    skip = CheckEvent(
        _H2,
        "check_run",
        "2026-12-01T10:00:03Z",
        "2026-12-01T10:00:03Z",
        "not_reviewed",
        marked,
    )
    run = CheckEvent(_H1, "check_run", ANCHOR, DONE, "finished")
    result = reviewer_state.signal_outcome(REQUEST, None, [], [skip, run], CODERABBIT)
    assert result.outcome == outcome


def test_an_auto_skip_started_before_the_request_does_not_claim_its_review() -> None:
    """A skip reviews nothing, so it never submitted a review that lands later."""
    skip = CheckEvent(
        "abc123",
        "check_run",
        "2026-12-01T09:59:58Z",
        "2026-12-01T10:00:10Z",
        "not_reviewed",
        True,
    )
    review = _rabbit(_V2_FINDINGS, submitted="2026-12-01T10:00:05Z")
    result = reviewer_state.signal_outcome(REQUEST, None, [review], [skip], CODERABBIT)
    assert result == SignalResult("finished", review["submitted_at"])


_AFTER_AUTO = "2026-12-01T10:00:20Z"


@pytest.mark.parametrize(
    ("after", "final", "trigger"),
    [
        (
            _check("not_reviewed", anchor=_AFTER_AUTO, completed=_AFTER_AUTO),
            "failed",
            "not_completed",
        ),
        (_check("failed"), "failed", "failed"),
        (_check("ignored"), "pending", "pending"),
    ],
)
def test_a_real_answer_after_an_auto_skip_still_decides(
    after: Any, final: str, trigger: str
) -> None:
    """An auto-skip before the request's own check never softens what that check says."""
    assert _final([_command(REQUEST)], [], [_AUTO, after]) == final
    result = _incremental([_command(REQUEST, _TRIGGER)], checks=[_AUTO, after])
    assert result.outcome == trigger


def test_a_neutral_check_after_an_auto_skip_still_closes_the_window() -> None:
    neutral = _check("ignored", completed="2026-12-01T10:00:30Z")
    assert _final([_command(REQUEST)], [_LATER_REVIEW], [_AUTO, neutral]) == "pending"


# Two requests of different kinds with an auto-skip between: the first is left
# unanswered, so the second can't tell whose run finished. Re-posting breaks the tie.
_SECOND = "2026-12-01T10:01:00Z"
_SECOND_RUN = _check(anchor="2026-12-01T10:01:20Z", completed=DONE)


def test_a_trigger_left_unanswered_by_an_auto_skip_holds_the_next_full_review() -> None:
    comments = [_command(REQUEST, _TRIGGER), _command(_SECOND)]
    assert _final(comments, [], [_AUTO, _SECOND_RUN]) == "pending"


def test_a_full_review_left_unanswered_by_an_auto_skip_holds_the_next_trigger() -> None:
    comments = [_command(REQUEST), _command(_SECOND, _TRIGGER)]
    assert _incremental(comments, checks=[_AUTO, _SECOND_RUN]).outcome == "pending"


# The card's own timeline (#159), as GitHub records it.
_CARD_REQUEST = "2026-12-10T20:25:43Z"
_CARD_SKIP = _run(
    conclusion="SKIPPED",
    title=_AUTO_SKIP_TITLE,
    started="2026-12-10T20:25:46Z",
    completed="2026-12-10T20:25:46Z",
)
_CARD_RUN = _run(started="2026-12-10T20:26:05Z", completed="2026-12-10T20:27:25Z")
_CARD_REVIEW = _review_on("abc123", "2026-12-10T20:27:19Z")


def _card_final(runs: Sequence[dict[str, Any]], adapter: Any, reviews: Any = ()) -> str:
    events = check_events([_commit("abc123", runs)], adapter)
    return _final([_command(_CARD_REQUEST)], reviews, events, adapter)


def test_the_cards_skip_alone_is_pending_with_the_pattern() -> None:
    assert _card_final([_CARD_SKIP], CODERABBIT) == "pending"


def test_the_cards_skip_alone_still_fails_without_the_pattern() -> None:
    """The field is opt-in: without it the auto-skip reads as a skip."""
    assert _card_final([_CARD_SKIP], _with_auto_skip(CODERABBIT, None)) == "failed"


def test_the_cards_full_timeline_finishes() -> None:
    runs = [_CARD_SKIP, _CARD_RUN]
    assert _card_final(runs, CODERABBIT, [_CARD_REVIEW]) == "finished"
    assert _card_final(runs, CODERABBIT) == "finished"


# --- verdict from GitHub data when no summary pattern matches ------------------

_CLEAN_SUMMARY = "No actionable comments were generated in the recent review."
_WINDOW = [("2026-12-01T10:00:00Z", "2026-12-01T10:10:00Z")]


def _reviewed_without_summary(
    reviews: Sequence[dict[str, Any]],
    checks: Sequence[Any] = (),
    windows: Sequence[tuple[str, str]] = (),
) -> bool:
    return bool(
        reviewer_state.head_reviewed_without_summary(
            list(reviews), "abc123", CODERABBIT, list(windows), list(checks)
        )
    )


def test_a_findings_review_in_a_window_is_reviewed_without_a_summary() -> None:
    assert _reviewed_without_summary([_rabbit(_V2_FINDINGS)], windows=_WINDOW)


def test_a_finished_check_with_no_review_is_reviewed_without_a_summary() -> None:
    assert _reviewed_without_summary([], checks=[_check()])


def test_a_finished_check_on_another_sha_proves_nothing() -> None:
    other = CheckEvent("def456", "check_run", ANCHOR, DONE, "finished")
    assert not _reviewed_without_summary([], checks=[other])


def test_a_not_reviewed_check_on_the_head_proves_nothing() -> None:
    assert not _reviewed_without_summary([], checks=[_check("not_reviewed")])


def test_a_review_outside_every_window_proves_nothing() -> None:
    assert not _reviewed_without_summary([_rabbit(_V2_FINDINGS)])


def test_a_summary_matching_the_clean_pattern_is_left_to_the_pattern_path() -> None:
    assert not _reviewed_without_summary(
        [_rabbit(_CLEAN_SUMMARY)], checks=[_check()], windows=_WINDOW
    )


def test_thread_verdict() -> None:
    assert reviewer_state.thread_verdict(0) == ("pass", 0)
    assert reviewer_state.thread_verdict(3) == ("findings", 3)


# --- collect_state: fetching checks and degrading without `checks: read` ------

HEAD = "a1" * 20
OLD = "b2" * 20
_REFUSED = (
    "GraphQL: Resource not accessible by integration "
    "(repository.pullRequest.commits.nodes.0.commit.checkSuites)"
)
_REMEDY_TEXT = "checks: read"
_OPEN_THREAD = {
    "id": "T1",
    "isResolved": False,
    "comments": {
        "nodes": [
            {
                "author": {"login": "coderabbitai[bot]"},
                "path": "a.py",
                "line": 3,
                "body": "Guard the empty list.",
            }
        ]
    },
}


def _sha(n: int) -> str:
    return f"{n:040x}"


def _gh_fake(
    *,
    comments: Sequence[dict[str, Any]] = (),
    reviews: Sequence[dict[str, Any]] = (),
    pr_commits: Sequence[str] = (HEAD,),
    checks_by_sha: dict[str, list[dict[str, Any]]] | None = None,
    threads: Sequence[dict[str, Any]] = (),
    refuse: str | None = None,
    calls: list[str] | None = None,
) -> Any:
    """Fake ``_gh_json``: the threads query, the checks query, reviews, comments."""
    by_sha = checks_by_sha or {}

    def _node(sha: str) -> dict[str, Any]:
        return _commit(sha, by_sha.get(sha, []))

    def _gh_json(args: list[str]) -> Any:
        joined = " ".join(args)
        if calls is not None:
            calls.append(joined)
        if "graphql" in args and "checkSuites" in joined:
            if refuse is not None:
                raise subprocess.CalledProcessError(1, ["gh"], stderr=refuse)
            repository: dict[str, Any] = {
                "pullRequest": {
                    "commits": {"nodes": [{"commit": _node(s)} for s in pr_commits]}
                }
            }
            for alias, oid in re.findall(
                r'(x\d+): object\(oid: "([0-9a-f]+)"\)', joined
            ):
                repository[alias] = _node(oid)
            return {"data": {"repository": repository}}
        if "graphql" in args:
            pull = {
                "headRefOid": HEAD,
                "mergeStateStatus": "CLEAN",
                "commits": {
                    "nodes": [{"commit": {"committedDate": "2026-12-01T09:00:00Z"}}]
                },
                "prCommits": {"nodes": [{"commit": {"oid": s}} for s in pr_commits]},
                "reviewThreads": {"nodes": list(threads)},
            }
            return {"data": {"repository": {"pullRequest": pull}}}
        if any(a.endswith("/reviews") for a in args):
            return list(reviews)
        if any(a.endswith("/comments") for a in args):
            return list(comments)
        if any(a.endswith("/statuses") for a in args):
            return []
        raise AssertionError(f"unexpected gh call: {args}")

    return _gh_json


def _finished_run_on(sha: str) -> dict[str, list[dict[str, Any]]]:
    return {sha: [_run(name="CodeRabbit", started=ANCHOR, completed=DONE)]}


def _head_review(body: str = _V2_FINDINGS) -> dict[str, Any]:
    return {**_rabbit(body), "commit_id": HEAD}


def test_a_finished_check_on_the_head_finishes_a_reply_less_request(
    monkeypatch: Any,
) -> None:
    fake = _gh_fake(comments=[_command(REQUEST)], checks_by_sha=_finished_run_on(HEAD))
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    state = reviewer_state.collect_state("octo/example", 7, CODERABBIT)
    assert state["final_review_outcome"] == "finished"
    assert state["verdict"] == "pass"
    assert state["reported_finding_count"] == 0
    assert state["check_signal"] == {"state": "available"}


def test_a_review_in_the_new_format_with_an_open_thread_reads_as_findings(
    monkeypatch: Any,
) -> None:
    fake = _gh_fake(
        comments=[_command(REQUEST)], reviews=[_head_review()], threads=[_OPEN_THREAD]
    )
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    state = reviewer_state.collect_state("octo/example", 7, CODERABBIT)
    assert state["final_review_outcome"] == "finished"
    assert state["verdict"] == "findings"
    assert state["reported_finding_count"] == 1


@pytest.mark.parametrize(
    ("adapter", "verdict", "count"),
    [(CODERABBIT, "findings", 1), (OFF, "pass", 0)],
)
def test_signals_off_also_turns_off_the_thread_count_verdict(
    monkeypatch: Any, adapter: Any, verdict: str, count: int
) -> None:
    """With ``[]`` a summary-less reply-finished head keeps its pre-#156 verdict.

    Signals on, the head's open thread counts; signals off, the verdict stays pass/0.
    """
    fake = _gh_fake(
        comments=[_command(REQUEST), _reply(_FULL_DONE)],
        reviews=[_head_review()],
        threads=[_OPEN_THREAD],
    )
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    state = reviewer_state.collect_state("octo/example", 7, adapter)
    assert state["final_review_outcome"] == "finished"
    assert state["verdict"] == verdict
    assert state["reported_finding_count"] == count


def test_a_full_request_the_guard_holds_reports_it_is_ambiguous(
    monkeypatch: Any,
) -> None:
    """An unanswered trigger just before it: re-posting, not waiting, resolves it."""
    comments = [_command(REQUEST, _TRIGGER), _command("2026-12-01T10:00:04Z")]
    fake = _gh_fake(comments=comments, checks_by_sha=_finished_run_on(HEAD))
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    state = reviewer_state.collect_state("octo/example", 7, CODERABBIT)
    assert state["final_review_outcome"] == "pending"
    assert state["final_review_ambiguous"] is True
    assert state["incremental_review_ambiguous"] is False


def test_a_trigger_the_guard_holds_reports_it_is_ambiguous(
    monkeypatch: Any,
) -> None:
    comments = [_command(REQUEST), _command("2026-12-01T10:00:04Z", _TRIGGER)]
    fake = _gh_fake(
        comments=comments,
        reviews=[_head_review()],
        checks_by_sha=_finished_run_on(HEAD),
    )
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    state = reviewer_state.collect_state("octo/example", 7, CODERABBIT)
    assert state["incremental_review_outcome"] == "pending"
    assert state["incremental_review_ambiguous"] is True
    assert state["final_review_outcome"] == "pending"
    assert state["final_review_ambiguous"] is False


def test_collect_state_reads_the_cards_auto_skip_as_pending(monkeypatch: Any) -> None:
    """The shipped adapter and the checks query's ``title`` carry the mark end to end."""
    skip = _run(
        conclusion="SKIPPED",
        title=_AUTO_SKIP_TITLE,
        started="2026-12-01T10:00:03Z",
        completed="2026-12-01T10:00:03Z",
    )
    fake = _gh_fake(comments=[_command(REQUEST)], checks_by_sha={HEAD: [skip]})
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    state = reviewer_state.collect_state("octo/example", 7, CODERABBIT)
    assert state["final_review_outcome"] == "pending"
    assert state["final_review_ambiguous"] is False
    assert state["check_signal"] == {"state": "available"}


def test_collect_state_holds_a_full_review_after_an_auto_skipped_trigger(
    monkeypatch: Any,
) -> None:
    skip = _run(
        conclusion="SKIPPED",
        title=_AUTO_SKIP_TITLE,
        started="2026-12-01T10:00:03Z",
        completed="2026-12-01T10:00:03Z",
    )
    run = _run(started="2026-12-01T10:01:20Z", completed=DONE)
    comments = [_command(REQUEST, _TRIGGER), _command("2026-12-01T10:01:00Z")]
    fake = _gh_fake(comments=comments, checks_by_sha={HEAD: [skip, run]})
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    state = reviewer_state.collect_state("octo/example", 7, CODERABBIT)
    assert state["final_review_outcome"] == "pending"
    assert state["final_review_ambiguous"] is True


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ("@coderabbitai full review", "final_review"),
        (_TRIGGER, "incremental_review"),
    ],
)
def test_a_request_with_no_signal_yet_is_not_ambiguous(
    monkeypatch: Any, body: str, field: str
) -> None:
    comments = [_command(REQUEST, body)]
    monkeypatch.setattr(reviewer_state, "_gh_json", _gh_fake(comments=comments))
    state = reviewer_state.collect_state("octo/example", 7, CODERABBIT)
    assert state[f"{field}_outcome"] == "pending"
    assert state[f"{field}_ambiguous"] is False


def test_without_checks_read_the_review_signal_still_finishes(
    monkeypatch: Any,
) -> None:
    fake = _gh_fake(
        comments=[_command(REQUEST)],
        reviews=[_head_review()],
        threads=[_OPEN_THREAD],
        refuse=_REFUSED,
    )
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    state = reviewer_state.collect_state("octo/example", 7, CODERABBIT)
    signal = state["check_signal"]
    assert signal["state"] == "unavailable"
    assert signal["error"] == _REFUSED
    assert _REMEDY_TEXT in signal["remedy"]
    assert state["final_review_outcome"] == "finished"
    assert state["verdict"] == "findings"


def test_an_http_403_is_also_a_refusal(monkeypatch: Any) -> None:
    fake = _gh_fake(comments=[_command(REQUEST)], refuse="gh: HTTP 403\nmore")
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    state = reviewer_state.collect_state("octo/example", 7, CODERABBIT)
    assert state["check_signal"]["state"] == "unavailable"
    assert state["check_signal"]["error"] == "gh: HTTP 403"


def test_a_graphql_forbidden_error_is_also_a_refusal(monkeypatch: Any) -> None:
    forbidden = (
        "GraphQL: FORBIDDEN "
        "(repository.pullRequest.commits.nodes.0.commit.checkSuites)"
    )
    fake = _gh_fake(comments=[_command(REQUEST)], refuse=forbidden)
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    state = reviewer_state.collect_state("octo/example", 7, CODERABBIT)
    assert state["check_signal"]["state"] == "unavailable"
    assert state["check_signal"]["error"] == forbidden
    assert _REMEDY_TEXT in state["check_signal"]["remedy"]


def test_any_other_gh_failure_propagates(monkeypatch: Any) -> None:
    fake = _gh_fake(comments=[_command(REQUEST)], refuse="gh: HTTP 502")
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    with pytest.raises(subprocess.CalledProcessError):
        reviewer_state.collect_state("octo/example", 7, CODERABBIT)


def test_signals_off_issue_no_checks_query(monkeypatch: Any) -> None:
    calls: list[str] = []
    fake = _gh_fake(comments=[_command(REQUEST)], calls=calls)
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    state = reviewer_state.collect_state("octo/example", 7, OFF)
    assert state["check_signal"] == {"state": "off"}
    assert not any("checkSuites" in c for c in calls)


def test_a_sha_that_is_a_pr_commit_and_a_review_commit_is_queried_once(
    monkeypatch: Any,
) -> None:
    calls: list[str] = []
    review = {**_rabbit(_V2_FINDINGS), "commit_id": OLD}
    fake = _gh_fake(
        comments=[_command(REQUEST)],
        reviews=[review],
        pr_commits=[OLD, HEAD],
        checks_by_sha=_finished_run_on(OLD),
        calls=calls,
    )
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    reviewer_state.collect_state("octo/example", 7, CODERABBIT)
    (query,) = [c for c in calls if "checkSuites" in c]
    assert "object(oid" not in query


def test_a_duplicate_alias_gives_no_duplicate_events(monkeypatch: Any) -> None:
    fake = _gh_fake(pr_commits=[OLD, HEAD], checks_by_sha=_finished_run_on(OLD))
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    events, signal = reviewer_state.fetch_check_events(
        "octo/example", 7, CODERABBIT, [OLD, OLD]
    )
    assert [e.sha for e in events] == [OLD]
    assert signal == {"state": "available"}


def test_a_sha_only_a_review_names_is_found_past_100_commits(
    monkeypatch: Any,
) -> None:
    pr_commits = [_sha(i) for i in range(1, 101)] + [HEAD]
    fake = _gh_fake(pr_commits=pr_commits, checks_by_sha=_finished_run_on(OLD))
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    events, _ = reviewer_state.fetch_check_events("octo/example", 7, CODERABBIT, [OLD])
    assert [(e.sha, e.outcome) for e in events] == [(OLD, "finished")]


def test_a_summary_names_its_reviewed_sha_and_the_extras_are_capped(
    monkeypatch: Any,
) -> None:
    calls: list[str] = []
    reviews = [
        {
            **_rabbit(_V2_FINDINGS, submitted=f"2026-12-01T10:{i:02d}:00Z"),
            "commit_id": _sha(i),
        }
        for i in range(1, 60)
    ]
    summary = _comment(f"between {_sha(500)} and {_sha(501)}", "2026-12-01T11:00:00Z")
    fake = _gh_fake(comments=[_command(REQUEST), summary], reviews=reviews, calls=calls)
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    reviewer_state.collect_state("octo/example", 7, CODERABBIT)
    (query,) = [c for c in calls if "checkSuites" in c]
    queried = re.findall(r'object\(oid: "([0-9a-f]+)"\)', query)
    assert len(queried) == 50
    assert _sha(501) in queried
    assert _sha(59) in queried and _sha(11) in queried
    assert _sha(10) not in queried


def test_the_checks_query_keeps_small_page_sizes_and_filters(
    monkeypatch: Any,
) -> None:
    """Pin the page sizes, so the query's point cost cannot drift back up.

    The cost is ~(30 + 30 x suites + 30 x suites x runs) requests; a larger page
    can exhaust the gate token's point budget.
    """
    calls: list[str] = []
    monkeypatch.setattr(reviewer_state, "_gh_json", _gh_fake(calls=calls))
    extras = [_sha(i) for i in range(1, 80)]
    reviewer_state.fetch_check_events("octo/example", 7, CODERABBIT, extras)
    (query,) = calls
    assert "commits(last: 30)" in query
    # The newest suites and runs, every run (re-runs too), not only the latest.
    assert "checkSuites(last: 5, filterBy: {checkName: $checkName})" in query
    assert (
        "checkRuns(last: 5, filterBy: {checkName: $checkName, checkType: ALL})" in query
    )
    assert len(re.findall(r"object\(oid:", query)) == 50
    # Requests: 1 + 1 + 30 suites + 150 runs, plus 7 per alias; about 5 points.
    assert (2 + 30 + 150 + 7 * 50) / 100 < 6


def test_a_pr_commit_older_than_the_checked_window_gets_its_own_alias(
    monkeypatch: Any,
) -> None:
    """Only the last 30 PR commits ride the commits page.

    An older one a review names is fetched by alias; a newer one is not fetched twice.
    """
    calls: list[str] = []
    pr_commits = [_sha(i) for i in range(1, 41)] + [HEAD]
    reviews = [
        {**_rabbit(_V2_FINDINGS), "commit_id": _sha(5)},
        {**_rabbit(_V2_FINDINGS), "commit_id": _sha(35)},
    ]
    fake = _gh_fake(
        comments=[_command(REQUEST)],
        reviews=reviews,
        pr_commits=pr_commits,
        calls=calls,
    )
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    reviewer_state.collect_state("octo/example", 7, CODERABBIT)
    (query,) = [c for c in calls if "checkSuites" in c]
    assert re.findall(r'object\(oid: "([0-9a-f]+)"\)', query) == [_sha(5)]
