"""Guard that each dev-workflow skill works when installed alone.

Repos install skills one at a time, so a sibling skill may be absent. A skill
therefore states the rules it needs in its own words instead of reading another
skill's text or running another skill's scripts.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_SKILLS = _REPO / ".agents" / "skills"

# (skill-relative file, text that would read another skill's rules or run its scripts)
_FORBIDDEN_RULE_READS: tuple[tuple[str, str], ...] = (
    ("build-from-issue/SKILL.md", "`resolve-pr-concerns` Step 5a"),
    ("build-from-issue/SKILL.md", "`resolve-pr-concerns` Step 2f"),
    ("build-from-issue/SKILL.md", "merge_gate.py"),
    ("build-from-issue/SKILL.md", "reviewer_state.py"),
    ("build-from-issue/SKILL.md", "wait_for_pr_checks.py"),
    ("build-from-issue/references/stacked-prs.md", "references/reviewers/"),
    ("build-from-issue/references/stacked-prs.md", "own `references/stacked-prs.md`"),
    (
        "build-from-issue/references/stacked-prs.md",
        "its own\n`references/stacked-prs.md`",
    ),
    ("write-teaching-notebook/SKILL.md", "Read that skill"),
    ("explain-diff-merge-review/SKILL.md", "../explain-diff/"),
    ("explain-diff-merge-review/scripts/render.py", ".agents/skills/explain-diff"),
)


@pytest.mark.parametrize(
    ("path", "forbidden"),
    _FORBIDDEN_RULE_READS,
    ids=[f"{path}:{text}" for path, text in _FORBIDDEN_RULE_READS],
)
def test_no_rule_reads_of_other_skills(path: str, forbidden: str) -> None:
    """A skill states a borrowed rule itself instead of pointing at a sibling.

    Parameters
    ----------
    path : str
        The file, relative to the skills directory.
    forbidden : str
        Text that reads another skill's rules or names its scripts.
    """
    text = (_SKILLS / path).read_text(encoding="utf-8")
    assert (
        forbidden not in text
    ), f"{path} still points at another skill ({forbidden!r}); state the rule here"


# --- Orchestration fallbacks: every call to another skill says what to do without it ---

FALLBACK_HEADING = "## When a called skill isn't installed"

# Skill -> the sibling skills from this template it calls (invokes, runs, hands off to,
# or does its work inside). ``superpowers:<name>`` calls are found automatically.
CALLS: dict[str, tuple[str, ...]] = {
    "build-from-issue": (
        "resolve-pr-concerns",
        "update-project-memory",
        "explain-diff-merge-review",
        "write-teaching-notebook",
        "plan-issues",
    ),
    "resolve-pr-concerns": ("upgrade-deps",),
    "upgrade-deps": ("resolve-pr-concerns", "build-from-issue"),
    "plan-issues": (),
}

_SUPERPOWERS_RE = re.compile(r"superpowers:([a-z-]+)")
_INSTALL_LINE = "npx skills add <source>#<ref> --skill"
_RECOMMEND = "(recommend installing it)"


def _skill_texts(skill: str) -> list[str]:
    """Return the text of a skill's ``SKILL.md`` and every ``references/**/*.md``.

    Parameters
    ----------
    skill : str
        The skill's folder name.

    Returns
    -------
    list[str]
        The files' contents, ``SKILL.md`` first.
    """
    root = _SKILLS / skill
    paths = [root / "SKILL.md", *sorted((root / "references").rglob("*.md"))]
    return [path.read_text(encoding="utf-8") for path in paths if path.is_file()]


def _superpowers_calls(skill: str) -> list[str]:
    """Return every ``superpowers:<name>`` the skill mentions, sorted and unique.

    The fallback section is left out: a row there answers a call, it doesn't make one.
    """
    section = _fallback_section(skill)
    names = {
        name
        for text in _skill_texts(skill)
        for name in _SUPERPOWERS_RE.findall(
            text.replace(section, "") if section else text
        )
    }
    return sorted(f"superpowers:{name}" for name in names)


def _fallback_section(skill: str) -> str:
    """Return the skill's fallback section, up to the next level-2 heading.

    Parameters
    ----------
    skill : str
        The skill's folder name.

    Returns
    -------
    str
        The section text, or an empty string when the skill has none.
    """
    text = (_SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")
    start = text.find(FALLBACK_HEADING + "\n")
    if start < 0:
        return ""
    body = text[start + len(FALLBACK_HEADING) :]
    end = body.find("\n## ")
    return body if end < 0 else body[:end]


def _row(section: str, callee: str) -> str:
    """Return the table row whose first cell names ``callee``."""
    for line in section.splitlines():
        if line.startswith("|") and f"`{callee}`" in line.split("|")[1]:
            return line
    return ""


_CALL_PAIRS = [
    (skill, callee)
    for skill, siblings in sorted(CALLS.items())
    for callee in (*siblings, *_superpowers_calls(skill))
]


@pytest.mark.parametrize(
    ("skill", "callee"), _CALL_PAIRS, ids=[f"{s}-{c}" for s, c in _CALL_PAIRS]
)
def test_every_called_skill_has_a_fallback_row(skill: str, callee: str) -> None:
    """Each skill a skill calls has a row saying what to do when it isn't installed.

    Parameters
    ----------
    skill : str
        The calling skill.
    callee : str
        A sibling skill name or a ``superpowers:<name>`` skill it calls.
    """
    section = _fallback_section(skill)
    assert section, f"{skill}/SKILL.md has no {FALLBACK_HEADING!r} section"
    assert _row(section, callee), (
        f"{skill}'s fallback section has no row for `{callee}`; add one saying what "
        "to do when it isn't installed"
    )


@pytest.mark.parametrize("skill", sorted(CALLS))
def test_no_fallback_row_for_a_skill_that_is_never_called(skill: str) -> None:
    """A ``superpowers:`` row needs a call it answers, or it misdescribes the skill.

    Parameters
    ----------
    skill : str
        The calling skill.
    """
    rows = set(_SUPERPOWERS_RE.findall(_fallback_section(skill)))
    called = {name.removeprefix("superpowers:") for name in _superpowers_calls(skill)}
    assert rows <= called, f"{skill} has rows for uncalled skills: {rows - called}"


def test_plan_issues_fallback_covers_every_card_change_with_approval() -> None:
    """build-from-issue sends stale, duplicate and too-big cards there, not just new ones."""
    row = _row(_fallback_section("build-from-issue"), "plan-issues")
    for phrase in (
        "user's approval for each",
        "duplicate hunt (§5)",
        "amend, split, merge or close",
        "§3",
        "gh issue create",
        "§1–§3",
    ):
        assert phrase in row, f"the `plan-issues` row lacks {phrase!r}"


@pytest.mark.parametrize("skill", sorted(CALLS))
def test_fallback_sections_recommend_installing(skill: str) -> None:
    """A section tells the user how to install what's missing.

    Parameters
    ----------
    skill : str
        The calling skill.
    """
    section = _fallback_section(skill)
    assert section, f"{skill}/SKILL.md has no {FALLBACK_HEADING!r} section"
    assert "isn't listed" in section, "say once what 'not installed' means"
    if CALLS[skill]:
        assert _INSTALL_LINE in section
        assert "skills-lock.json" in section
        assert (
            "latest release tag" in section
        ), "say what to do without skills-lock.json"
        for callee in CALLS[skill]:
            assert _RECOMMEND in _row(
                section, callee
            ), f"{skill}'s `{callee}` row must end with {_RECOMMEND!r}"
    if _superpowers_calls(skill):
        assert "`superpowers` plugin" in section


@pytest.mark.parametrize("skill", ["build-from-issue", "upgrade-deps"])
def test_pr_fallback_reports_and_never_claims_merge_ready(skill: str) -> None:
    """Without resolve-pr-concerns, a caller reports what it checked and stops.

    Deciding merge-readiness (reviewer config, final reviews, required statuses) is
    that skill's job. The row must not restate it: each restated branch was one more
    case to get wrong, so the reviewer config's keys are kept out of it.

    Parameters
    ----------
    skill : str
        A skill that hands its PR to ``resolve-pr-concerns``.
    """
    row = _row(_fallback_section(skill), "resolve-pr-concerns")
    for phrase in (
        "`gh pr view --json mergeable,mergeStateStatus`",
        "`CONFLICTING` or `DIRTY`",
        "`UNKNOWN`",
        "`gh pr checks --watch`",
        "No checks reported",
        "about 30 minutes",
        "after about 10 minutes",
        "no CI ran",
        "never resolve",
        "never call the PR merge-ready",
        "merge-readiness wasn't confirmed",
        "a required `review-gate` never posts",
    ):
        assert phrase in row, f"{skill}'s `resolve-pr-concerns` row lacks {phrase!r}"
    # CONFLICTING is a `mergeable` value; `mergeStateStatus` says DIRTY, so a read of
    # that field alone must not be what the conflict check looks at.
    assert "--json mergeStateStatus`" not in row
    for owned in ("pr-reviewer.json", '"active"', "final_review_comment", '"kind"'):
        assert owned not in row, f"{owned} is `resolve-pr-concerns`' to interpret"


def test_build_from_issue_fallback_uses_the_repos_branch_pattern() -> None:
    """Without build-from-issue, the branch name follows the repo's own pattern.

    The row names the repo-owned places the pattern lives, not the config file's
    exact path: a skill's text names only its own config file.
    """
    row = _row(_fallback_section("upgrade-deps"), "build-from-issue")
    for phrase in (
        "`## Branch pattern`",
        "`.agents/skill-config/`",
        "AGENTS.md",
        "<N>-<slug>",
    ):
        assert phrase in row, f"upgrade-deps' `build-from-issue` row lacks {phrase!r}"


# --- The agent rule that states the line, and its AGENTS.md pointer ---

_RULE = _REPO / ".agents" / "rules" / "shared" / "skills-stand-alone.md"


def test_rule_states_the_line_and_is_routed() -> None:
    """The skills-stand-alone rule exists, scoped to skills, and AGENTS.md routes to it."""
    assert _RULE.is_file(), "add .agents/rules/shared/skills-stand-alone.md"
    text = _RULE.read_text(encoding="utf-8")
    assert text.startswith("---\n"), "the rule needs frontmatter"
    frontmatter, _, body = text[4:].partition("\n---\n")
    assert re.search(r"^description: \S", frontmatter, re.MULTILINE)
    assert 'appliesTo: ".agents/skills/**"' in frontmatter
    for phrase in ("npx skills add", "skills update", "review-skill", "## Why"):
        assert phrase in body, f"the rule's body lacks {phrase!r}"
    agents_md = (_REPO / "AGENTS.md").read_text(encoding="utf-8")
    assert ".agents/rules/shared/skills-stand-alone.md" in agents_md


def test_stacked_prs_states_the_reviewer_file_limit() -> None:
    """Stack planning names the file cap itself; it no longer reads a sibling's notes.

    Every shipped adapter has ``"notes": null``, so pointing only at a repo-owned
    notes file would leave the agent with no limit to plan layers against.
    """
    text = " ".join(
        (_SKILLS / "build-from-issue/references/stacked-prs.md").read_text().split()
    )
    assert "under 300 changed files" in text
    assert "repo-owned `notes` file" in text
