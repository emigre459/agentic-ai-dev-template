"""Pin plan-issues' application of the drainable-epic rules (#115).

`references/kanban-conventions.md` §1a and §1b define the epic child cap, its recorded override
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
    start = next(i for i, ln in enumerate(lines) if ln.startswith(f"### Phase {name} "))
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


# --- the definition-of-done card ---------------------------------------------


def test_new_epic_draft_carries_its_dod_card() -> None:
    phase4 = _phase("4")
    assert "`[Epic DoD] <epic title>`" in phase4
    assert "`definition-of-done`" in phase4
    assert "`## End-state`" in phase4
    assert "one approval covers both" in phase4


def test_dod_card_is_created_with_each_new_epic() -> None:
    phase5 = _phase("5")
    assert "create its DoD card" in phase5
    assert "--label definition-of-done" in phase5


def test_dod_card_wiring_both_ways_with_readback() -> None:
    phase5 = _phase("5")
    assert "the DoD card blocks the epic" in phase5
    assert "blocks the DoD card" in phase5
    assert "read back" in phase5


def test_rehomed_cards_block_the_dod_card() -> None:
    assert "new and re-homed" in _phase("5")


def test_existing_epic_without_dod_card() -> None:
    phase4 = _phase("4")
    assert "has no open DoD card" in phase4
    assert "user's OK" in phase4
    assert "only DoD card is closed" in phase4
    assert "open sub-issue labeled `definition-of-done`" in _phase("5")


def test_dod_card_not_counted_for_would_be_epic() -> None:
    phase5 = _phase("5")
    assert "The DoD card doesn't count" in phase5
    assert "A would-be epic gets no DoD card" in phase5


def test_missing_label_comes_from_labels_json() -> None:
    phase5 = _phase("5")
    assert "`.github/repo-settings/labels.json`" in phase5
    assert "gh label create definition-of-done" in phase5


def test_story_ends_with_the_dod_card() -> None:
    assert "last line names the DoD card" in _phase("5")


# --- review fixes: §1a/§1b consistency ---------------------------------------


def test_missing_dod_card_does_not_count_toward_the_cap() -> None:
    phase3 = _phase("3")
    assert "a missing DoD card doesn't count here" in phase3
    assert "a DoD card Phase 5 would create" not in phase3


def test_existing_epics_dod_card_is_found_in_phase_2() -> None:
    phase2 = _phase("2")
    assert '.name == "definition-of-done"' in phase2
    assert "Phase 2 DoD lookup" in _phase("4")
    phase5 = _phase("5")
    assert "Phase 2 DoD lookup" in phase5
    assert "step 4's lookup" not in phase5


def test_new_dod_card_for_existing_epic_is_blocked_by_every_open_sibling() -> None:
    assert "existing open sub-issues" in _phase("5")


def test_existing_dod_to_epic_edge_is_not_wired_twice() -> None:
    assert "only if the edge is missing" in _phase("5")


# --- re-homed cards leave the old epic's DoD card (#123) ----------------------

_REHOME = "**Re-homed cards leave the old epic's DoD card.**"


def _rehome_paragraph() -> str:
    """Return Phase 5's re-homed-card paragraph, up to the DoD-edges paragraph."""
    phase5 = _phase("5")
    assert _REHOME in phase5, "Phase 5 step 3 needs the re-homed-card paragraph"
    return phase5.split(_REHOME, 1)[1].split("**DoD edges.**", 1)[0]


def _replace_parent_sentence() -> str:
    """Return the Phase 5 sentence that holds ``replace_parent=true``."""
    phase5 = _phase("5")
    at = phase5.index("replace_parent=true")
    start = phase5.rfind(". ", 0, at) + 2
    return phase5[start : phase5.index(". ", at)]


def test_rehomed_card_drops_the_old_dod_edge() -> None:
    para = _rehome_paragraph()
    assert "open DoD card" in para
    assert (
        "gh api -X DELETE repos/<owner>/<repo>/issues/<old-dod>"
        "/dependencies/blocked_by/<card-db-id>"
    ) in para
    assert "unlinking, not deleting an issue" in para
    assert ".parent_issue_url" in para


def test_old_parent_is_read_before_the_move() -> None:
    phase5 = _phase("5")
    assert phase5.index(_REHOME) < phase5.index("replace_parent=true")


def test_rehomed_card_moves_with_replace_parent() -> None:
    assert "-F replace_parent=true" in _phase("5")


def test_old_dod_readback_fails_hard() -> None:
    assert "fail hard" in _rehome_paragraph().lower()


def test_cap_cites_this_skills_own_conventions() -> None:
    """The cap rule points at plan-issues' own copy of the board rules (#124)."""
    assert "`references/kanban-conventions.md` §1a" in _phase("3")


def test_plan_issues_rehome_needs_no_other_skill() -> None:
    """Skills install independently: the re-home steps name no other skill."""
    assert "clean-up-kanban" not in _rehome_paragraph()
    assert "clean-up-kanban" not in _replace_parent_sentence()


def test_enforcement_map_names_the_dropped_edge() -> None:
    text = _flat(SKILL.read_text(encoding="utf-8"))
    row = text.split("| DoD card with every epic |", 1)[1].split(" | ", 2)[1]
    assert "old epic's DoD card" in row


def test_old_dod_edge_is_deleted_only_when_present() -> None:
    """A hand-nested card may never have blocked the old DoD card: no 404 stop."""
    para = _rehome_paragraph()
    assert "/dependencies/blocked_by --paginate --jq '.[].id'" in para
    assert "Only if the card's ID is listed" in para
