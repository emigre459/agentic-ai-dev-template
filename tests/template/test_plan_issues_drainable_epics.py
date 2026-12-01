"""Pin plan-issues' application of the drainable-epic rules (#115).

`clean-up-kanban` §1a and §1b define the epic child cap, its recorded override
and the definition-of-done (DoD) card; `plan-issues` is where epics are created
and cards nested, so it stops at the cap and creates and wires the DoD card.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / ".agents" / "skills" / "plan-issues" / "SKILL.md"


def _flat(text: str) -> str:
    return " ".join(text.split())


def _phase(name: str) -> str:
    """Return the flattened ``### Phase <name>`` section, up to the next heading.

    Parameters
    ----------
    name : str
        The phase number (e.g. ``"3"``).

    Returns
    -------
    str
        The section body with whitespace collapsed; headings inside code
        fences don't end it.
    """
    lines = SKILL.read_text(encoding="utf-8").splitlines()
    start = next(
        i for i, ln in enumerate(lines) if ln.startswith(f"### Phase {name} ")
    )
    body: list[str] = []
    in_fence = False
    for line in lines[start + 1 :]:
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        elif line.startswith("#") and not in_fence:
            break
        body.append(line)
    return _flat("\n".join(body))


# --- the child cap -----------------------------------------------------------


def test_cap_comes_from_shared_kanban_config() -> None:
    phase3 = _phase("3")
    assert "`max-epic-children`" in phase3
    assert "`.agents/skill-config/kanban.md`" in phase3
    assert "default 20" in phase3
    assert "~60" not in SKILL.read_text(encoding="utf-8"), "the cap replaces ~60"


def test_cap_counts_every_sub_issue() -> None:
    assert "sub_issues_summary.total" in _phase("2")
    assert "open or closed" in _phase("3")


def test_at_cap_includes_this_sessions_nestings() -> None:
    assert "would go over" in _phase("3")


def test_at_cap_offers_a_successor_epic() -> None:
    phase3 = _phase("3")
    assert "successor epic" in phase3
    assert "`## Foundation`" in phase3


def test_override_is_recorded_and_newest_wins() -> None:
    assert "newest" in _phase("3")
    phase5 = _phase("5")
    assert "`Child cap override — YYYY-MM-DD: <N> (<reason>)`" in phase5
    assert "this session" in phase5
