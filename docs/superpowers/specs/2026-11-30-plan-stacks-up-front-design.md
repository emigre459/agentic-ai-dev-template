# Plan a stack up front whenever the plan warrants one (#107)

## Intent

`build-from-issue` treats a stack as "opt-in, rare": at plan review it *offers* one
when the plan looks big, and one PR is the default. Two downstream agents using this
skill on similar work behaved differently. One planned a `gh stack` at plan time. The
other built one large PR and split it afterward, which is the worst case: layers cut
from finished code don't stay green on their own, and the split costs rework. The
maintainers have agreed that big work is planned as a stack up front. The skill
should make that the default when the signals fire, make every plan say what it
decided, and stop the two silent failure modes: splitting after the fact, and falling
back to one PR when `gh stack` isn't installed.

## Goals

- Every plan records a stack decision: a `## Stack` section or a
  `Stack: none - <reason>` line. A plan with neither isn't ready for plan review.
- When the signals fire, the plan is a stack by default. The agent writes the layer
  split into the plan; the user approves or overrides it at plan review like any
  other plan content.
- Splitting a finished branch into a stack is a red flag. A one-PR plan that outgrows
  the signals mid-build stops and re-plans the remaining tasks as layers, with the
  user's go-ahead.
- A missing `gh stack` never quietly becomes one PR. One PR then happens only on the
  user's explicit choice, recorded as
  `Stack: none - gh stack not installed (user chose one PR)`.

## Non-goals

- Changing the signal thresholds (~5+ separately reviewable tasks across distinct
  parts of the code, or ~2k+ changed production lines), the hard limits (2–4 layers,
  one card, <300 files) or the don't-stack list. Decided at read-back.
- Stacking plans that stay under the signals. Two or more reviewable concerns under
  the signals is still one PR, recorded as `Stack: none - <reason>`.
- A script that lints plan docs for the stack line. The rule is skill text, guarded
  by skill-text tests.

## Anti-goals

- Making stacks feel mandatory for small work. The default flips only when the
  signals fire.
- The agent installing `gh stack` itself (unchanged hard stop).

## Constraints

- `superpowers:writing-plans` is an external skill this repo doesn't vendor, so it
  can't be edited. `build-from-issue` Step 3 tells it what the plan must carry and
  refuses a plan without a stack decision at plan review.
- `build-from-issue` and `resolve-pr-concerns` are published skills; the edits stay
  harness-agnostic (`.agents/rules/shared/harness-agnostic-skills.md`).
- Done when `make machinery_lint` and `make machinery_tests` pass.

## Approaches

1. **Skill-text rule plus skill-text tests (picked).** Rewrite the stack wording in
   `build-from-issue` (Delegations line, workflow-diagram node, Step 3, a Step 5
   mid-build paragraph, red flags) and in `references/stacked-prs.md` (title, intro,
   the `gh stack` section, When to stack, Don't stack, Plan format). Align the one
   contradicting line in `resolve-pr-concerns`' `references/stacked-prs.md`. Guard
   each rule with a test in a new `tests/template/test_build_from_issue_stack_up_front.py`
   (style of `test_build_from_issue_branch_gate.py`), and flip the existing
   `"One PR is the default"` assertion in `test_pr_reviewer_seam.py`.
2. **Also add a plan linter** that fails a plan without a stack line. Rejected: plans
   live in each consuming repo's docs, there's no hook point that runs at plan review,
   and it's scope the card didn't ask for.
3. **Override `writing-plans` through skill-config.** Rejected: it's an external
   skill with no extension point here; the orchestrator already owns plan review, so
   the rule belongs there.

## Design

- **Step 3** becomes "Every plan records a stack decision". While writing the plan,
  the agent checks the signals. Signals fire and no don't-stack reason applies → the
  plan carries a `## Stack` section with the layer split (it runs `gh stack --help`
  first). Otherwise → `Stack: none - <reason>`, where the reason is a don't-stack item,
  a hard limit, "below the stack signals", or the user's override at plan review.
  Plan review lists the stack decision among the judgment calls.
- **`gh stack` missing** while the plan warrants a stack: stop at plan review, show
  the install commands, and wait. One PR only if the user explicitly chooses it,
  recorded as `Stack: none - gh stack not installed (user chose one PR)`.
- **Mid-build** (Step 5): if a one-PR plan outgrows the signals, stop, tell the user,
  and with their go-ahead re-plan the remaining tasks as layers above the work
  already committed (that branch becomes L1). Never finish on one branch and split
  afterward.
- **Red flags** gain: a plan reaching review with no stack decision; splitting after
  implementation; a silent one-PR fallback when `gh stack` is missing. The existing
  "offering a stack for work on the don't-stack list..." flag is reworded to
  "planning a stack for...".
- **References**: `build-from-issue`'s `stacked-prs.md` drops "opt-in" and "One PR is
  the default; the author decides" for "planned up front when the signals fire; the
  user approves or overrides at plan review", and its Plan format says every plan
  carries either the section or the `Stack: none` line. `resolve-pr-concerns`'
  intro line follows suit. `plan-issues`' "one card = one PR" rule gains a
  qualifier that a stack planned for one card counts as one PR (found in review: it
  would otherwise push big work into several cards instead of a stack).
- **Over the hard limits** (found in review): work past the 300-file or 4-layer
  limit stops at plan review for a card split via `/plan-issues`; it is never built
  as one oversized PR.

## Left to the builder

Exact sentence wording, test names and the order of edits.
