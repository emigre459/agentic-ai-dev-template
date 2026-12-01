# Re-homed cards drop their old epic's DoD edge — design (#123)

Parent epic: #113 (drainable epics). Small change: skill text plus skill-text tests.

## Intent

Every child of an epic blocks that epic's definition-of-done (DoD) card
(`clean-up-kanban` §1b). When a card moves to another epic, its blocked-by edge to
the **old** epic's DoD card stays. Then the old DoD card can't become ready until
work that now belongs to a different epic closes. `build-from-issue`'s filing rule
already drops the edge (`references/definition-of-done.md`, "Filing cards under an
epic", step 4, from #116 / PR #122). The other two places a card changes epics don't:

- `plan-issues` Phase 5 (cards re-homed during a planning session);
- `clean-up-kanban` §3 Re-parents (board-review re-parents).

## Goals

- Both places remove the card's edge to the old epic's **open** DoD card before the
  card is wired to the new epic's DoD card, and read the removal back.
- Both name the same call the filing rule uses:
  `gh api -X DELETE repos/<owner>/<repo>/issues/<old-dod>/dependencies/blocked_by/<card-db-id>`,
  described as unlinking, not deleting an issue.
- Skill-text tests pin both.

## Non-goals

- No change to `build-from-issue` (it already does this).
- No sweep of existing stale edges on the live board. A board review (§2) can
  surface them later.

## Anti-goals

- Wording that reads as permission to delete an issue (the never-delete rule stays
  as it is; `plan-issues` already says unlinking is not deleting).

## Approaches

1. **State the step in each skill, naming the call (chosen).** `clean-up-kanban` §3
   Re-parents gains the step as part of re-parenting. `plan-issues` Phase 5 states it
   in its own "DoD edges" wiring and names the same call, as the card asks. This
   costs a few duplicated lines, but each skill reads on its own when it runs.
2. **Define it once in §3, with `plan-issues` pointing there.** This has less text,
   but it fails the card's "both name the same call" criterion, and a `plan-issues`
   run would need to open another skill mid-materialization.

Approach 1 is the only one that meets the acceptance criteria.

## Design

**`clean-up-kanban` §3 Re-parents.** After the existing "query the actual parent,
un-nest, then nest" sequence, add: if the old epic has an open DoD card (its open
sub-issue labeled `definition-of-done`), drop the card's edge to it before wiring the
card to the new epic's DoD card. Use the `DELETE …/blocked_by/<card-db-id>` call
(unlinking, not deleting an issue). Then read the old DoD card's `blocked_by` back and
confirm the card's ID is gone. The reason, in one clause: otherwise the old DoD card
stays blocked by work that is no longer its epic's.

**`plan-issues` Phase 5.**
- Step 3 "DoD edges": a re-homed card first drops its edge to its old epic's open
  DoD card (found by the Phase 2 DoD lookup for that epic), using the same call, with
  the same readback. A card that is still listed fails hard, like any readback.
- Step 4 (nest): a re-homed card is un-nested from its old epic before it is nested
  here. This points at `clean-up-kanban` §3 Re-parents (read the actual parent, then
  `DELETE …/issues/<old>/sub_issue`). Today Phase 5 only says how to nest. The user
  approved adding this at the read-back.
- The rule-enforcement-map row "DoD card with every epic" mentions the dropped edge.

**Tests.** Extend `tests/template/test_clean_up_kanban_rules.py` (for §3) and
`tests/template/test_plan_issues_drainable_epics.py` (for Phase 5): assert the DELETE
call, "old epic's DoD card", the readback, and the unlinking-not-deleting wording.

## Left to the builder

The exact sentences, kept close to the filing rule's wording so the three places read
alike.
