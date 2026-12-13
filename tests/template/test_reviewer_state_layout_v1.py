"""Tests for reviews the adapter's summary patterns don't fully read (#161).

Covers CodeRabbit's ``actionable-findings-layout:v1`` review bodies (read through
the shipped adapter config), and the vendor-neutral rules that keep a review in a
format the adapter doesn't recognise from reading ``pass``: its top-level review
comments give ``findings``, and it can't vouch for itself through the ``review``
completion signal.

The bodies below are redacted: they keep the structure of real reviews (markers,
headers, nesting) with placeholder text.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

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
CODERABBIT = reviewer_state.load_reviewer(key="coderabbit")

_BADGE = (
    '<sub><picture><source media="(prefers-color-scheme: dark)" '
    'srcset="https://example.invalid/minor-dark.svg" /><img width="72" height="16" '
    'alt="Minor" src="https://example.invalid/minor.svg" /></picture></sub>'
)
_ICON = '<picture><img src="https://example.invalid/bot.svg" alt=""></picture>'
_HEAD = (
    "<!-- coderabbit-ai-generated:v1 -->\n\n<!-- actionable-findings-layout:v1 -->\n\n"
)
_TAIL = "\n\n<!-- This is an auto-generated comment by CodeRabbit for review status -->"


def _row(text: str) -> str:
    return (
        "<!-- actionable-architecture-row:start -->\n\n"
        f"{_BADGE} {text}\n\n"
        "<!-- actionable-architecture-row:end -->\n\n"
    )


def _inline_header(count: int) -> str:
    noun = "comment" if count == 1 else "comments"
    markers = "".join(f"<!-- actionable-inline:{i:064x} -->\n" for i in range(count))
    return f"**{count} actionable {noun} inline** · {_BADGE} {count}\n\n{markers}\n"


# Inline comments plus one architecture row.
INLINE_WITH_ROWS = (
    _HEAD
    + _inline_header(2)
    + "### Architecture review (1)\n\n"
    + _row("Row one: the loader and the formatter disagree on identity.")
    + _TAIL
)

# No count header at all: two architecture rows and one body-only finding whose
# entry nests the "Prompt to fix issue" block before its cr-comment marker.
ROWS_AND_ADDITIONAL_ONLY = (
    _HEAD
    + "### Architecture review (2)\n\n"
    + _row("Row A: a bridge target can satisfy the check for another caller.")
    + _row("Row B: the renderer hides the bridge from the totals.")
    + "### Additional findings (1)\n\n"
    + "<details>\n"
    + f"<summary>{_BADGE} <strong>Multi-part names return one part.</strong>"
    + "</summary>\n\n"
    + "<div><code>src/pkg/module.py</code>, lines <code>1–3</code></div>\n"
    + "<div>Explanation of the finding.</div>\n\n"
    + "<!-- ai-agent-prompt:start -->\n\n"
    + f"<details>\n<summary>{_ICON} Prompt to fix issue</summary>\n"
    + "<dl><dd>\n\n```\nFix it.\n```\n\n</dd></dl>\n</details>\n\n"
    + "<!-- ai-agent-prompt:end -->\n\n"
    + "<!-- cr-comment:v1:79abc8b84fe1bf6501c26d0b -->\n\n"
    + "</details>\n\n---\n"
    + _TAIL
)

# Inline comments, three rows, and an "Additional comments: N" block with one
# <details> entry per file.
ADDITIONAL_COMMENTS = (
    _HEAD
    + _inline_header(5)
    + "### Architecture review (3)\n\n"
    + _row("Row 1.")
    + _row("Row 2.")
    + _row("Row 3.")
    + f"<details>\n<summary>{_ICON} Additional comments: 2</summary><blockquote>\n"
    + "<dl>\n<dd>\n<br>\n\n"
    + "<details>\n<summary>docs/a.json-13-15: 1</summary><blockquote>\n"
    + "<dl><dd><br>\n\n`13-15`: **Minor**\n\n**Keep fixtures synthetic.**\n\n"
    + "<!-- cr-comment:v1:7f89bcb8971b2e9b92de7743 -->\n\n"
    + "</dd></dl>\n</blockquote></details>\n"
    + "<details>\n<summary>docs/b.json-14-14: 1</summary><blockquote>\n"
    + "<dl><dd><br>\n\n`14-14`: **Minor**\n\n**Replace the inventory.**\n\n"
    + "<!-- cr-comment:v1:546daafb3b7d9559fc5835c8 -->\n\n"
    + "</dd></dl>\n</blockquote></details>\n\n"
    + "</dd>\n</dl>\n</blockquote></details>\n\n---\n"
    + _TAIL
)

SINGULAR = _HEAD + _inline_header(1) + _TAIL

SHA = "abc123"
_WINDOW = [("2026-12-01T10:00:00Z", "2026-12-01T10:10:00Z")]


def _rabbit(
    body: str,
    review_id: int = 1,
    commit_id: str | None = SHA,
    submitted: str = "2026-12-01T10:05:00Z",
) -> dict[str, Any]:
    return {
        "id": review_id,
        "body": body,
        "user": {"login": "coderabbitai[bot]"},
        "commit_id": commit_id,
        "submitted_at": submitted,
        "state": "COMMENTED",
    }


def _verdict(
    reviews: Sequence[dict[str, Any]],
    windows: Sequence[tuple[str, str]] = (),
    **kwargs: Any,
) -> tuple[str, int]:
    return tuple(
        reviewer_state.review_verdict(list(reviews), SHA, CODERABBIT, windows, **kwargs)
    )


def _unthreaded(body: str) -> list[dict[str, Any]]:
    return reviewer_state.unthreaded_findings([_rabbit(body)], [], SHA, CODERABBIT)


# --- the shipped adapter reads the layout-v1 bodies ------------------------------


def test_inline_header_gives_findings_count() -> None:
    assert _verdict([_rabbit(INLINE_WITH_ROWS)]) == ("findings", 2)
    assert _verdict([_rabbit(ADDITIONAL_COMMENTS)]) == ("findings", 5)


def test_singular_inline_header_gives_findings_count() -> None:
    assert _verdict([_rabbit(SINGULAR)]) == ("findings", 1)


def test_rows_only_review_is_not_a_summary() -> None:
    assert _verdict([_rabbit(ROWS_AND_ADDITIONAL_ONLY)]) == ("none", 0)


def test_each_architecture_row_is_an_unthreaded_finding() -> None:
    found = _unthreaded(INLINE_WITH_ROWS)
    assert [f["text"] for f in found] == [
        f"{_BADGE} Row one: the loader and the formatter disagree on identity."
    ]


def test_rows_and_an_additional_finding_are_each_unthreaded() -> None:
    texts = [f["text"] for f in _unthreaded(ROWS_AND_ADDITIONAL_ONLY)]
    assert len(texts) == 3
    assert "Row A" in texts[0]
    assert "Row B" in texts[1]
    assert "Multi-part names return one part." in texts[2]


def test_each_additional_comment_entry_is_unthreaded() -> None:
    texts = [f["text"] for f in _unthreaded(ADDITIONAL_COMMENTS)]
    assert len(texts) == 5
    assert texts[3].startswith("docs/a.json-13-15: 1</summary>")
    assert texts[4].startswith("docs/b.json-14-14: 1</summary>")


def test_old_formats_still_match() -> None:
    assert _verdict([_rabbit("**Actionable comments posted: 3**")]) == ("findings", 3)
    outside = (
        "> [!CAUTION]\n> Some comments are outside the diff\n\n"
        "<details>\n<summary>⚠️ Outside diff range comments (1)</summary>"
        "<blockquote>\n\n**Guard the empty list.**\n\n</blockquote></details>"
    )
    assert _verdict([_rabbit(outside)]) == ("findings", 1)


# --- top-level review comments decide a non-summary review ------------------------

_NITPICK = "<!-- coderabbit-ai-generated:v1 -->\n\nA nitpick: consider renaming x."


def test_review_comment_counts_skips_replies() -> None:
    comments = [
        {"pull_request_review_id": 1, "in_reply_to_id": None},
        {"pull_request_review_id": 1, "in_reply_to_id": 9},
        {"pull_request_review_id": 2, "in_reply_to_id": None},
        {"pull_request_review_id": None, "in_reply_to_id": None},
    ]
    assert reviewer_state.review_comment_counts(comments) == {1: 1, 2: 1}


def test_unreadable_review_with_comments_is_findings_outside_a_window() -> None:
    review = _rabbit(ROWS_AND_ADDITIONAL_ONLY, review_id=5)
    assert _verdict([review], comment_counts={5: 3}) == ("findings", 3)


def test_comment_counts_sum_over_the_commits_non_summary_reviews() -> None:
    reviews = [_rabbit(_NITPICK, review_id=5), _rabbit("", review_id=6)]
    assert _verdict(reviews, comment_counts={5: 2, 6: 1}) == ("findings", 3)


def test_a_review_on_another_commit_lends_no_comments() -> None:
    other = _rabbit(_NITPICK, review_id=5, commit_id="def456")
    assert _verdict([other], comment_counts={5: 2}) == ("none", 0)


def test_reply_holder_review_in_a_window_still_passes() -> None:
    assert _verdict([_rabbit("", review_id=6)], _WINDOW, comment_counts={}) == (
        "pass",
        0,
    )


def test_summary_pattern_wins_over_comment_count() -> None:
    review = _rabbit(INLINE_WITH_ROWS, review_id=7)
    assert _verdict([review], comment_counts={7: 9}) == ("findings", 2)


_LONG = "abc1234def5678"  # long enough for the reviewed-SHA pattern (7+ hex)


def test_issue_comment_summary_never_takes_comment_counts() -> None:
    """An issue comment shaped like a review has no commit_id and no review comments."""
    summary = _rabbit(
        f"Reviewing files between 0000000 and {_LONG}.", review_id=5, commit_id=None
    )
    assert reviewer_state.review_verdict(
        [summary], _LONG, CODERABBIT, comment_counts={5: 4}
    ) == ("none", 0)


def test_carry_source_uses_comment_counts() -> None:
    older = _rabbit(_NITPICK, review_id=5, commit_id="def456")
    source = reviewer_state.carry_source(
        [older], SHA, CODERABBIT, _WINDOW, comment_counts={5: 2}
    )
    assert source is not None
    assert (source.sha, source.verdict, source.finding_count) == (
        "def456",
        "findings",
        2,
    )


# --- collect_state wiring ----------------------------------------------------------

HEAD = "a1" * 20
_REQUEST = "2026-12-01T10:00:00Z"
_SUBMITTED = "2026-12-01T10:05:00Z"


def _check_run(conclusion: str = "success", title: str = "Finished") -> dict[str, Any]:
    return {
        "name": "CodeRabbit",
        "status": "COMPLETED",
        "conclusion": conclusion.upper(),
        "title": title,
        "startedAt": "2026-12-01T10:00:20Z",
        "completedAt": "2026-12-01T10:06:00Z",
    }


def _gh_fake(
    reviews: Sequence[dict[str, Any]],
    review_comments: Sequence[dict[str, Any]] = (),
    *,
    checks: Sequence[dict[str, Any]] = (),
    refuse: str | None = None,
    threads: Sequence[dict[str, Any]] = (),
) -> Any:
    """Fake ``_gh_json`` for one PR at HEAD with one full-review request."""
    comments = [
        {
            "body": "@coderabbitai full review",
            "user": {"login": "a-human"},
            "created_at": _REQUEST,
            "updated_at": _REQUEST,
        }
    ]

    def _commit() -> dict[str, Any]:
        return {
            "oid": HEAD,
            "checkSuites": {
                "nodes": [
                    {
                        "app": {"slug": "coderabbitai"},
                        "checkRuns": {"nodes": list(checks)},
                    }
                ]
            },
            "status": None,
        }

    def _gh_json(args: list[str]) -> Any:
        joined = " ".join(args)
        if "graphql" in args and "checkSuites" in joined:
            if refuse is not None:
                import subprocess

                raise subprocess.CalledProcessError(1, ["gh"], stderr=refuse)
            return {
                "data": {
                    "repository": {
                        "pullRequest": {"commits": {"nodes": [{"commit": _commit()}]}}
                    }
                }
            }
        if "graphql" in args:
            pull = {
                "headRefOid": HEAD,
                "mergeStateStatus": "CLEAN",
                "commits": {
                    "nodes": [{"commit": {"committedDate": "2026-12-01T09:00:00Z"}}]
                },
                "prCommits": {"nodes": [{"commit": {"oid": HEAD}}]},
                "reviewThreads": {"nodes": list(threads)},
            }
            return {"data": {"repository": {"pullRequest": pull}}}
        if any(a.endswith("/pulls/7/comments") for a in args):
            return list(review_comments)
        if any(a.endswith("/reviews") for a in args):
            return list(reviews)
        if any(a.endswith("/comments") for a in args):
            return comments
        if any(a.endswith("/statuses") for a in args):
            return []
        raise AssertionError(f"unexpected gh call: {args}")

    return _gh_json


def _on_head(body: str, review_id: int = 11) -> dict[str, Any]:
    return _rabbit(body, review_id=review_id, commit_id=HEAD, submitted=_SUBMITTED)


def test_collect_state_reads_review_comments(monkeypatch: Any) -> None:
    review_comments = [
        {"pull_request_review_id": 11, "in_reply_to_id": None, "id": 1},
    ]
    fake = _gh_fake([_on_head(_NITPICK)], review_comments, checks=[_check_run()])
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    state = reviewer_state.collect_state("octo/example", 7, CODERABBIT)
    assert state["verdict"] == "findings"
    assert state["reported_finding_count"] == 1


# --- a review can't vouch for itself ----------------------------------------------


def _state(monkeypatch: Any, fake: Any) -> dict[str, Any]:
    monkeypatch.setattr(reviewer_state, "_gh_json", fake)
    return reviewer_state.collect_state("octo/example", 7, CODERABBIT)


def test_unreadable_review_without_comments_cannot_vouch_for_itself(
    monkeypatch: Any,
) -> None:
    """Only the review's own `review` signal says it finished: that proves nothing."""
    state = _state(monkeypatch, _gh_fake([_on_head(_NITPICK)]))
    assert (state["verdict"], state["reported_finding_count"]) == ("none", 0)


def test_unreadable_review_passes_with_a_finished_check(monkeypatch: Any) -> None:
    state = _state(monkeypatch, _gh_fake([_on_head(_NITPICK)], checks=[_check_run()]))
    assert (state["verdict"], state["reported_finding_count"]) == ("pass", 0)


def test_unreadable_review_passes_with_a_done_reply(monkeypatch: Any) -> None:
    reply = {
        "body": "<!-- This is an auto-generated reply by CodeRabbit -->\n"
        "Full review finished.",
        "user": {"login": "coderabbitai[bot]"},
        "created_at": "2026-12-01T10:00:08Z",
        "updated_at": "2026-12-01T10:06:00Z",
    }
    fake = _gh_fake([_on_head(_NITPICK)])
    base = fake

    def with_reply(args: list[str]) -> Any:
        result = base(args)
        if any(a.endswith("/comments") for a in args) and not any(
            a.endswith("/pulls/7/comments") for a in args
        ):
            return [*result, reply]
        return result

    state = _state(monkeypatch, with_reply)
    assert (state["verdict"], state["reported_finding_count"]) == ("pass", 0)


def test_rows_only_review_reads_findings_before_checks_read(monkeypatch: Any) -> None:
    """Its own signal may say it was reviewed; its unthreaded findings decide."""
    fake = _gh_fake(
        [_on_head(ROWS_AND_ADDITIONAL_ONLY)],
        refuse="HTTP 403: Resource not accessible by integration",
    )
    state = _state(monkeypatch, fake)
    assert (state["verdict"], state["reported_finding_count"]) == ("findings", 3)
    assert len(state["unthreaded_findings"]) == 3


def test_finished_windows_without_review_signal() -> None:
    comments = [
        {
            "body": "@coderabbitai full review",
            "user": {"login": "a-human"},
            "created_at": _REQUEST,
            "updated_at": _REQUEST,
        }
    ]
    reviews = [_on_head(_NITPICK)]
    assert reviewer_state.finished_windows(comments, CODERABBIT, reviews=reviews) == [
        (_REQUEST, _SUBMITTED)
    ]
    assert (
        reviewer_state.finished_windows(
            comments, CODERABBIT, reviews=reviews, review_signal=False
        )
        == []
    )


# --- review follow-ups ---------------------------------------------------------------

# One per-file entry whose label counts two findings: each ends in its own marker.
TWO_UNDER_ONE_SUMMARY = (
    _HEAD
    + f"<details>\n<summary>{_ICON} Additional comments: 2</summary><blockquote>\n"
    + "<details>\n<summary>docs/a.json: 2</summary><blockquote>\n\n"
    + "`1-2`: **Finding A.**\n\n<!-- cr-comment:v1:aa11 -->\n\n"
    + "`5-6`: **Finding B.**\n\n<!-- cr-comment:v1:bb22 -->\n\n"
    + "</blockquote></details>\n</blockquote></details>\n"
    + _TAIL
)


def test_two_entries_under_one_summary_are_two_findings() -> None:
    texts = [f["text"] for f in _unthreaded(TWO_UNDER_ONE_SUMMARY)]
    assert len(texts) == 2
    assert "Finding A." in texts[0] and "Finding B." not in texts[0]
    assert "Finding B." in texts[1] and "Finding A." not in texts[1]


_CLEAN = "No actionable comments were generated in the recent review."


def test_a_later_commented_review_overrides_an_older_clean_summary() -> None:
    clean = _rabbit(_CLEAN, review_id=1, submitted="2026-12-01T10:01:00Z")
    later = _rabbit(_NITPICK, review_id=2, submitted="2026-12-01T10:05:00Z")
    assert _verdict([clean, later], comment_counts={2: 3}) == ("findings", 3)


def test_an_older_commented_review_does_not_override_a_newer_clean_summary() -> None:
    older = _rabbit(_NITPICK, review_id=2, submitted="2026-12-01T10:01:00Z")
    clean = _rabbit(_CLEAN, review_id=1, submitted="2026-12-01T10:05:00Z")
    assert _verdict([older, clean], comment_counts={2: 3}) == ("pass", 0)


def test_a_later_commented_review_leaves_a_findings_summary_alone() -> None:
    summary = _rabbit(INLINE_WITH_ROWS, review_id=1, submitted="2026-12-01T10:01:00Z")
    later = _rabbit(_NITPICK, review_id=2, submitted="2026-12-01T10:05:00Z")
    assert _verdict([summary, later], comment_counts={2: 3}) == ("findings", 2)


# A clean summary on the head, then a later review whose findings are only in its body.
_ROW_ONLY = _HEAD + "### Architecture review (1)\n\n" + _row("Row X.") + _TAIL


def test_later_body_only_findings_override_an_older_clean_summary() -> None:
    clean = _rabbit(_CLEAN, review_id=1, submitted="2026-12-01T10:01:00Z")
    later = _rabbit(_ROW_ONLY, review_id=2, submitted="2026-12-01T10:05:00Z")
    assert _verdict([clean, later], comment_counts={}) == ("findings", 1)


def test_later_body_findings_and_comments_add_up() -> None:
    clean = _rabbit(_CLEAN, review_id=1, submitted="2026-12-01T10:01:00Z")
    later = _rabbit(_ROW_ONLY, review_id=2, submitted="2026-12-01T10:05:00Z")
    assert _verdict([clean, later], comment_counts={2: 2}) == ("findings", 3)


def test_a_clean_summarys_own_body_entries_stay_pass() -> None:
    """Nitpicks or additional comments under a clean summary don't flip it."""
    clean = _rabbit(_CLEAN + "\n\n" + _row("A nitpick row."), review_id=1)
    assert _verdict([clean], comment_counts={}) == ("pass", 0)


def test_a_commented_review_in_the_same_second_as_a_clean_summary_counts() -> None:
    clean = _rabbit(_CLEAN, review_id=1, submitted="2026-12-01T10:05:00Z")
    same = _rabbit(_NITPICK, review_id=2, submitted="2026-12-01T10:05:00Z")
    assert _verdict([clean, same], comment_counts={2: 1}) == ("findings", 1)
    assert _verdict([same, clean], comment_counts={2: 1}) == ("findings", 1)


def test_a_walkthrough_edited_after_a_review_does_not_hide_it() -> None:
    """An issue-comment summary's recency is its last edit; "later" is from creation."""
    walkthrough = reviewer_state._comment_as_review(
        {
            "id": 900,
            "body": f"{_CLEAN}\nReviewing files between 0000000 and {_LONG}.",
            "user": {"login": "coderabbitai[bot]"},
            "created_at": "2026-12-01T09:00:00Z",
            "updated_at": "2026-12-01T10:10:00Z",
        }
    )
    review = _rabbit(
        _NITPICK, review_id=2, commit_id=_LONG, submitted="2026-12-01T10:05:00Z"
    )
    assert reviewer_state.review_verdict(
        [walkthrough, review], _LONG, CODERABBIT, comment_counts={2: 3}
    ) == ("findings", 3)


def test_comment_counts_skip_an_issue_comment_whose_id_collides() -> None:
    """With a review that has no comments, a colliding issue-comment id adds none."""
    walkthrough = reviewer_state._comment_as_review(
        {
            "id": 5,
            "body": f"Reviewing files between 0000000 and {_LONG}.",
            "user": {"login": "coderabbitai[bot]"},
            "created_at": "2026-12-01T09:00:00Z",
            "updated_at": "2026-12-01T10:10:00Z",
        }
    )
    review = _rabbit(_NITPICK, review_id=6, commit_id=_LONG)
    assert reviewer_state.review_verdict(
        [walkthrough, review], _LONG, CODERABBIT, comment_counts={5: 4, 6: 1}
    ) == ("findings", 1)


# Body-only entries that nest their own <summary> blocks.
_NESTED_SUGGESTION = (
    _HEAD
    + "### Additional findings (1)\n\n<details>\n"
    + f"<summary>{_BADGE} <strong>Gates that do not fail block.</strong></summary>\n\n"
    + "<div><code>src/pkg/gate.py</code>, lines <code>4–9</code></div>\n"
    + "<details>\n<summary>Suggested fix</summary><pre><code>+ x</code></pre>\n"
    + "</details>\n<details>\n<summary>📝 Committable suggestion</summary>\n\n"
    + "```suggestion\nx\n```\n</details>\n"
    + f"<details>\n<summary>{_ICON} Prompt to fix issue</summary>\n</details>\n\n"
    + "<!-- cr-comment:v1:ab12 -->\n\n</details>\n"
    + _TAIL
)

_PICTURE_FIRST = (
    _HEAD
    + "### Additional findings (1)\n\n<details>\n"
    + f"<summary>{_ICON} <strong>An entry opening with an icon.</strong></summary>\n\n"
    + "Explanation.\n\n<!-- cr-comment:v1:cd34 -->\n\n</details>\n"
    + _TAIL
)


def test_a_nested_suggestion_keeps_the_entrys_title() -> None:
    texts = [f["text"] for f in _unthreaded(_NESTED_SUGGESTION)]
    assert len(texts) == 1
    assert "Gates that do not fail block." in texts[0]
    assert "src/pkg/gate.py" in texts[0]


def test_an_entry_opening_with_an_icon_is_still_found() -> None:
    texts = [f["text"] for f in _unthreaded(_PICTURE_FIRST)]
    assert len(texts) == 1
    assert "An entry opening with an icon." in texts[0]


def test_a_later_summary_comments_risk_block_does_not_flip_a_clean_review() -> None:
    """Only real reviews count as later: a walkthrough's risk note stays unthreaded."""
    clean = _rabbit(
        _CLEAN, review_id=1, commit_id=_LONG, submitted="2026-12-01T10:01:00Z"
    )
    walkthrough = reviewer_state._comment_as_review(
        {
            "id": 900,
            "body": f"Reviewing files between 0000000 and {_LONG}.\n"
            "<!-- final_review_risk_start -->A risk note.<!-- final_review_risk_end -->",
            "user": {"login": "coderabbitai[bot]"},
            "created_at": "2026-12-01T10:05:00Z",
            "updated_at": "2026-12-01T10:05:00Z",
        }
    )
    assert reviewer_state.review_verdict(
        [clean, walkthrough], _LONG, CODERABBIT, comment_counts={}
    ) == ("pass", 0)
