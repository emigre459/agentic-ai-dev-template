"""Pin clean-up-kanban's drainable-epic rules (#114).

The rules live in `clean-up-kanban/references/kanban-conventions.md`, which
`plan-issues` and `build-from-issue` ship byte-identical copies of (#124).

`plan-issues` and `build-from-issue` apply what these sections define: the
configurable epic child cap and its recorded override, the definition-of-done
(DoD) card, the ready-set exclusion that keeps the DoD → epic edge from blocking
the epic's children, and the board-review checks.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
_CUK = REPO_ROOT / ".agents" / "skills" / "clean-up-kanban"
SKILL = _CUK / "references" / "kanban-conventions.md"


def _flat(text: str) -> str:
    return " ".join(text.split())


def _section(prefix: str) -> str:
    """Return the flattened ``## <prefix>…`` section, up to the next ``## `` heading.

    Parameters
    ----------
    prefix : str
        The start of the heading text after ``## `` (e.g. ``"§1b"``).

    Returns
    -------
    str
        The section body with whitespace collapsed.
    """
    lines = SKILL.read_text(encoding="utf-8").splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith(f"## {prefix}"))
    body: list[str] = []
    in_fence = False
    for line in lines[start + 1 :]:
        if line.startswith("```"):
            in_fence = not in_fence
        elif line.startswith("## ") and not in_fence:
            break
        body.append(line)
    return _flat("\n".join(body))


def test_cap_is_configurable_with_default_20() -> None:
    text = _flat(SKILL.read_text(encoding="utf-8"))
    cap = _section("§1a")
    assert "`max-epic-children`" in cap
    assert "`.agents/skill-config/kanban.md`" in cap
    # The preflight still names clean-up-kanban's own config; the cap doesn't.
    for section in (cap, _section("Shared config")):
        assert (
            "clean-up-kanban.md" not in section
        ), "the cap lives in the shared kanban config, not clean-up-kanban's own"
    assert "default 20" in cap
    assert "sub_issues_summary.total" in cap
    assert "open or closed" in cap and "DoD card included" in cap
    assert "~60" not in text, "the cap replaces the old ~60 split signal"


def test_cap_does_not_lift_the_tracker_limit() -> None:
    cap = _section("§1a")
    assert "100" in cap and "does not lift" in cap
    # GitHub takes at most 50 blockers per issue, so the DoD card's wiring
    # (every sibling blocks it) caps an epic at 51 children.
    assert "50 blockers" in cap and "acts as 51" in cap


def test_dod_card_is_created_even_at_the_cap() -> None:
    cap = _section("§1a")
    assert "A missing DoD card is created even at the cap" in cap


def test_override_is_a_dated_line_in_the_epic_body() -> None:
    cap = _section("§1a")
    assert "`Child cap override — YYYY-MM-DD: <N> (<reason>)`" in cap
    assert "newest by the date in the line" in cap
    assert "hyphen" in cap


def test_dod_card_is_defined() -> None:
    dod = _section("§1b")
    for needle in (
        "`definition-of-done`",
        "`[Epic DoD] ",
        "`## End-state`",
        "every sibling blocks",
        "blocks the epic",
        "GitHub doesn't enforce",
        "gh label create",
        "labels.json",
        "One per epic",
    ):
        assert needle in dod, needle


def test_epic_story_ends_with_the_dod_card() -> None:
    assert "the DoD card (§1b) is the story's last line" in _section("§1 ")


def test_ready_set_ignores_an_epics_own_children_as_blockers() -> None:
    ready = _section("§7")
    assert "own sub-issues" in ready
    assert "`parent_issue_url`" in ready, "name how to tell a blocker is a child"
    assert "epic-to-epic edges still count" in ready


def test_board_review_flags_cap_and_dod_wiring() -> None:
    review = _section("§2")
    for needle in (
        "over its cap (the configured cap, or its newest recorded override)",
        "no DoD card",
        "doesn't block the epic",
        "doesn't block its epic's DoD card",
    ):
        assert needle in review, needle


def test_shared_config_section_shows_the_key() -> None:
    config = SKILL.read_text(encoding="utf-8").split("## Shared config", 1)[1]
    assert "`.agents/skill-config/kanban.md`" in config
    assert "several skills" in _flat(config.split("```")[0])
    assert "max-epic-children: 20" in config.split("```")[1]


def test_reparent_drops_the_old_dod_edge() -> None:
    """A re-parented card unblocks its old epic's DoD card (#123)."""
    s3 = _section("§3")
    assert "old epic's open DoD card" in s3
    assert (
        "gh api -X DELETE repos/<owner>/<repo>/issues/<old-dod>"
        "/dependencies/blocked_by/<card-db-id>"
    ) in s3
    assert "unlinking, not deleting an issue" in s3
    assert "before wiring" in s3
    assert "confirm the card's ID is gone" in s3


def test_reparent_deletes_the_old_dod_edge_only_when_present() -> None:
    s3 = _section("§3")
    assert "/dependencies/blocked_by --paginate --jq '.[].id'" in s3
    assert "Only if the card's ID is listed" in s3
