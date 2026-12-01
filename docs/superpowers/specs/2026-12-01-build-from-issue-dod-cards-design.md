# build-from-issue: pick up and finish definition-of-done cards (#116)

Short design. Parent epic #113; builds on #114 (`clean-up-kanban` §1a/§1b/§7) and
#115 (`plan-issues` creates and wires DoD cards).

## Intent

A definition-of-done (DoD) card only drains its epic if `/build-from-issue`
proposes it once its siblings close and knows how to finish it. Today the skill
has no notion of a DoD card: it would brainstorm a spec and open a PR for a card
whose job is to verify the epic and close it.

## Goals

1. **Steps 0 and 11b say the own-children exclusion out loud.** Both already defer
   to `clean-up-kanban` §7; each gains a sentence: an epic's blockers that are its
   own sub-issues (its DoD card) don't make its children not-ready, and a DoD card
   is ready once every sibling closes. In Step 11b's as-if-merged evaluation, when
   this PR closes the last open sibling, the DoD card is the current track's
   primary pick.
2. **A DoD-card path.** A target labeled `definition-of-done` takes a verification
   path instead of brainstorm → TDD → PR (detail in "The DoD path" below).
3. **Cards `build-from-issue` files or re-homes under an epic are wired to its DoD
   card,** after a cap check against the shared `.agents/skill-config/kanban.md`.
4. **Docs:** `build-from-issue` joins the "today" reader lists in `clean-up-kanban`'s
   `## Shared config` and the README's "Shared topic files" note; its README skills
   row names `kanban.md` / `max-epic-children`.
5. **Skill-text tests** for each path.

## Non-goals

- No change to `plan-issues` or `clean-up-kanban` rules (only the reader list).
- No script or automation: this is skill text. The DoD path runs `gh` calls the
  agent makes.
- `daily-update` and `kanban.md` (#121) are out of scope.

## Anti-goals

- A DoD card never opens a PR and never commits. A gap becomes a new card, built
  later through the normal path.
- No epic or DoD card closes without the user's OK in this session.
- Wiring mechanics aren't re-specified: the new text points at `plan-issues`
  Phase 2 (DoD lookup) and Phase 5 ("DoD edges") and `clean-up-kanban` §1a/§1b,
  so the rules live in one place.

## Approaches (user picked A)

- **A. New `references/definition-of-done.md`** next to `references/stacked-prs.md`,
  holding the DoD procedure and the filing rule; `SKILL.md` gets short pointers
  (Step 1 detection, a workflow-diagram branch, Steps 0/11b sentences, Step 11b
  item 3 filing rule). Loads only when a DoD card is the target, adds ~10 lines to
  a `SKILL.md` the validator already flags as over 500 lines. Trade-off: the filing
  rule is split across two files. **Picked.**
- B. Inline "Step 1h" in `SKILL.md`: one file, but +40–60 lines every session pays
  for, on an already over-budget skill.
- C. Procedure in `clean-up-kanban` §1b: one home for DoD rules, but §1b is the rule
  book; the building workflow belongs to `build-from-issue`.

## The DoD path (in the reference file)

**Detection (Step 1).** The fetched issue's labels include `definition-of-done`.
Then:

- **Skipped:** Steps 1a–1e (no branch: nothing is committed), 2b, 3–6, 7, 8, 9, 11,
  12 (the End-state check and the user's OK replace 7 and 8).
- **Not ready yet** (checked first, before claiming): any open sibling, counted as
  both the DoD card's open GH-native blockers and the epic's open sub-issues (a child
  nested by hand may be unwired) → stop, list them, offer them as picks, and offer to
  wire unwired ones.
- **Run:** 1f items 1–2 only (epic context; closed blockers and a reached End-state
  are a DoD card's success case, not staleness, so 1f's staleness gate is skipped),
  1g (claim: with no branch, the assignee is the only in-flight signal), and a short
  Step 2 read-back listing the End-state items to check.

**Verify.** Re-read the epic body's `## End-state` (and any amendment blocks that
change it) and the DoD card's own acceptance. For each End-state item, find
evidence on `origin/main` (`git fetch`, then `git show origin/main:<path>` / grep,
the merged PRs that closed the siblings). Present a table: item, ✅ shown on
`main` / ❌ gap, evidence (`file:line`, PR, test). A sibling closed as not planned
is checked against the items it was meant to deliver. An item only the user can
prove live (a deploy, credentials) is handed to them with steps in chat only (no kit
file, notebook or explain-diff: nothing is committed); a failed live check is a ❌
gap row.

**Everything ✅.** With the user's OK (a short `AskUserQuestion`): comment the
audit table on the DoD card and close it, then close the epic with a comment
linking the merged PRs. Read back both states.

**A gap.** Each gap becomes a new card (Why + Acceptance), approved by the user,
filed under the epic via the filing rule below, so it blocks the DoD card. The DoD
card stays open with a comment holding the audit and links to the gap cards. No PR.

**Coming back.** The gap cards block the DoD card, so it drops out of the ready set
and returns (Steps 0 / 11b) once they all close. The next DoD run re-checks the
whole End-state, not just the gaps, since later merges can regress an item that
passed before.

**At the cap.** Gap cards follow the cap like any child (`clean-up-kanban` §1a), so
an epic at its cap can't take them. Two ways out, the user picks:

- **One gap card:** a one-off cap override (`<N>` = current count plus one, recorded
  in the epic body per §1a), keeping the gap under this epic. No successor epic is
  offered: `plan-issues` makes a one-card epic only on explicit insistence (the
  would-be-epic escape hatch). At GitHub's ceiling of 51 the override can't help, so
  the gap card is filed with `Would-be epic: <title>`, the moved item is recorded in
  an amendment, and the epic closes with the user's OK. (Branch review refinements.)
- **Two or more:** recommend a successor epic (below); the override stays on offer.

**Successor epic.** For two or more gap cards, when the epic is at its cap or the
user decides the remaining End-state belongs to a later push: the gap cards go under a successor epic created
through `/plan-issues` (its `## Foundation` names this epic; it gets its own DoD
card). Then:

1. wire the successor epic as **blocked by** this epic (GH-native edge, readback;
   epic-to-epic ordering per `clean-up-kanban` §3) — the user's call at #116's
   read-back;
2. append an amendment block to this epic recording which End-state items moved;
3. close the DoD card and this epic, each with a comment naming the successor and
   the moved items (the user's OK covers this).

**After.** Propose the next card per Step 11b item 1 (no PR exists; evaluate the
board as it now stands).

## Filing rule (cards filed or re-homed under an epic)

Applies to Step 11b item 3's follow-on cards and re-homes, and to the DoD path's
gap cards:

1. **Cap check.** The cap is the newest `Child cap override — …` line in the epic
   body; else `max-epic-children` from `.agents/skill-config/kanban.md`; else 20
   (`clean-up-kanban` §1a). The count is `sub_issues_summary.total` plus the cards
   being nested. Over the cap with two or more cards: offer a successor epic or the
   user's one-off override; with one card, only the override (and the would-be-epic
   escape hatch at 51). Record an override in the epic body before nesting.
2. **Nest**: a re-homed card is un-nested from its old epic first (`clean-up-kanban`
   §3), then nested under this one, with readback.
3. **Find the DoD card**: the epic's open sub-issue labeled `definition-of-done`
   (the `plan-issues` Phase 2 lookup). None open: offer to create one with the
   user's OK; it is blocked by every open sibling, and DoD → epic is wired only if
   that edge is missing (never posted twice).
4. **Wire** each new or re-homed card to block it (`plan-issues` Phase 5 "DoD
   edges", readback). A re-homed card first drops its edge to the old epic's DoD
   card.

## Decided by the user

- Approach A.
- Successor-epic reading as above, plus: the successor epic is blocked by the
  predecessor epic.
- Release bump: minor.

## Builder's calls

- Exact wording and placement of the pointers in `SKILL.md`; the reference file's
  section headings.
- Stack: none — skill text and tests only (don't-stack list: docs/config-only work).
- Tests: a new `tests/template/test_build_from_issue_dod_cards.py` in the style of
  `test_plan_issues_drainable_epics.py`, plus the README row needle in
  `test_skill_extension_points.py` and the reader list in
  `test_clean_up_kanban_rules.py` if it pins it.
