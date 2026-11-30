"""Guard build-from-issue's plan-a-stack-up-front policy (#107).

Big work is planned as a stack at plan time, not split from a finished branch:
cutting layers from finished code leaves layers that aren't green on their own.
So every plan records a stack decision (a ``## Stack`` section or a
``Stack: none - <reason>`` line), the signals make a stack the default, and two
silent failures are red flags: splitting after implementation, and falling back
to one PR when ``gh stack`` isn't installed. The guardrails (2-4 layers, one card,
fewer than 300 files, the don't-stack list) are unchanged and are the valid
reasons for ``Stack: none``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_SKILLS = _REPO / ".agents" / "skills"
_SKILL = _SKILLS / "build-from-issue" / "SKILL.md"
_BUILD_REF = _SKILLS / "build-from-issue" / "references" / "stacked-prs.md"
_RESOLVE_REF = _SKILLS / "resolve-pr-concerns" / "references" / "stacked-prs.md"
_GH_STACK_NONE = "`Stack: none - gh stack not installed (user chose one PR)`"


def _flat(path: Path) -> str:
    """Return the file's text with all whitespace runs collapsed to one space."""
    return " ".join(path.read_text(encoding="utf-8").split())


def _section(path: Path, heading: str) -> str:
    """Return the flattened body under ``heading`` up to the next ``## `` heading."""
    text = path.read_text(encoding="utf-8")
    assert heading in text, f"{path.name} needs a {heading!r} section"
    body = text.split(heading, 1)[1].split("\n## ", 1)[0]
    return " ".join(body.split())


# --- build-from-issue SKILL.md ---


def test_delegations_line_plans_stacks_up_front() -> None:
    lines = _SKILL.read_text(encoding="utf-8").splitlines()
    line = next(line for line in lines if "Stacked delivery" in line)
    assert "opt-in, rare" not in line
    assert "planned up front" in line


def test_diagram_step_3_records_a_stack_decision() -> None:
    diagram = _SKILL.read_text(encoding="utf-8").split("```dot", 1)[1]
    diagram = diagram.split("```", 1)[0]
    assert "stack decision recorded" in diagram
    assert "stack offered only if warranted" not in diagram


def test_step_3_every_plan_records_a_stack_decision() -> None:
    step_3 = _section(_SKILL, "## Step 3:")
    for phrase in (
        "`## Stack` section",
        "`Stack: none - <reason>`",
        "isn't ready for plan review",
    ):
        assert phrase in step_3, phrase


def test_step_3_signals_make_the_plan_a_stack() -> None:
    step_3 = _section(_SKILL, "## Step 3:")
    for phrase in ("5 or more", "2k", "the plan is a stack", "approves or overrides"):
        assert phrase in step_3, phrase


def test_step_3_keeps_the_guardrails_as_none_reasons() -> None:
    step_3 = _section(_SKILL, "## Step 3:")
    for phrase in (
        "at most 4 layers",
        "fewer than 300 files",
        "/plan-issues",
        "docs/config-only",
        "hotfix",
        "each green",
        "below the stack signals",
        "your override at plan review",
    ):
        assert phrase in step_3, phrase


def test_step_3_missing_gh_stack_stops_at_plan_review() -> None:
    step_3 = _section(_SKILL, "## Step 3:")
    for phrase in (
        "gh stack --help",
        "gh extension install github/gh-stack",
        "stop at plan review",
        _GH_STACK_NONE,
    ):
        assert phrase in step_3, phrase


def test_step_5_replans_a_plan_that_outgrows_the_signals() -> None:
    step_5 = _section(_SKILL, "## Step 5:")
    for phrase in (
        "outgrows the signals",
        "re-plan the remaining tasks as layers",
        "go-ahead",
        "becomes L1",
        "gh stack --help",
    ):
        assert phrase in step_5, phrase


@pytest.mark.parametrize(
    "phrase",
    [
        "A plan reaching plan review without a stack decision",
        "Splitting a branch into a stack after implementation",
        "Falling back to one PR because `gh stack` is missing",
        "Planning a stack for work on the don't-stack list",
    ],
)
def test_red_flags_cover_the_stack_failure_modes(phrase: str) -> None:
    assert phrase in _section(_SKILL, "## Red Flags")


@pytest.mark.parametrize(
    "phrase",
    [
        "One PR is the default",
        "opt-in, rare",
        "Offer a stack",
        "Offering a stack",
        "offer to deliver",
    ],
)
def test_skill_drops_the_opt_in_wording(phrase: str) -> None:
    assert phrase not in _flat(_SKILL)
