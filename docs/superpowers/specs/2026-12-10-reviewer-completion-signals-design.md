# Reviewer completion signals: design

Issue: #156. Supersedes #155. Release: minor (v0.6.0).

## Intent

`reviewer_state.py` decides that a review round finished, and what it found, from
the reviewer's wording: a command reply matching `final_review_done_pattern` /
`incremental_review_*_pattern`, and a verdict from `clean_pattern` /
`findings_pattern` in the review body. CodeRabbit's v2 review harness broke all
three on a downstream consumer's repos (live since about 2026-12-06):

- It posts no "Full review finished" / "Review finished" reply. `final_review_outcome`
  and `incremental_review_outcome` stay `pending` forever, so `review-gate` never
  passes (downstream #3895, #3862).
- v2 review bodies open with `## Actionable comments` and carry no count. Neither
  verdict pattern matches, so `verdict` reads `none`.
- A clean v2 full review submits no review at all (downstream #3883). The only
  traces are the `CodeRabbit` check run (title `Finished`, summary `Result: Success -
  Review completed`) and an edit to the summary comment.

Observed on every sampled v2 full review: the `CodeRabbit` check run started about
20 s after the request, on the head at that time, and completed `success` about 10 s
after the review was submitted. In check-run mode CodeRabbit's docs say skipped
reviews end `skipped` and rate-limited ones `neutral`.

The fix judges completion from GitHub's own records rather than any vendor's prose,
so the next wording change at any vendor doesn't jam the gate again.

## Goals

- A review request (final or incremental) counts as finished when GitHub-native
  evidence shows the reviewer completed it, even with no reply.
- `verdict` is not `none` for a head the reviewer demonstrably reviewed, even when
  the review body matches no pattern.
- Downstream repos get the fix through the skills update alone, with no edit to
  their `.github/pr-reviewer.json`: the new signals are **on by default**.
- The mechanism names no vendor. Vendor specifics stay in adapter config and
  `references/reviewers/<key>.md`.

## Non-goals

- Per-vendor Python plugins. If a future vendor fits no signal type, a plugin hook
  can be added then.
- Re-deriving a finding count from v2 review bodies (the count comes from threads).
- Detecting CodeRabbit's "no files to review" (`no_changes`) without a reply.
- Changing `merge_gate.py`, round budgets, local review, or rate-limit handling.

## Anti-goals (a failure even if it "works")

- A CodeRabbit-only fix.
- Passing the gate on a review that did not run: a skipped, rate-limited, or
  cancelled check, or a check that belongs to another request.
- Changing any outcome where a terminal reply exists today. Existing suites pass
  unchanged.

## Approaches considered

1. **#155: a submitted summary review in the request's window finishes it.** It
   still keys on v1 body patterns (`_is_summary`), so it leaves #3862 `pending`. It
   can never finish a clean v2 review, which submits no review, and it fixes only
   the final path. Rejected.
2. **Per-vendor completion plugins** (`reviewers/<key>.py`). Flexible, but it runs
   repo-supplied code, splits the test corpus per vendor, and works against the
   read-only vendored skills. Deferred until some vendor needs it.
3. **Typed, config-declared completion signals with generic evaluators (chosen).**
   Each signal is a GitHub record type (check, review). Config supplies only
   identifiers and optional patterns.

Default-on vs opt-in: the user chose **default-on**, so a downstream CodeRabbit repo
is unblocked by the release without a config edit.

## Design

### Config: `completion_signals` (optional, per adapter)

The command reply is not a listed signal: it always applies when the adapter's
reply fields are set, exactly as today. `completion_signals` lists the extra
signals.

- **Absent:** the default `[{"type": "check"}, {"type": "review"}]`, where the
  default `check` reads check runs only (no commit statuses) and carries the
  generic `not_reviewed_pattern` `(?i)\b(?:skipped|rate[- ]limited)\b`.
- **`[]`:** no completion signals: replies alone decide completion, and the
  thread-count verdict fallback is off too: exactly the behavior before #156,
  completion and verdict alike. (See Amendments.)
- **Explicit list:** exactly those signals.

Signal types:

```json
{"type": "check",
 "name": "CodeRabbit",
 "sources": ["check_run"],
 "not_reviewed_pattern": "(?i)\\b(?:skipped|rate[- ]limited)\\b"}
{"type": "review"}
```

- `check.name` defaults to the adapter's `check_name`.
- `sources` is `["check_run"]` (the default), `["status"]`, or both. A commit
  status has no `skipped` or `neutral` state, and vendors post `success` on
  skipped and rate-limited heads. So statuses are read only when an adapter opts
  in, and then `not_reviewed_pattern` is required.
- `not_reviewed_pattern` (regex; it defaults to the generic pattern above) marks a
  terminal check whose title (check run) or description (commit status) says it
  ended without reviewing.
- Validation follows `load_reviewer`'s existing style: an unknown type or key, a
  bad regex, or a non-list fails loudly with the field path.

### What each signal reads

- **check:** the reviewer's check on a PR commit. A check run counts when its app
  slug is in `bot_logins` (either the `x` or the `x[bot]` form). A commit status
  counts when its creator login is in `bot_logins`. A check from any other app (for
  example a GitHub Actions job named the same) never counts. Outcome of a terminal
  check:
  - `success`, and its text does not match `not_reviewed_pattern` → **finished**
  - `failure` / `error` / `timed_out` → **failed**
  - `skipped`, `cancelled`, `stale`, or a text match on `not_reviewed_pattern` →
    **not reviewed**
  - `neutral` (rate limited) → **ignored**; the existing rate-limit handling speaks
  - not completed yet → **running**

  A check run is anchored by `started_at`. A commit status (only its latest state
  per context is read) is anchored by that state's `created_at`.
- **review:** a live (not dismissed) review by `bot_logins` with a non-empty body,
  anchored by `submitted_at`. An empty-body review holds thread replies and never
  counts. Outcome: **finished**.

### Which requests the signals apply to

Signals extend only the tracking that exists today:

- the final path, when `final_review_comment` is set;
- the incremental path, when the `incremental_review_*_pattern` fields are set.

A reviewer whose requests are untracked today (Bugbot: no final review, no reply
patterns) stays untracked: `not_tracked`, with no windows. Such a reviewer gains
only the verdict fallback (a finished check on the head). This keeps the blast
radius to the paths that broke.

### Which request a signal answers

A request's **window** runs from its comment's `created_at` to the next review
request of either kind (trigger or final-review comment), or stays open if it is the
newest. A signal belongs to the request whose window contains its anchor. This
replaces #155's "incremental trigger shares the window" guard, because a window now
ends at the next request of either kind.

Within a window the **earliest** anchored check decides the check signal, since the
request's own check starts within seconds. A later check in the same window (an
auto-review on a push, say) is ignored.

### Combining signals with replies (per request)

1. A reply that **produces an outcome today** decides exactly as today, and the
   signals are not consulted:
   - final: done → `finished`; failed → `failed`; a partial reply with a review in
     its window → `finished`;
   - incremental: every reply pattern (`finished`, `no_changes`, `failed`,
     `not_completed`).

   A request **refused for the rate limit** never ran: it stays `pending` (the
   rate-limit state tells the agent when to re-post), and signals in its window
   belong to other activity.
2. Otherwise the signals decide. That covers no reply at all, a non-terminal
   reply, and a final partial reply that today falls through to `pending` (that
   fall-through is the same jam as #3862 when v2's summary fails):
   - any signal **finished** → `finished`
   - else the check is **failed** → `failed`
   - else the check is **not reviewed** → `failed` for a final request,
     `not_completed` for an incremental one (both tell the agent to re-post, as the
     gate text already does)
   - else (running, ignored, or nothing yet) → `pending`

`final_review_outcome` keeps its rule: `finished` if any request finished, else the
newest request's outcome. `incremental_review` applies the same steps to the newest
trigger. Its existing "verdict-bearing review since the trigger" path stays as is,
after the reply and before the signals.

### Finished windows and the verdict

`finished_windows` also emits `(request, completion time)` for every request a
signal finished. The completion time is the review's `submitted_at` or the check's
completion time, capped at the next request.

`review_verdict` keeps its pattern path. Its fallback (no pattern-matching summary
on the head) treats the head as **reviewed** when either:

- a bot review on the head lies in a finished window (the existing path), or
- a **check** signal for the head SHA itself ended `finished`, requested or not. A
  finished reviewer check on a commit means the reviewer reviewed that commit.

When the fallback says reviewed, the verdict comes from GitHub data: `findings`,
counted as open reviewer threads (`open_findings`) plus `unthreaded_findings` on the
head, when that is positive, else `pass`. Before this change the fallback always
returned `pass`. The gate treats `pass` and `findings` alike, so only agent-facing
narration and the count change.

### Fetching

`collect_state` already reads reviews, issue comments, threads and head statuses.
Add one GraphQL query that returns, for a set of candidate SHAs, the reviewer
checks: `checkSuites { app { slug } checkRuns(filterBy: {checkName}) {...} }` and
`status { contexts {...} }`. Candidate SHAs are the PR's commits (the newest 30; see Amendments),
plus every bot review's `commit_id`, plus reviewed SHAs parsed from bot summaries.
These cover commits that a rebase removed from the PR. Batch with aliases, one
call. The script stays stdlib-only (the gate runs it with bare `python3`).

**Permission.** Reading check runs needs `checks: read`. The gate workflow's token
today has only `contents` / `pull-requests` / `issues: read` and `statuses: write`.
The template adds `checks: read`. When the check query is refused (a downstream
workflow copy without the permission), the script **drops the check signal and
says so**: `collect_state` reports `check_signal` as unavailable with the error and a remedy, and
the gate logs a `::warning::`. It never fails the gate on it, and it catches only
that refusal, never a blind except. The `review` signal needs no new permission. So
the skills update alone unblocks a downstream full review with findings. A clean
review there (no review submitted) waits until that repo's workflow gains
`checks: read`. An agent running the script with its own credentials sees the
check either way.

Residual gap, accepted and documented: a clean full review on a commit that a
force-push later dropped, and that no review or summary names, is no longer found.
The request then reads `pending` and the agent re-requests once.

### Gate workflow: `.github/workflows/review-gate.yml`

- Add `checks: read` to the workflow permissions.
- Add the trigger `check_run: types: [completed]`.
- Add a job condition that skips check runs from `github-actions` (the template's
  own CI), so every CI job completing doesn't recompute the gate.
- Take the PR from `github.event.check_run.pull_requests[0].number`. When it is
  empty (a fork PR, a branch push), skip the run; the 30-minute cron heals it (see
  Amendments).
- Update `tests/template/test_review_gate_workflow.py` to guard the new trigger,
  the filter and the new permission.

Downstream copies of this workflow are not updated by the skills update. Without
the trigger, a clean review is picked up by the 30-minute cron sweep. Findings
reviews still re-run the gate on `pull_request_review`. That can land about 10 s
before the check completes, so the `review` signal is what finishes it promptly.

### Telling downstream repos about the workflow change

A skills update never rewrites `review-gate.yml`, so `checks: read` and the
`check_run` trigger reach a downstream repo only when someone edits its copy. No
Actions setting is involved. Per GitHub's workflow syntax docs, a workflow's
`permissions:` key adjusts the repo or org default, and an org can only restrict
*write* access, so `checks: read` is granted by the file alone. Three channels say
so:

- **README:** a recopy note in the review-gate section, modeled on the existing
  `skills-update.yml` one ("Recopy at the first release after v0.4.1…"). It covers
  the first release after v0.5.1: add `checks: read` and the `check_run` trigger,
  with its filter and the PR-number expression, or recopy the file. Without them,
  clean reviews are seen only by agents, not by the gate.
- **At runtime:** when the check query is refused, `collect_state` reports
  `check_signal: {"state": "unavailable", "error": …, "remedy": …}`. The remedy
  names the workflow file and the missing permission. The gate's `::warning::`
  prints the same remedy, so the fix shows up where the symptom does.
- **Release notes:** the PR body carries a "Downstream action" section, and the
  release summary repeats it.

### Shipped config and docs

- `.github/pr-reviewer.json`, CodeRabbit adapter: explicit `completion_signals`
  with a `check` carrying `not_reviewed_pattern` for its skipped and rate-limited
  wording, plus `review`. The Bugbot adapter gets nothing new (it uses the
  default).
- `references/reviewers/coderabbit.md`: the v2 behavior (no reply, the new layout,
  a check run rather than a commit status, `Finished` title), and the signals.
- `SKILL.md`: refine "the reviewer's check is not evidence of a review". The check
  alone still isn't. A check matching the adapter's completion signal (the
  reviewer's app, finished, anchored to a request or to the head) is.
- `README.md` (`.github/pr-reviewer.json` section): document `completion_signals`,
  the default, and `[]`.
- Module and function docstrings in `reviewer_state.py`.
- downstream #3895 gets an amendment listing the downstream changes we
  recommend: `checks: read` (required for clean reviews), the `check_run` trigger,
  and the explicit CodeRabbit signals.

### Tests (test-first; fixtures, no network)

Shapes taken from live data:

- #3862: a request with no reply, then a v2 findings review → `finished`, and the
  verdict comes from threads.
- #3883: a request with no reply, then a finished check and no review →
  `finished`; a head with a finished check and no review → `pass`.
- Rate-limited (`neutral`), skipped, and not-reviewed-text checks → not finished.
- Commit statuses are ignored unless `sources` opts in; with the opt-in, a `success`
  status reading "Review skipped" → not reviewed.
- A refused check query → `check_signal.state == "unavailable"`, with a remedy; the review signal still
  finishes a findings review.
- A partial final reply with no v1 summary, plus a finished check → `finished`.
- Bugbot: untracked requests stay `not_tracked`; a finished check on the head → the
  verdict fallback.
- A check that started before the request, or after the next request → ignored.
- A check from another app with the same name → ignored.
- The earliest check in the window decides.
- Every terminal-reply case behaves as before, with and without signals present.
- `completion_signals: []` reproduces today's completion decisions.
- Config validation errors.
- The incremental path, through the same cases.

### Stack

`Stack: none` - one mechanism inside one module plus small config, workflow and
doc edits, under the stack signals (well below 2k production lines). It doesn't
split into layers that are each green on their own.

## Left to the builder

- The internal structure (a normalized "signal event" type is suggested), helper
  names, and the exact GraphQL shape, within the stdlib-only constraint.
- How `review_verdict` reports that its result came from the fallback.
- Fixture layout and helper reuse in `tests/template/test_reviewer_state*.py`.

## Amendments during the build

Rulings made while implementing, each recorded with its reason in the build ledger.
They override the sections above where they differ.

- **Cross-command ambiguity.** Signals do not decide a request when the request just
  before it is of the other kind and still unanswered at this request's start, or
  when a reply in this request's window matches the other command's patterns. The
  request stays `pending`, and `collect_state` reports `final_review_ambiguous` /
  `incremental_review_ambiguous` so the agent and the gate say to re-post the same
  command, which always breaks the tie.
- **A check that did not review closes its window.** When the earliest check in a
  window ended failed, not reviewed or neutral, only reviews submitted by that
  check's completion count; its outcome decides.
- **In-flight runs keep their reviews.** A review does not count for a window while
  a reviewer check on its commit that started before the window was still running.
- **Incremental reviews are judged on the head.** The trigger's own window counts
  only reviews and checks on the head commit; the ambiguity guard sees all commits.
- **Query budget.** The checks query reads the newest 30 PR commits (plus aliases
  for SHAs reviews or summaries name), `checkSuites(last: 5)` and
  `checkRuns(last: 5, checkType: ALL)` filtered by check name: about 5 GraphQL
  points, against the gate token's 1,000 points an hour.
- **No-PR check runs are skipped** by the workflow (above), not swept.
- **Verdict fallback whenever signals are on.** The thread-count verdict applies to
  every adapter whose `completion_signals` is not `[]`, Bugbot included through the
  defaults: a summary-less reviewed head reads `findings`/N (open bot threads) or
  `pass`. `[]` turns it off too, so `[]` reproduces pre-#156 behavior.
- **Refusal.** `FORBIDDEN` also counts as the `checks: read` refusal. A live probe
  showed a public repo's token reads check runs without `checks: read`; a private
  repo's refusal shape is verified during the downstream rollout.
