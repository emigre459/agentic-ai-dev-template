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
_HEAD = "<!-- coderabbit-ai-generated:v1 -->\n\n<!-- actionable-findings-layout:v1 -->\n\n"
_TAIL = (
    "\n\n<!-- This is an auto-generated comment by CodeRabbit for review status -->"
)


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
