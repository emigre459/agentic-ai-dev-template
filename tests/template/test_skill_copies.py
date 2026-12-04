"""Pin the byte-identical copies of files that skills duplicate.

Each skill must work when installed alone, so a file two skills both need is copied
into each of them. A copy that drifts from its source behaves differently depending
on which skills happen to be installed.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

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
