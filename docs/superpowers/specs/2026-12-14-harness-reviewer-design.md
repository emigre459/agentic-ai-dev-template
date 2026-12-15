# Harness reviewer (#164): design

## Intent

A repo with no third-party reviewer app (the template runs `"active": null`) gets
only `resolve-pr-concerns`' optional Step 1b pre-pass today: no rounds, no record
on GitHub, no `review-gate` status. This adds a `harness` reviewer: the building
agent dispatches a fresh-context reviewer subagent in its own harness each round,
fixes or answers what it finds, and records every round as a marker comment where
`review-gate`, `merge_gate.py` and humans can see it. No agent-to-agent messaging,
and no GitHub traffic beyond the record. Epic #163; #165 (another vendor's CLI as
the reviewer) builds on this, and #166 verifies the epic's End-state.

**Goals**
- A local-only reviewer mode: every round runs on the developer's machine, the
  final full review included. The gates accept a final round on the current head
  as the review and never post a trigger or final-review comment for it.
- `local_review.py` records a round the agent already ran, as the existing
  `local-review:v1` marker comment.
- Only markers whose author has write access count.
- A `harness` adapter, its reviewer-subagent prompt and its no-subagent fallback.
- The template ships `"active": "harness"`; Step 1b is removed.

**Non-goals**: running another vendor's CLI (#165); messaging between agent
sessions; making `review-gate` a required check in the template's ruleset; any
change to the bot reviewers' (CodeRabbit, Bugbot) behavior.

**Anti-goals**: a green gate next to unanswered findings; a gate a non-writer can
turn green by posting a marker; regressions on the bot path (it must not change).

## Decisions (2026-12-14, with the user)

| Question | Options | Picked |
|---|---|---|
| Step 1b pre-pass | keep for `"active": null` / remove | **Remove**: `harness` is the no-app reviewer; `"active": null` now means no review at all, and the docs point to `harness` |
| Final round still has findings | (a) gate fails until every finding is answered / (b) advisory pass | **(a)** |
| How `harness` fits the config | (1) a new local-only adapter kind / (2) squeeze into the bot schema with placeholders / (3) a separate top-level `"harness"` section | **(1)**: the bot path stays untouched; (2) makes every bot branch learn to ignore it (where #141's gate bugs came from); (3) breaks "swapping reviewers is a config edit" and leaves #165 no home |
| Open PR #132 (#124 stack) also edits `resolve-pr-concerns/SKILL.md` | land #124 first / branch on top / proceed | **Proceed off `main`**; #164 merges first, and the #124 agent was told to rebase its stack onto `main` after it does |
| Release | | **minor** (new reviewer mode; template default reviewer changes) |
| PRs no writer's agent touches (Dependabot, App, agent-less human) | (a) document that each needs a recorded round, gate strict / (b) exempt dependency-bot PRs like the skills-update lane | **(a)** |

## Design

### 1. The local-only adapter kind (`.github/pr-reviewer.json`)

An adapter may set `"kind": "local"`. Absent `kind` means `"pr"`: today's bot
adapters, validated exactly as today. A local adapter is a different, short shape:

```json
"harness": {
  "kind": "local",
  "display_name": "Harness reviewer",
  "notes": null
}
```

- Allowed keys: `kind`, `display_name` (required), `notes` (optional, same rules
  as today). Any bot key (`check_name`, `trigger_comment`, `bot_logins`, patterns,
  `final_review_*`, `local_review`, `local_preflight`, `completion_signals`, ...) on
  a local adapter is a config error naming the key, so nobody half-configures one.
- `ReviewerAdapter` gains `kind: str = "pr"`. For a local adapter the bot fields
  hold inert values (empty logins/patterns, `None` comments); callers branch on
  `kind`, never on those values.
- Round caps come from the existing `review_rounds` block (no new keys):
  `max_local_before_final`, `max_local_after_final`,
  `local_rounds_per_change_request`.
- #165 later adds its per-developer CLI option to this adapter; nothing here
  presumes its shape.

### 2. Rounds, and the finding format

Two kinds of round, both run by the agent:

- **Incremental** (optional): a fresh-context review of the commits since the
  newest recorded round on this PR (on the first round, the whole PR diff).
- **Final** (required, on the head): a fresh-context review of the whole PR diff
  (`merge-base HEAD origin/<base>`..head).

Each round is recorded **after the agent has triaged its findings and before it
pushes any fix**, so the record's head is the PR head it reviewed. **Every finding
the reviewer returned is recorded** (my call): a false positive gets
`won't fix: not a bug - <why>`, never silently dropped, so the record shows the
reviewer's full output and the agent's answer to each. A head carries at most one
incremental round; a final round may be recorded again on the same head (to
correct a disposition), and the newest counted final round on the head is the one
that counts.

**The finding format** (fixed; #102's draft-pr-review can reuse it) is a JSON
array, one object per finding, the existing `LOCAL_FINDING_FIELDS` plus a
disposition:

```json
[{"severity": "should-fix", "path": "src/a.py", "line": 12,
  "title": "Off-by-one in the page loop", "body": "Failure scenario ...",
  "disposition": "fix"}]
```

- `severity`: `blocking` | `should-fix` | `question` | `nit` | `follow-up` (the
  labels #103 uses).
- `line`: an integer on the PR's new side, or `null` for a file-level finding.
- `disposition` (required when recording): `fix` (the agent will fix it; the
  head must move), `won't fix: <reason>`, or `follow-up: #<issue>`. Anything
  else is a usage error.
- A finding is **answered** when its disposition is `won't fix: ...` or
  `follow-up: #N`. A `fix` disposition is unanswered on the head it was
  recorded against: the fix lands on a later head.

### 3. Recording a round: `local_review.py --record`

New mode, alongside the unchanged command-run path:

```
local_review.py --repo o/r --pr N --record findings.json [--final] [--inline]
```

- Valid for a local adapter only; a `pr` adapter given `--record` is a usage
  error (64), and a local adapter run without `--record` returns a new status,
  `record_required` (64), with a detail pointing at `references/reviewers/harness.md`.
- Checks, in order: local HEAD is the PR head (the existing `head_mismatch` and
  API catch-up logic); the findings file parses and every finding is
  well-formed; an incremental round on a head that already has one is
  `already_reviewed`; the phase's budget allows it (`budget_spent`, incremental
  rounds only). No preflight: there is no allowance to read.
- Posts one PR comment: the existing marker plus a visible body listing each
  finding with its severity, `path:line`, title and disposition (capped at 30
  listed, as today). The marker record:
  `{"reviewer": "harness", "head", "base", "round", "phase", "final": bool,
  "findings": int, "open": int, "fresh_context": bool}`, where `open` counts
  unanswered findings and `fresh_context` is false with `--inline`.
- Prints the same JSON result shape and exit codes as today (`reviewed`,
  `already_reviewed`, `budget_spent`, `head_mismatch`, `failed` with
  `record_body` when the post fails), plus `record_required`.

**Budget for a local adapter** (my call). **A final round is never refused for
budget**: the gate is head-bound, so a cap on final rounds could strand a PR
whose head moved (a fix, a rebase) with no way to turn the gate green. The budget
caps only the optional **incremental** rounds: the phase flips to `after_final`
at the first counted final round; incremental rounds before it count against
`max_local_before_final`, and after it against `max_local_after_final` plus
`local_rounds_per_change_request` per human `CHANGES_REQUESTED` review submitted
after that first final round (the existing `change_requests_after` rule). What
stops a fix loop that never converges is the existing `max_fix_iterations` guard
in `resolve-pr-concerns` (the agent stops and asks the user), not a refused
record.

### 4. Writer-only markers

For a local adapter, a marker counts only when **all** hold: its record's
`reviewer` equals the adapter key, and its comment's author has `write` or
`admin` permission (`GET repos/{o}/{r}/collaborators/{login}/permission`;
`maintain` reads as `write`). Lookups are cached per login per run. A lookup
that fails (403/404/network) counts the marker as not a writer's (fail closed),
and the state reports `unverified_authors` so the gate description can say why.

Every consumer goes through the same filter: `reviewer_state.py` (and so
`review_gate.py` and `merge_gate.py`) and `local_review.py`'s budget (a
non-writer's markers can't eat the budget either). Bot adapters' local records
are not filtered (unchanged path; they don't decide the gate).

**PRs with no writer's agent behind them** (decided with the user: document it,
keep the gate strict). Dependabot / Renovate PRs, App-authored PRs outside the
opt-in skills-update lane, PRs a person pushes without an agent, and rounds
recorded under a bot account never get a counted round, so their gate stays red
until a writer's agent records one. No exemption lane. The README, the
`pr-reviewer-auto-trigger` rule and `harness.md` say so plainly: requiring
`review-gate` with `harness` means every PR needs a round recorded by a writer's
agent; dependency PRs get theirs when an agent lands them (`upgrade-deps`,
`resolve-pr-concerns`).

Threat model, stated in the notes: this stops a non-writer (a fork contributor,
a drive-by commenter) from faking a review. It doesn't stop a writer from
recording a review that never ran; the review is advisory, and human / CODEOWNERS
approval stays the real gate.

### 5. Reviewer state for a local adapter (`reviewer_state.py`)

`collect_state` branches on `kind == "local"` before any bot read: no thread
GraphQL query, no check-run read, no trigger or rate-limit logic. It reads the PR
(head, base, merge state) and its issue comments and reviews (REST, paginated),
applies the writer filter, and returns the same top-level keys agents and the
gates already read, with these values:

- `verdict`: from the head's final round: `pass` (open 0), `findings` (open > 0);
  `none` with no final round on the head.
- `open_findings`: `[]` (no threads); `unthreaded_findings`: `[]`.
- `needs_trigger`: false; `final_review_comment`: null;
  `final_review_outcome`: `finished` when the head has a counted final round,
  else `not_requested`; `needs_final_review`: the opposite; `rate_limit`: none.
- `local_review`: today's budget fields plus `kind: "local"`, `head_final`
  (`{round, findings, open, fresh_context}` or null) and `unverified_authors`.

### 6. The gates

`review_gate.py`: a local adapter's `gate_status` branch (the lanes, CODEOWNERS
and docs-only order in `_want` are unchanged):

- no final round on the head → `failure`, "<name>: no final round on <sha7>:
  record one with local_review.py --record --final";
- final round with `open > 0` → `failure`, "<name>: N finding(s) unanswered on
  <sha7>";
- else `success`, "<name>: final round on <sha7>, N finding(s) answered" (plus
  "(inline)" when `fresh_context` is false).
- `unverified_authors` non-empty and no counted final round → the failure
  description names the access check instead (so a token problem is visible).

The marker comment is an `issue_comment` event, which already triggers
`review-gate.yml`; no workflow change. The workflow runs `main`'s script and
config, so this PR can't exercise its own gate: the first live harness gate is
on the next PR (#166 verifies it).

`merge_gate.py`: the reviewer half for a local adapter reports the same two
blockers in the same words; no trigger or final-comment advice.
`wait_for_pr_checks.py`: a local adapter has no check to wait on, so it waits on
CI only (as with `"active": null`); `_check_names` skips local adapters.

### 7. The reviewer prompt and fallback (`references/reviewers/harness.md`)

The notes file holds:
- **The reviewer-subagent prompt**, harness-neutral (Claude Code's Agent tool,
  Codex or Cursor subagents, ...). The subagent gets only: the PR diff for the
  round's range, the issue body, and the repo's rules (`AGENTS.md`,
  `.agents/rules/`, the adapter notes) — never the building session's
  conversation. It must check each finding against the code before reporting it
  (read the file, trace the call, name the failure scenario), and it returns only
  the JSON array of §2 without dispositions.
- **The agent's loop**: dispatch → verify each finding itself (the existing
  `superpowers:receiving-code-review` discipline) → set dispositions → record →
  push fixes → next round; finish with a final round on the final head.
- **The fallback for a harness with no subagent tool**: run the same prompt
  inline, after re-reading only the diff, issue and rules, and record with
  `--inline` (`fresh_context: false`, shown in the record and the gate text).
- **The threat model and the advisory note** (§4), and how to switch to or from
  `harness` (the switching caveat the seam test requires).

### 8. Skill, rule and template changes

- `resolve-pr-concerns/SKILL.md`: remove Step 1b and every pointer to it; add a
  "Harness review rounds" section (the loop, statuses, budget, gate); the
  `"active": null` paragraph says there is no review at all and points to
  `harness`; Step 7's merge-ready bar covers a local adapter.
- `.agents/rules/shared/pr-reviewer-auto-trigger.md`: a local adapter takes no
  trigger or final-review comment; rounds run through `local_review.py --record`;
  the template ships `"active": "harness"`.
- `README.md`: the reviewer paragraph (template ships `harness`; how to switch to
  a reviewer app).
- `.github/pr-reviewer.json`: add the `harness` adapter; `"active": "harness"`.
- `tests/template/test_pr_reviewer_seam.py`: the per-adapter field and
  allow-list checks apply to `pr` adapters; local adapters get their own shape
  check; a guard that Step 1b is gone.
- `build-from-issue` needs no change: it already defers to `resolve-pr-concerns`.

### 9. Tests

Unit tests with injected `gh` / `git` (the existing `Deps` pattern), in the
existing files: loader (local shape accepted; each bot key rejected; `pr` default
unchanged), record mode (every status, disposition validation, budget phases,
one round per kind per head), writer filter (a non-writer's marker ignored, an
unverifiable author fails closed, cached lookups), `collect_state` local branch,
`gate_status` local branch (each description), `merge_gate` blockers,
`wait_for_pr_checks` with a local adapter, and the seam tests. `make pr_check`
passes.

### 10. Delivery

The plan carries the stack decision. Proposed: three layers, each green alone —
L1 the local-only kind end to end (loader, record mode, state, gates); L2
writer-only markers; L3 the `harness` adapter, prompt, docs, Step 1b removal and
the `"active"` flip.

## Risks

- **The Actions token and the permission endpoint.** GitHub's docs list the
  collaborator-permission endpoint under fine-grained PATs; it is widely called
  with the default workflow token, but this repo hasn't proven it. Fail-closed
  (§4) keeps a refusal from turning into a false green, and the gate text names
  it. The live test after merge checks it first; if refused, the remedy is a
  workflow permission or the comment's `author_association` as a documented,
  weaker fallback (a follow-up, not this PR).
- **Rebases need a new final round.** Unlike the bot local mode, the gate is
  head-bound, so a rebase or a merge from `main` needs another final round
  (within the after-final budget). Accepted: rounds are cheap, and the merge
  queue means branches rarely need catching up.

## Left to the builder

Function and module layout inside the scripts; exact gate description wording
within the meanings above (clipped as today); how the incremental round's range
is passed to the subagent; test names and fixtures.
