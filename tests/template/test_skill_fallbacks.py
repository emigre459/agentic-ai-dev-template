"""Guard that each dev-workflow skill works when installed alone.

Repos install skills one at a time, so a sibling skill may be absent. A skill
therefore states the rules it needs in its own words instead of reading another
skill's text or running another skill's scripts.
"""

from __future__ import annotations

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
    assert forbidden not in text, (
        f"{path} still points at another skill ({forbidden!r}); state the rule here"
    )
