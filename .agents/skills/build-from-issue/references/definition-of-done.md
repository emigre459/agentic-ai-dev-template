# Definition-of-done cards: verify the epic, then close it

A **definition-of-done (DoD) card** is the card that checks an epic's End-state and
closes the epic (`clean-up-kanban` §1b). Every sibling blocks it and it blocks the
epic, so it enters the ready set once its siblings close (§7 ignores an epic's
blockers that are its own sub-issues). Building one is verification, not code: this
file replaces Steps 1a–12 of `SKILL.md` when the target is a DoD card. It also holds
the rule for any card `build-from-issue` files under an epic (the last section).

## Contents

- When it applies · Verify the End-state · Everything shown · A gap
- At the cap · Successor epic · After · Filing cards under an epic

## When it applies

The target issue (Step 1) carries the `definition-of-done` label.

- **Skipped:** Steps 1a–1e (nothing is committed, so no branch is created, renamed or
  linked; leave the current branch as it is), 2b, 3–6, 9, 11 and 12. A DoD card gets
  no PR.
- **Run:** Step 1f (the epic is the whole subject: read it, its amendments and its
  children), Step 1g (claim the card and the epic; with no branch, the assignee is the
  only sign the card is taken), and a short Step 2 read-back that lists the End-state
  items you will check.
- **Not ready yet:** if a sibling is still open (any open GH-native blocker of the DoD
  card), stop before verifying. List the open siblings and offer them as picks
  instead (Step 0's ranking); verify only if the user says to check early anyway, and
  then close nothing.

## Verify the End-state

1. Re-read the epic body: its `## End-state`, plus any `## Amendment` block that
   changes it, and the DoD card's own acceptance bullets.
2. `git fetch origin`, then check each End-state item on `origin/main`: read the
   files (`git show origin/main:<path>`), grep for the mechanism and its call sites,
   and find the merged PRs that closed the siblings
   (`gh issue view <n> --json closedByPullRequestsReferences`). A sibling closed as
   not planned is checked against the items it was meant to deliver.
3. Present a table, one row per item: the item quoted, `✅ shown on main` or
   `❌ gap`, and evidence a reviewer can follow (`file:line`, PR number, test name).
4. An item only the user can prove live (a deploy, credentials, a paid service) gets
   the Step 7b handoff: exact steps, what passing looks like. Wait for the result.

## Everything shown

Every row is ✅. Ask the user, in a short `AskUserQuestion`, whether to close; only
the user's OK this session closes anything. Then:

1. Comment the audit table on the DoD card and close it, then close the epic with a
   comment linking the merged PRs (one line each: PR, sibling, what it delivered).
2. Read back both states (`gh issue view <n> --json state`).

## A gap

Any ❌ row. Each gap becomes a new card with Why and Acceptance bullets, drafted for
the user's approval, then filed under the epic by the filing rule below, so it
blocks the DoD card. The DoD card stays open, with a comment holding the audit table
and links to the gap cards. There is no PR on the DoD card: each gap card is built
later through the normal path.

Once every gap card closes, the DoD card is ready again (Step 0 / Step 11b propose
it). The next run checks the whole End-state again, not only the gaps, because a
later merge can break an item that passed before.

## At the cap

Gap cards follow the epic child cap like any child (`clean-up-kanban` §1a), so an
epic at its cap can't take them. Give the user both ways out, with a recommendation:

- **One gap card:** recommend a one-off override of +1, recorded in the epic body as
  `Child cap override — YYYY-MM-DD: <N> (<reason>)`, and keep the gap under this
  epic. A successor epic would have a single card, which `plan-issues`' would-be-epic
  rule refuses to create.
- **two or more gap cards:** recommend a successor epic (next section); the override
  stays on offer.

## Successor epic

Used when the epic is at its cap (above), or when the user decides the remaining
End-state belongs to a later push.

1. Create the successor epic and its gap cards through `/plan-issues`: its
   `## Foundation` names this epic, and it gets its own DoD card.
2. Wire the successor epic as blocked by this epic (dependent = the successor,
   blocker = this epic's database ID; `clean-up-kanban` §3 epic ordering), and read
   the edge back.
3. Append a dated amendment block to this epic's body recording which End-state
   items moved to the successor.
4. With the user's OK, close the DoD card, then close the epic, each with a comment
   naming the successor epic and the moved items.

## After

No PR exists, so run Step 11b item 1 (propose the next card) on the board as it now
stands, not as-if-merged. Item 3's re-sync applies to any card this run filed.

## Filing cards under an epic

Applies whenever `build-from-issue` files or re-homes a card under an epic: Step 11b
item 3's follow-on cards and re-homes, and the gap cards above.

1. **Cap check.** The cap is the newest `Child cap override — …` line in the epic
   body; without one, `max-epic-children` from the shared
   `.agents/skill-config/kanban.md`; without that, default 20 (`clean-up-kanban`
   §1a, which also sets GitHub's ceiling of 51). The count is
   `gh api repos/<owner>/<repo>/issues/<epic> --jq .sub_issues_summary.total` plus
   the cards being nested. Over the cap, offer a successor epic, or record the user's
   one-off override in the epic body before nesting.
2. **Find the DoD card:** the epic's open sub-issue labeled `definition-of-done` (the
   `plan-issues` Phase 2 DoD lookup prints its number and database ID).
3. **Wire** each new or re-homed card to block it, as `plan-issues` Phase 5 "DoD
   edges" does (dependent = the DoD card, blocker = the card's database ID), and read
   each edge back.
4. **No open DoD card:** offer to create one (`clean-up-kanban` §1b) and create it
   only with the user's OK. It is blocked by every open sibling, and the DoD → epic
   edge is wired only if that edge is missing (GitHub refuses a duplicate).
