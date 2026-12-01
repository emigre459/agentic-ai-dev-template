# Re-homed cards drop their old epic's DoD edge — Implementation Plan (#123)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When a card moves epics, `clean-up-kanban` §3 Re-parents and `plan-issues` Phase 5 drop its blocked-by edge to the old epic's open DoD card and read the removal back.

**Architecture:** This is a skill-text change in two Markdown skills. Each is pinned by pytest tests that read the skill text, extending the existing test files.

**Tech Stack:** Markdown skills; pytest under `uv` (`uv run pytest`).

**Spec:** `docs/superpowers/specs/2026-12-01-rehome-drops-old-dod-edge-design.md`

Stack: none - two small skill-text edits (docs-only), well below the stack signals.

## Global Constraints

- The call, verbatim in both skills: `gh api -X DELETE repos/<owner>/<repo>/issues/<old-dod>/dependencies/blocked_by/<card-db-id>`, described as "unlinking, not deleting an issue".
- Only an **open** old DoD card is touched.
- The edge is dropped **before** the card is wired to the new epic's DoD card, and it is read back (`<old-dod>`'s `blocked_by` no longer lists the card's ID).
- `plan-issues` must not reference `clean-up-kanban` in any new text (skills must work when installed alone). New `plan-issues` commands are stated inline.
- Wording follows the filing rule in `.agents/skills/build-from-issue/references/definition-of-done.md` ("Filing cards under an epic", step 4).

## Review Focus

1. **A re-homed card whose old epic has no open DoD card** (an older epic, or one already drained): the step must be skipped, not fail. Pinned by the "If that old epic has an open DoD card" condition (Task 1 and Task 2 tests assert "open DoD card").
2. **Order in `plan-issues`:** the parent has to be read before step 4's `replace_parent` move, or the old epic is gone. Task 2 asserts that the re-homed paragraph (which holds the parent read) comes before `replace_parent=true`.
3. **A readback that still lists the card** must fail hard, not just warn. Task 2 asserts "fail hard" near the new text.
4. **The never-delete rule:** the new DELETE must not read as permission to delete an issue. Both tasks assert "unlinking, not deleting an issue".
5. **A brand-new card (not re-homed)** must not trigger the drop. The text scopes the drop to "re-homed" cards (asserted in both tasks).

---

### Task 1: `clean-up-kanban` §3 Re-parents drops the old DoD edge

**Files:**
- Modify: `.agents/skills/clean-up-kanban/SKILL.md` (§3, the `**Re-parents**` bullet)
- Test: `tests/template/test_clean_up_kanban_rules.py`

- [ ] **Step 1: Write the failing test** `test_reparent_drops_the_old_dod_edge`, using the file's existing `_section("§3")`:

```python
def test_reparent_drops_the_old_dod_edge() -> None:
    s3 = _section("§3")
    assert "old epic's open DoD card" in s3
    assert (
        "gh api -X DELETE repos/<owner>/<repo>/issues/<old-dod>"
        "/dependencies/blocked_by/<card-db-id>"
    ) in s3
    assert "unlinking, not deleting an issue" in s3
    assert "before wiring" in s3
    assert "confirm the card's ID is gone" in s3
```

- [ ] **Step 2: Run it.** `uv run pytest tests/template/test_clean_up_kanban_rules.py -k old_dod -v` should FAIL on the first assert.

- [ ] **Step 3: Extend the Re-parents bullet.** After "Verify by readback.", add one or two sentences. Say that a re-homed card also drops its edge to the old epic's open DoD card (its open sub-issue labeled `definition-of-done`, §1b) before wiring the card to the new epic's DoD card. Give the verbatim call, mark it "(unlinking, not deleting an issue)", and finish with: read `<old-dod>`'s `blocked_by` back and confirm the card's ID is gone. Give the reason in one clause: otherwise the old DoD card stays blocked by work that is no longer its epic's.

- [ ] **Step 4: Run it again.** The same command should PASS. Then run the whole file: `uv run pytest tests/template/test_clean_up_kanban_rules.py -q`, which should pass.

- [ ] **Step 5: Commit and push.** `git commit -m "clean-up-kanban: re-parents drop the old epic's DoD edge (#123)"`, then `git push`.

### Task 2: `plan-issues` Phase 5 drops the old DoD edge and moves the card in one call

**Files:**
- Modify: `.agents/skills/plan-issues/SKILL.md`: Phase 5 step 3 (the `**DoD edges.**` paragraph), step 4 (the nest call), and the "DoD card with every epic" row in `## Rule enforcement map`
- Test: `tests/template/test_plan_issues_drainable_epics.py`

- [ ] **Step 1: Write the failing tests**, using the file's existing `_phase("5")` and `SKILL`:

```python
_REHOME = "**Re-homed cards leave the old epic's DoD card.**"


def _rehome_paragraph() -> str:
    """Return Phase 5's re-homed-card paragraph, up to the DoD-edges paragraph."""
    phase5 = _phase("5")
    assert _REHOME in phase5, "Phase 5 step 3 needs the re-homed-card paragraph"
    return phase5.split(_REHOME, 1)[1].split("**DoD edges.**", 1)[0]


def _replace_parent_sentence() -> str:
    phase5 = _phase("5")
    start = phase5.rfind(". ", 0, phase5.index("replace_parent=true")) + 2
    return phase5[start : phase5.index(". ", phase5.index("replace_parent=true"))]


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


def test_plan_issues_rehome_needs_no_other_skill() -> None:
    assert "clean-up-kanban" not in _rehome_paragraph()
    assert "clean-up-kanban" not in _replace_parent_sentence()


def test_enforcement_map_names_the_dropped_edge() -> None:
    text = _flat(SKILL.read_text(encoding="utf-8"))
    row = text.split("| DoD card with every epic |", 1)[1].split(" | ", 2)[1]
    assert "old epic's DoD card" in row
```

- [ ] **Step 2: Run them.** `uv run pytest tests/template/test_plan_issues_drainable_epics.py -k "old_dod or replace_parent or old_parent or needs_no_other or dropped_edge" -v` should FAIL (all six).

- [ ] **Step 3: Edit step 3 (DoD edges).** Add a new paragraph right before the `**DoD edges.**` paragraph. It starts with the exact bold lead `**Re-homed cards leave the old epic's DoD card.**` (the tests find it by that text) and states the following inline, with no other skill named:
  - Before a re-homed card is wired to its new epic's DoD card, read its current parent: `gh api repos/<owner>/<repo>/issues/<card-number> --jq '.parent_issue_url'` (the old epic is the trailing number). Do this here, before step 4 moves the card.
  - If that old epic has an open DoD card (the Phase 2 DoD lookup has it for any open epic), drop the edge with the verbatim call "(unlinking, not deleting an issue)".
  - Read `<old-dod>`'s `blocked_by` back. If the card's ID is still listed, **fail hard**.
  - The reason, in one clause: otherwise the old DoD card stays blocked by work that is no longer its epic's.

- [ ] **Step 4: Edit step 4 (nest).** After the existing `sub_issues` code block, add: a re-homed card still has its old parent, and a sub-issue has only one, so add `-F replace_parent=true` to its nest call. GitHub then moves the card from the old epic in a single call. Then read the epic's `sub_issues` back as for any child.

- [ ] **Step 5: Edit the enforcement-map row.** In the "DoD card with every epic" mechanism cell, after "every new or re-homed child → DoD", add "(a re-homed child first drops its edge to the old epic's DoD card)".

- [ ] **Step 6: Run them again.** The step 2 command should PASS. Then run the whole file: `uv run pytest tests/template/test_plan_issues_drainable_epics.py -q`, which should pass. That includes the existing `test_rehomed_cards_block_the_dod_card`, so "new and re-homed" must stay.

- [ ] **Step 7: Commit and push.** `git commit -m "plan-issues: re-homed cards drop the old DoD edge and move with replace_parent (#123)"`, then `git push`.
