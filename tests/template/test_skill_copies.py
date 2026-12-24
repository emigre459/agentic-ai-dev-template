"""Pin the byte-identical copies of files that skills duplicate.

Each skill must work when installed alone, so a file two skills both need is copied
into each of them. A copy that drifts from its source behaves differently depending
on which skills happen to be installed.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

_REPO = Path(__file__).resolve().parents[2]
_SKILLS = ".agents/skills"

# Group name -> repo-relative paths. The first path is the source of the group.
COPY_GROUPS: dict[str, tuple[str, ...]] = {
    "single-flight": (
        f"{_SKILLS}/resolve-pr-concerns/scripts/single_flight.py",
        f"{_SKILLS}/build-from-issue/scripts/single_flight.py",
        f"{_SKILLS}/pr-check/scripts/single_flight.py",
        f"{_SKILLS}/upgrade-deps/scripts/single_flight.py",
    ),
    "kanban-conventions": (
        f"{_SKILLS}/clean-up-kanban/references/kanban-conventions.md",
        f"{_SKILLS}/build-from-issue/references/kanban-conventions.md",
        f"{_SKILLS}/plan-issues/references/kanban-conventions.md",
    ),
}


@pytest.mark.parametrize("group", sorted(COPY_GROUPS))
def test_copies_match_their_source(group: str) -> None:
    """Every path in a group exists and has the same bytes as the group's source."""
    source, *copies = COPY_GROUPS[group]
    expected = (_REPO / source).read_bytes()
    for copy in copies:
        path = _REPO / copy
        assert path.is_file(), f"{copy} is missing; copy {source} to it"
        assert path.read_bytes() == expected, (
            f"{copy} differs from {source}; copy the fix to every path in the group "
            f"{group!r}: {', '.join(COPY_GROUPS[group])}"
        )


def test_single_flight_lock_does_not_depend_on_script_location() -> None:
    """The lock must behave the same wherever a skill keeps its copy."""
    source = (_REPO / COPY_GROUPS["single-flight"][0]).read_text()
    assert "__file__" not in source


def _frontmatter(skill: str) -> dict[str, object]:
    lines = (_REPO / _SKILLS / skill / "SKILL.md").read_text().splitlines()
    end = lines.index("---", 1)
    return yaml.safe_load("\n".join(lines[1:end]))


@pytest.mark.parametrize(
    "copy",
    COPY_GROUPS["single-flight"],
    ids=[path.split("/")[2] for path in COPY_GROUPS["single-flight"]],
)
def test_each_lock_copy_is_pre_approved_by_its_skill(copy: str) -> None:
    """A skill pre-approves the exact command that runs its own lock copy.

    A downstream repo's ``.claude/settings.json`` is its own and doesn't change
    with a skills bump, so a skill that starts running a new copy would prompt
    there. Each skill therefore carries the anchored command in ``allowed-tools``
    (never a ``*single_flight.py`` wildcard, which would allow a planted script).
    Only Claude Code honours a skill's ``allowed-tools``, and only for the turn
    that invokes it: the ``.agents/hooks`` command gate and other harnesses read
    the repo's settings. So each skill also states the exact command and says to
    add it to ``.claude/settings.json`` if it prompts (next test).
    """
    skill = copy.split("/")[2]
    allowed = str(_frontmatter(skill).get("allowed-tools", ""))
    expected = f"Bash(python3 {copy} suite -- make pr_check)"
    assert expected in allowed, f"add {expected!r} to {skill}'s allowed-tools"
    assert "*single_flight.py" not in allowed


@pytest.mark.parametrize(
    "copy",
    COPY_GROUPS["single-flight"],
    ids=[path.split("/")[2] for path in COPY_GROUPS["single-flight"]],
)
def test_each_lock_skill_states_the_exact_relative_command(copy: str) -> None:
    """The body pins the repo-root relative command its allow entries match.

    ``<skill-dir>`` filled with an absolute base directory (``${CLAUDE_SKILL_DIR}``,
    or a ``.claude/skills`` symlink path) matches no exact-command allow entry, so
    the gate would prompt. A downstream repo's settings don't gain the entry with a
    skills bump, so the skill also says where to add it.
    """
    skill = copy.split("/")[2]
    lines = (_REPO / _SKILLS / skill / "SKILL.md").read_text().splitlines()
    body = " ".join("\n".join(lines[lines.index("---", 1) + 1 :]).split())
    assert f"`python3 {copy} suite -- make pr_check`" in body, skill
    assert "from the repo root" in body, skill
    assert "`.claude/settings.json` `permissions.allow`" in body, skill
    # Widening access is the user's call: the skill asks, never edits settings.
    assert "ask the user to add that command" in body, skill
    assert "never this skill" in body, skill


# The skills that apply the board rules, and the files where they cite them.
_BOARD_RULE_CITERS = (
    f"{_SKILLS}/build-from-issue/SKILL.md",
    f"{_SKILLS}/build-from-issue/references/definition-of-done.md",
    f"{_SKILLS}/plan-issues/SKILL.md",
)
_FOREIGN_SECTION = re.compile(r"clean-up-kanban`?\s*§")


@pytest.mark.parametrize("path", _BOARD_RULE_CITERS)
def test_board_skills_cite_their_own_conventions(path: str) -> None:
    """A board skill reads the rules from its own copy, not from clean-up-kanban."""
    text = (_REPO / path).read_text(encoding="utf-8")
    assert "references/kanban-conventions.md" in text
    foreign = _FOREIGN_SECTION.search(text)
    assert foreign is None, f"cite `references/kanban-conventions.md` §N: {foreign}"
    assert "clean-up-kanban/SKILL.md" not in text


def test_in_flight_branch_pattern_keeps_the_agents_md_precedence() -> None:
    """§7 resolves the branch pattern the way build-from-issue Step 1a does.

    A branch-naming line in ``AGENTS.md`` wins over the skill-config section, so a
    repo that names branches only there still has its in-flight branches found.
    """
    text = " ".join((_REPO / COPY_GROUPS["kanban-conventions"][0]).read_text().split())
    assert (
        "a branch-naming line in `AGENTS.md`, else the `## Branch pattern` section"
        in text
    )
