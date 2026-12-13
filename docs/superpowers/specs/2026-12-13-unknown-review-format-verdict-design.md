# Recognise CodeRabbit's current summary, and never pass a review we can't read

Issue: #161 (also folds in the #160 review nits). Size: a small change, so this is
the short design.

## Why

`reviewer_state.py` can report a final full review as `verdict: pass` with no open
findings while the review carries inline comments, architecture findings and
body-only findings. The PR then looks clean, and nothing asks for those findings
to be answered. Two things combine to cause it:

1. CodeRabbit's current review layout (`<!-- actionable-findings-layout:v1 -->`)
   matches neither `findings_pattern` nor `clean_pattern`, so the review is not a
   summary and the verdict falls back to open-thread counting.
2. The thread index (GraphQL `reviewThreads`) lags the review by seconds, so the
   count read right after submission is 0, which gives `pass`. And when the review
   has only architecture rows and body-only findings (no inline comments at all),
   there is never a thread to count.

The review's own `review` completion signal makes the review that can't be read
vouch for itself: it opens the window that lets it pass.

## Goals

- CodeRabbit's current layout is read correctly. This is **config only**: the
  `coderabbit` adapter in `.github/pr-reviewer.json`.
- **Vendor-neutral** script rules, so the next layout drift by any reviewer reads
  `findings` or `none`, never a false `pass`:
  - A bot review on a commit that is not a summary but carries top-level review
    comments reads `findings`, with the count taken from those comments.
  - A review that is not a summary and has no comments can't vouch for itself.
    Only a done reply or a check-run signal can make the head `pass`.
- The #160 review nits on `signal_outcome`'s skip follow-up.

## Non-goals

- No new adapter config field. The existing fields carry everything.
- No change to how the final-review or incremental outcome is decided
  (`finished` / `failed` / `pending`). Only the **verdict** changes.
- No change to `merge_gate.py` or `review_gate.py`. They already treat `findings`
  and `pass` alike for merge-readiness, and already check that every
  `unthreaded_findings` entry has a disposition.

## Anti-goals

- No CodeRabbit wording in `reviewer_state.py`.
- No downstream repo's name, paths or customer text in fixtures. The fixtures are
  redacted structures, modeled on 11 real reviews.

## Approaches (picked at read-back)

1. **Config for the wording, generic rules for unknown formats** (picked). The
   vendor quirks stay in `pr-reviewer.json` and `coderabbit.md`. The script gains
   two record-based rules that protect every adapter.
2. *Config only.* This fixes today's layout, but the next drift reintroduces the
   false `pass`. Rejected.
3. *A new per-adapter "unknown format policy" field.* This adds config surface for
   a rule that should always hold. Rejected.

## Design

### Config (`.github/pr-reviewer.json`, `coderabbit`)

- `findings_pattern` gains the inline header, keeping one capture group (patterns
  are case-insensitive):
  `(?:Actionable comments posted:\s*|Outside diff range comments \(|\*\*(?=\d+\s+actionable\s+comments?\s+inline\*\*))(\d+)`
  This matches `**2 actionable comments inline**` and the singular
  `**1 actionable comment inline**`.
- `unthreaded_finding_patterns` gains two entries, one finding per match:
  - architecture rows:
    `(?s)<!-- actionable-architecture-row:start -->(.*?)<!-- actionable-architecture-row:end -->`
  - body-only findings, under either `Additional comments: N` (a `<details>` per
    file) or `### Additional findings (N)`. Each entry ends in a
    `<!-- cr-comment:v1:<hash> -->` marker. The capture runs from the entry's own
    `<summary>` (one not opening with an icon `<picture>`) to that marker:
    `(?s)<summary>(?!<picture>)((?:(?!<summary>(?!<picture>)).)*?)<!-- cr-comment:v1:[0-9a-f]+ -->`

### Script (`reviewer_state.py`), vendor-neutral

1. **Top-level review comments decide an unreadable review.** `collect_state`
   reads the PR's review comments once (`GET /pulls/{n}/comments --paginate`, the
   same REST records as `/reviews/{id}/comments`, which are complete when the
   review is submitted). It counts the top-level ones (`in_reply_to_id` null) per
   `pull_request_review_id`. `review_verdict` takes that mapping:
   - With no summary on the commit, a sum above 0 over the live non-summary bot
     reviews on it gives `("findings", sum)`.
   - This applies inside or outside a finished window: the comments are findings
     either way.
   - Replies don't count, because CodeRabbit's reply-holder reviews carry only
     replies.
   - `carry_source` passes the mapping through, so a carried verdict obeys the
     same rule.
2. **A review can't vouch for itself.** `finished_windows` can be computed with
   the `review` signal off (a `review_signal=False` keyword: the adapter with
   `completion_signals.review` false). `collect_state` keeps two sets of windows:
   - **All windows** decide whether the head was reviewed, which is the entry to
     the thread fallback. So a review with only unthreaded findings still reads
     `findings` before the gate has `checks: read`.
   - **Vouching windows** (from replies and checks only) are the only ones that
     can turn that into `pass`: `review_verdict`'s window pass, `carry_source`, and
     the thread fallback's `pass`. A fallback `pass` with no vouching window and no
     finished check on the head becomes `none`.
   - With completion signals off (`[]`) the two sets are the same, and nothing
     changes.
3. **#160 nits**, in `signal_outcome` / `_follow_up`:
   - `_follow_up` takes `c.anchor >= cutoff`. A run that starts in the second the
     skip ends counts; the skip itself is excluded by its outcome.
   - Only a `not_reviewed` (skipped) first check opens the follow-up exception.
     An `ignored` (neutral, rate-limited) first check is back to `pending`, as
     before #160 (decided at read-back).
   - No time bound on the follow-up (decided at read-back). `_follow_up`'s
     docstring says why: the window already ends at the next request, and any
     later run on the same commit reviewed the code that was requested.

### Docs

- `references/reviewers/coderabbit.md`:
  - a section on the `actionable-findings-layout:v1` format: the header, the
    architecture rows, the two body-only headers, and the singular header;
  - the thread-index lag;
  - the two generic rules as they apply to CodeRabbit;
  - the corrected skip note: the follow-up run's outcome decides (`finished`,
    `failed`, or `pending` while it runs).
- `SKILL.md`: one line where `verdict` is described, saying that a review in a
  format the adapter doesn't recognise reads `findings` from its comments, or
  `none`.

### Tests

- Fixtures are redacted bodies with the real structure:
  - inline header plus rows;
  - rows plus `Additional findings` with no comments (today's false `pass`);
  - `Additional comments: N` with per-file entries;
  - the singular header.
- New and updated tests:
  - the config patterns;
  - `review_verdict` with comment counts (findings, replies ignored, inside and
    outside a window, carry);
  - an unreadable review with no comments → `none` with only the review signal,
    and → `pass` with a finished check;
  - `collect_state` routing for the new call;
  - the three #160 nit cases.

## Left to the builder

- Exact helper names and where the comment-count mapping is built.
- How existing `_gh_json` fakes route the new `pulls/{n}/comments` call. Today
  they return the issue comments for any path ending `/comments`, which yields no
  review-comment counts and so keeps the old tests' meaning. Make the routing
  explicit where a test depends on it.

## Stack

Stack: none - a single concern in one script, one config file and two docs, well
below the stack signals.
