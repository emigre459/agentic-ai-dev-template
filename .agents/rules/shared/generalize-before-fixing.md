---
description: Before planning work, filing a card or writing a fix, check it against four principles (PRs that merge independently, fix the rule not the instance, specifics at their source, the right fix when it is small) so fixes generalize instead of patching one case
alwaysApply: true
---

# Generalize before fixing

Agent-filed cards and fixes tend to be narrow: deep in one subsystem, aimed at the
case in hand, blind to the rest of the codebase. These principles make generalizing
the default. Each one comes from a failure that kept recurring until the fix moved up
a level.

## The principles

1. **Build so separate PRs can merge independently.** Avoid shared append-at-the-end
   lists, hand-incremented counters and tests that assert exact counts. Use one file
   per unit or sorted entries, and test the rule rather than the count. When planning
   an epic of similar cards, name the file each card would edit; if several would
   append to the same list or counter, make the first card restructure it.
   - *Case:* five similar PRs each appended an entry to the same registry list and
     bumped the same count assertion. Nine of ten pairs conflicted, and every merge
     reset the others' approvals. Separately, two open PRs both bumped a
     hand-incremented version constant to the same number.
2. **Fix the rule, not the instance.** When a finding comes in, name the rule it
   breaks and look for every place that rule lives. Fix the finding in hand. On the
   second similar finding, propose the fix in one shared place: in this PR if it
   touches only files the PR already changes, otherwise as a follow-up card.
   - *Case:* about 20 review fixes on one module each restated the same invariant
     ("resolve a name to exactly one record, whatever the order") for a different
     item kind. One shared resolver would have closed them all.
3. **Keep specifics at their source.** A vendor's or integration's format belongs in
   the adapter that owns it; a per-customer or per-deployment exception belongs in
   that deployment's config. A shared step never hard-codes one source's format or
   copies a fact another module owns.
   - *Case:* a shared step hard-coded one upstream's naming format while the
     upstream module emitted a different one, so the match silently never fired.
4. **Prefer the right fix when it costs at most one or two cards' worth of work**
   (amend an existing card before adding one). "Fastest path" usually means fastest
   to build, not cheapest overall.
   - Match on structure, not names, when the structure already holds the answer.
   - Prefer logic that handles inputs you haven't seen over special cases fit to the
     examples in hand.

## Checklist before filing a card or writing a fix

- What rule does this break, and where else does that rule live?
- Would two PRs like this one conflict?
- Does a step outside its owner now encode one vendor's, customer's or deployment's
  specifics?
- Is the quick option quick only to build?
- Would this work on an input we haven't seen yet?

If an answer points at a broader fix, propose it to the user (a card goes under an
epic, per `no-orphan-issues.md`), or say in the card's out-of-scope bullet why the
narrow fix is right for now. A broader fix found in the middle of a PR goes in a
follow-up card, so the PR stays reviewable, unless it blocks the PR in hand.

Pairs with `fail-hard-not-warn.md`: when one module consumes another's format, make a
mismatch raise rather than silently match nothing.
