"""Pin build-from-issue's handling of definition-of-done (DoD) cards (#116).

`references/kanban-conventions.md` §1b defines the DoD card and `plan-issues` creates and wires
it; `build-from-issue` is where one gets finished. So it proposes the DoD card
once its siblings close (Steps 0 and 11b, via §7's own-children exclusion),
runs a verification path instead of a PR when a DoD card is the target, and
wires every card it files under an epic to that epic's DoD card.
"""

from __future__ import annotations

from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_SKILLS = _REPO / ".agents" / "skills"
_SKILL = _SKILLS / "build-from-issue" / "SKILL.md"
_REF = _SKILLS / "build-from-issue" / "references" / "definition-of-done.md"
_KANBAN = _SKILLS / "build-from-issue" / "references" / "kanban-conventions.md"
_README = _REPO / "README.md"

_REF_SECTIONS = (
    "When it applies",
    "Verify the End-state",
    "Everything shown",
    "A gap",
    "At the cap",
    "Successor epic",
    "After",
    "Filing cards under an epic",
)


def _flat(text: str) -> str:
    """Return ``text`` with every whitespace run collapsed to one space."""
    return " ".join(text.split())


def _section(path: Path, heading: str) -> str:
    """Return the flattened body under ``## <heading>`` up to the next ``## ``.

    Parameters
    ----------
    path : Path
        The Markdown file to read.
    heading : str
        The heading text after ``## `` (a prefix is enough, e.g. ``"Step 0"``).

    Returns
    -------
    str
        The section body with whitespace collapsed.
    """
    text = path.read_text(encoding="utf-8")
    marker = f"\n## {heading}"
    assert marker in text, f"{path.name} needs a '## {heading}' section"
    body = text.split(marker, 1)[1].split("\n## ", 1)[0]
    return _flat(body)


def _ref(heading: str) -> str:
    return _section(_REF, heading)


# --- the reference file: the DoD path -----------------------------------------


@pytest.mark.parametrize("heading", _REF_SECTIONS)
def test_reference_exists_with_sections(heading: str) -> None:
    assert _REF.is_file(), "build-from-issue needs references/definition-of-done.md"
    assert f"\n## {heading}\n" in _REF.read_text(encoding="utf-8"), heading


def test_dod_path_skips_build_steps() -> None:
    applies = _ref("When it applies")
    for needle in (
        "`definition-of-done`",
        "1a–1e, 2b, 3–6, 7, 8, 9, 11 and 12",
        "no PR",
        "1f",
        "1g",
    ):
        assert needle in applies, needle


def test_dod_skips_the_staleness_gate() -> None:
    """Closed blockers and a reached End-state are a DoD card's success case."""
    applies = _ref("When it applies")
    assert "items 1–2" in applies
    assert "not staleness" in applies


def test_readiness_counts_unwired_children() -> None:
    applies = _ref("When it applies")
    assert "open sub-issue" in applies
    assert "not wired" in applies


def test_readiness_is_checked_before_claiming() -> None:
    applies = _ref("When it applies")
    assert applies.index("Not ready yet") < applies.index("Step 1g")


def test_not_ready_dod_card_stops() -> None:
    applies = _ref("When it applies")
    assert "still open" in applies
    assert "offer" in applies


def test_verify_uses_end_state_on_main() -> None:
    verify = _ref("Verify the End-state")
    for needle in ("`## End-state`", "origin/main", "Step 7b"):
        assert needle in verify, needle


def test_live_items_stay_in_chat() -> None:
    verify = _ref("Verify the End-state")
    assert "in chat" in verify
    assert "nothing is committed" in verify
    assert "`❌ gap` row" in verify


def test_closing_needs_user_ok() -> None:
    shown = _ref("Everything shown")
    assert "user's OK" in shown
    assert "merged PRs" in shown
    assert "then close the epic" in shown, "the DoD card closes before the epic"


def test_gap_files_card_keeps_dod_open() -> None:
    gap = _ref("A gap")
    for needle in ("blocks the DoD card", "stays open", "no PR"):
        assert needle in gap, needle


def test_rerun_checks_whole_end_state() -> None:
    assert "whole End-state" in _ref("A gap")


def test_at_cap_one_vs_many() -> None:
    at_cap = _ref("At the cap")
    for needle in ("would-be-epic", "two or more", "successor epic", "51"):
        assert needle in at_cap, needle


def test_successor_epic_wiring() -> None:
    successor = _ref("Successor epic")
    for needle in (
        "/plan-issues",
        "`## Foundation`",
        "blocked by this epic",
        "amendment",
    ):
        assert needle in successor, needle
    assert "two or more gap cards" in successor, "a one-card successor is refused"


def test_after_dod_run_proposes_next() -> None:
    after = _ref("After")
    assert "Step 11b" in after
    assert "item 1" in after
    assert "not as-if-merged" in after


def test_filing_rule() -> None:
    rule = _ref("Filing cards under an epic")
    for needle in (
        "`max-epic-children`",
        "`.agents/skill-config/kanban.md`",
        "default 20",
        "sub_issues_summary.total",
        "/dependencies/blocked_by -F issue_id=<card-db-id>",
        "`definition-of-done`",
        "dependent = the DoD card",
    ):
        assert needle in rule, needle


def test_rehome_drops_the_old_dod_edge() -> None:
    rule = _ref("Filing cards under an epic")
    assert "old epic's DoD card" in rule
    assert "-X DELETE" in rule


def test_filing_rule_states_the_dod_lookup_itself() -> None:
    """build-from-issue finds the DoD card without reading plan-issues (#124)."""
    rule = _ref("Filing cards under an epic")
    assert '.name=="definition-of-done"' in rule
    assert "plan-issues" not in rule


def test_filing_rule_creates_missing_dod_card() -> None:
    rule = _ref("Filing cards under an epic")
    assert "every open sibling" in rule
    assert "only if that edge is missing" in rule


# --- SKILL.md pointers --------------------------------------------------------


def test_step0_states_own_children_exclusion() -> None:
    step0 = _section(_SKILL, "Step 0")
    assert "own sub-issues" in step0
    assert "DoD card" in step0


def test_step11b_states_exclusion_and_as_if_merged_dod() -> None:
    step11b = _section(_SKILL, "Step 11b")
    assert "own sub-issues" in step11b
    assert "last open sibling" in step11b


def test_step1_routes_dod_cards() -> None:
    step1 = _section(_SKILL, "Step 1: Fetch the Issue")
    assert "`definition-of-done`" in step1
    assert "references/definition-of-done.md" in step1


def test_workflow_diagram_has_dod_branch() -> None:
    text = _SKILL.read_text(encoding="utf-8")
    diagram = text.split("digraph build_from_issue", 1)[1].split("```", 1)[0]
    assert '"DoD card?" -> "DoD path' in diagram
    assert '[label="yes (labeled definition-of-done)"]' in diagram
    assert "references/definition-of-done.md" in diagram


def test_step11b_filing_rule_points_to_reference() -> None:
    step11b = _section(_SKILL, "Step 11b")
    assert "Filing cards under an epic" in step11b
    assert "references/definition-of-done.md" in step11b


def test_red_flag_dod_pr() -> None:
    flags = _section(_SKILL, "Red Flags")
    assert "creating a branch or opening a PR for a DoD card" in flags


# --- build-from-issue reads the shared kanban config ---------------------------


def test_shared_config_lists_build_from_issue() -> None:
    assert "`build-from-issue`" in _section(_KANBAN, "Shared config")


def test_readme_shared_topic_note_lists_build_from_issue() -> None:
    text = _README.read_text(encoding="utf-8")
    note = text.split("**Shared topic files.**", 1)[1].split("\n## ", 1)[0]
    assert "`build-from-issue`" in note


def test_filing_rule_offers_successor_only_for_two_or_more() -> None:
    rule = _ref("Filing cards under an epic")
    assert "two or more cards" in rule
    assert "one card" in rule


def test_filing_rule_nests_and_unnests() -> None:
    rule = _ref("Filing cards under an epic")
    assert "un-nest" in rule
    assert "/sub_issues -F sub_issue_id=" in rule


def test_at_cap_override_and_ceiling() -> None:
    at_cap = _ref("At the cap")
    assert "current count plus one" in at_cap, "an over-cap epic needs count + 1"
    assert "`Would-be epic: <title>`" in at_cap, "the escape hatch at 51 children"
    assert "explicit insistence" in at_cap
    assert "refuses" not in at_cap, "plan-issues allows a 1-member epic on insistence"


def test_rehome_deletes_the_old_dod_edge_only_when_present() -> None:
    """§3 Re-parents may already have dropped it; a second DELETE would 404."""
    rule = _ref("Filing cards under an epic")
    assert "/dependencies/blocked_by --paginate --jq '.[].id'" in rule
    assert "Only if the card's ID is listed" in rule
