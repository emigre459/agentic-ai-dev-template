# Auto-review skip checks never answer a review request (#159)

Short design (small change). Card: #159, narrowed by its 2026-12-13 amendment
after #160 and #167.

## Intent

An agent opens a PR and posts the reviewer's full-review command seconds later. On
a repo with automatic reviews off, CodeRabbit posts a check run for the PR opening
(or push) that ends `skipped`, titled "Review skipped: automatic reviews are
disabled", a few seconds *after* the request. `reviewer_state.py` takes the
earliest check in the request's window as its answer, so until the requested run
starts, the request reads `failed` (`not_reviewed` for a trigger), and the review
gate tells the agent to wait 20+ minutes and re-post. That costs time and a second
request against the quota.

#160/#167 already fixed the case where the requested run follows the skip on the
same commit. What is left: **while the skip is the only check, the request should
read `pending`**, and a genuine skip of the request's own run must still read
`not_reviewed`/`failed`.

## Goals / non-goals

- Goal: an auto-review skip is not an answer to an explicit request, in either
  request kind (full review, trigger).
- Goal: vendor-neutral code; the CodeRabbit wording lives in its adapter config.
- Non-goal: changing how a skip that doesn't match is read (rate-limited or
  skipped runs of the request itself).
- Non-goal: telling auto-skips apart by timing.
- Anti-goal: a request that never gets its run reads `finished`. It must stay
  `pending` (the existing timeouts and the gate's wait still apply).

## Approaches

1. **Config pattern, flag on the event (chosen).** A new optional
   `auto_skip_pattern` on the `completion_signals` `check` entry. `check_events`
   marks a `not_reviewed` event whose title (check run) or description (status)
   matches with `auto_skip=True`. `signal_outcome` leaves marked events out of the
   request window, so the next check or a review decides, and with nothing else
   the request is `pending`. Keys on what the record says. The event's
   `outcome` stays `not_reviewed`, so nothing else that reads events changes.
2. **Config pattern, new outcome value (`auto_skipped`).** Same config, but a new
   outcome. Every reader of `CheckEvent.outcome` (the follow-up rule, the
   head-verdict check, `_classify`) would need checking for the new value. More
   surface for the same behavior.
3. **Timing heuristic.** Ignore a `not_reviewed` check that started within a few
   seconds of the head's push when the push predates the request. Rejected on the
   card: a guess on timestamps, and it can't tell an auto-skip from a fast genuine
   skip.

The card and the read-back picked the config pattern. Approach 1 over 2 is my call
for the reason given.

## Design

- **Loader** (`_load_check_signal`): accept `auto_skip_pattern`, optional, default
  none (no vendor default in code). When present it must be a non-empty string
  that compiles as a regex, or loading fails with the same error style as
  `not_reviewed_pattern`. `CheckSignalSpec` gains
  `auto_skip_pattern: re.Pattern[str] | None`. The default check
  (no `completion_signals` key) has none.
- **Events**: `CheckEvent` gains `auto_skip: bool = False`. It is set only when the
  event's outcome is `not_reviewed` and the pattern matches its text, so a
  finished, failed, neutral or running check is never marked.
- **Windows**: `signal_outcome` drops `auto_skip` events from the window's
  anchored checks before picking the earliest. They then neither decide nor close
  the window to reviews. This covers both request kinds and the ambiguity guard,
  since they all go through `signal_outcome`.
- **Config**: the CodeRabbit entry in `.github/pr-reviewer.json` adds
  `"auto_skip_pattern": "(?i)automatic reviews are disabled"`. Bugbot is unchanged.
- **Docs**: `coderabbit.md` (the observed skip note) and the README's
  `completion_signals` bullet describe the field. Downstream repos opt in by
  adding the field to their own `pr-reviewer.json`, as with #156.

## Tests (from the card)

- Request at T, auto-skip check at T+3s, nothing else → `pending` (full review)
  and `pending` (trigger), not `failed`/`not_completed`.
- Request at T, auto-skip at T+3s, own run `Finished` at T+100s → `finished`
  (still true; now via the filter rather than the #160 follow-up).
- Request at T, auto-skip at T+3s, a review submitted later in the window →
  `finished` (the skip no longer closes the window).
- A skip or rate-limit of the request's own run whose text doesn't match →
  `not_reviewed`/`failed` as today.
- Without `auto_skip_pattern`, the auto-skip still reads as a skip (opt-in).
- Loader: absent → `None`; invalid regex, empty string, non-string → error; the
  shipped CodeRabbit entry carries it.

## Left to the builder

Test placement (`tests/template/test_reviewer_state_signals.py`), helper names,
and docstring wording.
