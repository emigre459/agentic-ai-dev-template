# Reviewer Completion Signals Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `reviewer_state.py` counts a review request as finished, and a head as
reviewed, from GitHub records (the reviewer app's check run, a non-empty bot review)
when the reviewer's reply or prose patterns are missing, for any vendor.

**Architecture:** The adapter gains a parsed `completion_signals` (default-on). Pure
functions turn the reviewer's checks into normalized `CheckEvent`s and decide each
request's window from them and from reviews. The final-review, incremental and
finished-window paths consult them only where no reply decides. `collect_state`
fetches the checks in one GraphQL query and degrades when `checks: read` is missing.
The gate workflow gains the permission and a `check_run` trigger.

**Tech Stack:** Python 3 stdlib only in `reviewer_state.py` / `review_gate.py` (the
gate runs them with bare `python3`); pytest; `gh` CLI; GitHub Actions YAML.

**Spec:** `docs/superpowers/specs/2026-12-10-reviewer-completion-signals-design.md`

**Stack: none** - one mechanism inside one module plus small config, workflow and
doc edits, well under the stack signals. It doesn't split into layers that are each
green on their own.

## Global Constraints

- `reviewer_state.py` and `review_gate.py` stay stdlib-only. No new dependency.
- Tests never reach the network: fixtures and the `_gh_json` fake only. Never copy
  data from downstream private repos into fixtures; use synthetic shapes that mirror
  them (bodies such as `## Actionable comments`, the check title `Finished`).
- Catch narrowly: only `subprocess.CalledProcessError` whose stderr matches
  `Resource not accessible by integration` or `HTTP 403`, and re-raise anything else.
- The default signals, when the field is absent: `check` (sources `["check_run"]`,
  name = the adapter's `check_name`, `not_reviewed_pattern`
  `(?i)\b(?:skipped|rate[- ]limited)\b`) plus `review`. `[]` turns them off.
- A reply that produces an outcome today produces the same one. The existing tests'
  assertions don't change. A helper may grow a route, as `_fake_gh` does in Task 6.
- A request's signal window runs from its comment's `created_at` to the next
  request comment of *either* kind (exact `trigger_comment` or
  `final_review_comment`), or stays open if it is the newest. Reply windows keep
  today's bounds.
- No vendor name in `reviewer_state.py`, `review_gate.py` or the template's
  `review-gate.yml`.
- The script never fails the gate when it cannot read checks. It reports
  `check_signal.state == "unavailable"` with `error` and `remedy`.
- Gates: `make machinery_lint` and `make machinery_tests` are green after every task.

## Review Focus

- A check run with `startedAt: null` (queued), or still `IN_PROGRESS` → running,
  never finished. When both `startedAt` and `completedAt` are null it has no anchor
  and is ignored. (Task 2)
- A bot review whose body is only whitespace or HTML comments → not a `review`
  signal; it holds thread replies. (Task 3)
- A check that started inside a request's window but completed after the next
  request → it still answers the request it started in. (Task 3)
- A SHA that is both a PR commit and a review's `commit_id` → queried once, and its
  events aren't duplicated. A PR with more than 100 commits still finds checks on
  SHAs that bot reviews or summaries name. (Task 6)
- A `check_run` event with an empty `pull_requests` array → the workflow falls
  through to `--all-open` and never errors. (Task 7)

---

### Task 1: Parse `completion_signals` into the adapter

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/reviewer_state.py` (new types
  near `LocalReviewSpec`; the `ReviewerAdapter` field; parsing in `load_reviewer`)
- Modify: `.github/pr-reviewer.json` (CodeRabbit adapter only)
- Test: `tests/template/test_reviewer_state_signals.py` (new; load the script by path
  the way `test_reviewer_state.py` does, reusing its `_write` / `_config_with`
  pattern by copying the two small helpers)

**Interfaces:**
- Produces:
  - `class CheckSignalSpec(NamedTuple): name: str; sources: frozenset[str]; not_reviewed_pattern: re.Pattern[str]`
  - `class CompletionSignals(NamedTuple): check: CheckSignalSpec | None; review: bool`
  - `NO_SIGNALS = CompletionSignals(None, False)`
  - `DEFAULT_NOT_REVIEWED = r"(?i)\b(?:skipped|rate[- ]limited)\b"`
  - `ReviewerAdapter.completion_signals: CompletionSignals = NO_SIGNALS`, the last
    field. Direct construction gets "off"; `load_reviewer` sets the real value.
  - `def _load_completion_signals(path: Path, key: str, raw: Mapping[str, Any]) -> CompletionSignals`

- [ ] **Step 1: Write failing tests**
  - `test_absent_field_gives_default_check_and_review`:
    `sig.check.name == adapter.check_name`, `sig.check.sources == frozenset({"check_run"})`,
    `sig.check.not_reviewed_pattern.search("Review skipped")`, and `sig.review is True`.
  - `test_empty_list_turns_signals_off`: `== NO_SIGNALS`.
  - `test_explicit_list_is_taken_as_is`: `[{"type": "review"}]` → `check is None` and `review is True`.
  - `test_status_source_requires_not_reviewed_pattern`: `{"type": "check", "sources": ["status"]}`
    with no pattern → `ValueError` mentioning `completion_signals`.
  - `test_invalid_entries_fail_loudly` (parametrized): not a list; unknown `type`;
    an unknown key in a check; `sources: []`; `sources: ["bogus"]`; a bad regex;
    a duplicate type. Each raises `ValueError` naming
    `reviewers.<key>.completion_signals`.
  - `test_shipped_coderabbit_declares_check_and_review` and
    `test_shipped_bugbot_uses_the_default`: both via `load_reviewer(key=...)`.
- [ ] **Step 2: Run** `uv run pytest tests/template/test_reviewer_state_signals.py -q`
  and expect it to fail (`AttributeError` / `ImportError` on the new names).
- [ ] **Step 3: Implement.** In `.github/pr-reviewer.json`, give `coderabbit`
  `"completion_signals": [{"type": "check", "name": "CodeRabbit", "sources": ["check_run"], "not_reviewed_pattern": "(?i)\\b(?:skipped|rate[- ]limited)\\b"}, {"type": "review"}]`.
  Leave `bugbot` without the field.
- [ ] **Step 4: Run** the new file plus `uv run pytest tests/template -q`; all pass.
- [ ] **Step 5: Commit** `Parse reviewer completion signals from the adapter config (#156)`
  and push.

### Task 2: Normalize the reviewer's checks into `CheckEvent`s

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/reviewer_state.py`
- Test: `tests/template/test_reviewer_state_signals.py`

**Interfaces:**
- Consumes: `CheckSignalSpec`, `ReviewerAdapter.bot_logins` (Task 1).
- Produces:
  - `class CheckEvent(NamedTuple): sha: str; source: str; anchor: str; completed_at: str | None; outcome: str`.
    `outcome` is one of `"finished" | "failed" | "not_reviewed" | "ignored" | "running"`.
  - `def check_events(commits: Iterable[Mapping[str, Any]], adapter: ReviewerAdapter) -> list[CheckEvent]`.
    The input is GraphQL `Commit` nodes shaped
    `{"oid", "checkSuites": {"nodes": [{"app": {"slug"}, "checkRuns": {"nodes": [{"name", "status", "conclusion", "startedAt", "completedAt", "title"}]}}]}, "status": {"contexts": [{"context", "state", "description", "createdAt", "creator": {"login"}}]} | null}`.
    Dedupe by `(sha, source, anchor)`.

- [ ] **Step 1: Write failing tests** (a helper `_commit(oid, runs=(), contexts=(), slug="coderabbitai")` builds the nodes):
  - Check run `COMPLETED`/`SUCCESS`, title `Finished` → `finished`, `anchor == startedAt`.
  - `FAILURE`, `TIMED_OUT` → `failed`. `SKIPPED`, `CANCELLED`, `STALE` → `not_reviewed`.
    `NEUTRAL` → `ignored`. `IN_PROGRESS` / `QUEUED` → `running`.
  - `SUCCESS` with title `Review skipped: draft` → `not_reviewed`.
  - App slug `github-actions` with the same check name → no event. Slug `coderabbitai`
    matches `bot_logins` containing `coderabbitai[bot]`.
  - Another check name → no event.
  - `startedAt: null, completedAt: "…"` → anchor `completedAt`. Both null → no event.
  - Statuses: ignored unless `"status" in spec.sources`. When opted in, a creator in
    `bot_logins` with `SUCCESS` + description `Review rate limited` → `not_reviewed`,
    `SUCCESS` + `Review completed` → `finished`, `PENDING` → `running`,
    `ERROR`/`FAILURE` → `failed`, and the anchor is `createdAt`. A creator not in
    `bot_logins` → no event.
  - Signals off (`check is None`) → `[]`.
  - The same commit node twice → one event.
- [ ] **Step 2: Run** the file and expect it to fail.
- [ ] **Step 3: Implement `check_events`.** Compare enums upper-cased, and apply
  `not_reviewed_pattern` to the title or description only on a success.
- [ ] **Step 4: Run** the file plus `uv run pytest tests/template -q`; all pass.
- [ ] **Step 5: Commit** `Read the reviewer's check runs as completion events (#156)`
  and push.

### Task 3: Decide a request's window from signals; wire the final full review

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/reviewer_state.py`
  (`_classify`, `final_review_outcome`, `finished_windows`, plus the new helpers)
- Test: `tests/template/test_reviewer_state_signals.py`

**Interfaces:**
- Consumes: `CheckEvent`, `CompletionSignals` (Tasks 1–2); `_requests`, `_live`.
- Produces:
  - `class SignalResult(NamedTuple): outcome: str; at: str | None`. `outcome` is
    `"finished" | "failed" | "not_reviewed" | "pending"`.
  - `def request_starts(comments: Sequence[Mapping[str, Any]], adapter: ReviewerAdapter) -> list[str]`:
    sorted creation times of every exact trigger or final-review comment.
  - `def signal_outcome(start: str, end: str | None, reviews: Sequence[Mapping[str, Any]], checks: Sequence[CheckEvent], adapter: ReviewerAdapter) -> SignalResult`.
    With `review` on, a live bot review in `[start, end)` whose body has text left
    after stripping `<!--…-->` and whitespace → `finished`, `at` = its
    `submitted_at`. The earliest check event with anchor in `[start, end)` decides:
    `finished` → `finished` (`at` = `completed_at`); `failed` → `failed`;
    `not_reviewed` → `not_reviewed`; `ignored`/`running` → `pending`. A review
    finish beats the check. With no signals → `pending`.
  - New keyword parameter `checks: Sequence[CheckEvent] = ()` on
    `final_review_outcome(...)` and `finished_windows(...)`.
    `finished_windows(comments, adapter, reviews=(), checks=())` also gains `reviews`.

- [ ] **Step 1: Write failing tests** (reuse the CodeRabbit comment shapes: the
  request `@coderabbitai full review`, the reply marker, `_FULL_DONE` /
  `_FULL_FAILED` / `_IN_PROGRESS` / `_NOT_COMPLETED` text copied from
  `test_reviewer_state.py`):
  - `#3862` shape: a request, no reply, then a live review with body
    `<!-- coderabbit-ai-generated:v1 -->\n\n## Actionable comments\n…` → `finished`.
  - `#3883` shape: a request, no reply, no review, a `finished` check anchored 20 s
    after → `finished`. The same with a `running` check → `pending`.
  - The check is `not_reviewed` → `failed`; `failed` → `failed`; `ignored`
    (rate limited) → `pending`.
  - A check anchored before the request → `pending`. A check anchored after a later
    incremental trigger → it doesn't answer the final request (`pending`).
  - Two checks in the window, the earliest `not_reviewed` and a later `finished` →
    `failed` (the earliest decides).
  - A check anchored in the window that completed after the next request → still
    `finished` (Review Focus).
  - A review whose body is `"  <!-- x -->\n "`, or an empty or dismissed review →
    `pending` (Review Focus).
  - A reply decides as today: `_FULL_FAILED` reply plus a finished check → `failed`;
    `_IN_PROGRESS` reply plus a finished check → `finished` (non-terminal hands
    over); a `_NOT_COMPLETED` reply with no v1 summary plus a finished check →
    `finished`; a rate-limit-refused reply plus a finished check → `pending`.
  - `completion_signals: []` → every case above gives today's result.
  - `finished_windows` with a `#3883` check → contains `(request, check.completed_at)`.
    A review finish → `(request, review.submitted_at)`. Both are capped at the next
    request's time.
- [ ] **Step 2: Run** the file and expect it to fail.
- [ ] **Step 3: Implement.** In `_classify`, keep the reply logic. Take
  `signal_end` (the next start from `request_starts` after `start`, or `None`) and
  `checks`. Consult `signal_outcome` only when no reply produced
  `finished`/`failed`, and not when the reply was refused for the rate limit.
  `not_reviewed` → `failed`. In `finished_windows`, for each tracked command and
  each start without a done reply, append `(start, min(at, next start))` when
  `signal_outcome` is `finished`.
- [ ] **Step 4: Run** the file plus `uv run pytest tests/template -q`; all pass, and
  `test_reviewer_state.py` passes unchanged.
- [ ] **Step 5: Commit** `Finish a full review from GitHub signals when no reply decides (#156)`
  and push.

### Task 4: Wire the incremental review

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/reviewer_state.py` (`incremental_review`)
- Test: `tests/template/test_reviewer_state_signals.py`

**Interfaces:**
- Consumes: `signal_outcome`, `request_starts` (Task 3).
- Produces: `incremental_review(comments, adapter, reviews=(), head_sha=None, checks: Sequence[CheckEvent] = ())`
  with unchanged return type. Order: reply patterns, then
  `_verdict_review_since` (as today), then `signal_outcome` over
  `[newest trigger, next request or None)`. The signal mapping: `finished` →
  `"finished"` with `replied_at` = `at`; `failed` → `"failed"`; `not_reviewed` →
  `"not_completed"`; else `"pending"`. An adapter with no incremental patterns still
  returns `not_tracked` (so Bugbot is untouched).

- [ ] **Step 1: Write failing tests:**
  - A trigger, no reply, a v2 review → `finished`, `replied_at` = the review time.
  - A trigger, no reply, a `finished` check → `finished`; a `not_reviewed` check →
    `not_completed`; a `failed` check → `failed`.
  - A reply `_INCREMENTAL_DONE` plus a `failed` check → `finished` (the reply wins).
  - The Bugbot adapter with a trigger and a finished Cursor Bugbot check →
    `not_tracked`.
- [ ] **Step 2: Run** and expect it to fail.
- [ ] **Step 3: Implement** per the Interfaces.
- [ ] **Step 4: Run** the file plus `uv run pytest tests/template -q`; all pass.
- [ ] **Step 5: Commit** `Finish an incremental review from GitHub signals when no reply decides (#156)`
  and push.

### Task 5: Verdict from GitHub data when no summary pattern matches

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/reviewer_state.py`
- Test: `tests/template/test_reviewer_state_signals.py`

**Interfaces:**
- Consumes: `CheckEvent`, `_is_summary`, `_on_head`, `_live` (existing).
- Produces:
  - `def head_reviewed_without_summary(reviews: Sequence[Mapping[str, Any]], head_sha: str, adapter: ReviewerAdapter, windows: Sequence[tuple[str, str]], checks: Sequence[CheckEvent]) -> bool`.
    It is true when no live bot review on the head passes `_is_summary`, and either
    a live bot review on the head lies inside a window, or a check event on
    `head_sha` has outcome `finished`.
  - `def thread_verdict(open_count: int) -> tuple[str, int]`: `("findings", n)` when
    `n > 0`, else `("pass", 0)`.
  - `review_verdict` is unchanged. Task 6's `collect_state` applies the fallback.

- [ ] **Step 1: Write failing tests:**
  - A v2 findings review on the head in a window → `True`. A finished check on the
    head with no review (#3883) → `True`. A finished check on another SHA → `False`.
    A `not_reviewed` check on the head → `False`. A v1 summary matching
    `clean_pattern` on the head → `False` (the pattern path owns it).
  - `thread_verdict(0) == ("pass", 0)` and `thread_verdict(3) == ("findings", 3)`.
- [ ] **Step 2: Run** and expect it to fail.
- [ ] **Step 3: Implement** both functions.
- [ ] **Step 4: Run** the file plus `uv run pytest tests/template -q`; all pass.
- [ ] **Step 5: Commit** `Judge a reviewed head's verdict from its threads when no pattern matches (#156)`
  and push.

### Task 6: Fetch checks in `collect_state`; degrade without `checks: read`; gate warning

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/reviewer_state.py` (`collect_state`, a new fetcher)
- Modify: `.agents/skills/resolve-pr-concerns/scripts/review_gate.py` (the per-PR
  status path, where `collect_state` is called)
- Modify: `tests/template/test_reviewer_state.py` (`_fake_gh` only: route a GraphQL
  call whose query contains `checkSuites` to `{"data": {"repository": {"pullRequest": {"commits": {"nodes": []}}}}}`
  before the existing `"graphql"` branch). Apply the same route to any other
  `_fake_gh`-style fake that `grep -rn '"graphql" in args' tests/template` finds.
- Test: `tests/template/test_reviewer_state_signals.py`, `tests/template/test_review_gate.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `def fetch_check_events(repo: str, pr: int, adapter: ReviewerAdapter, extra_shas: Iterable[str]) -> tuple[list[CheckEvent], dict[str, Any]]`.
    It makes one `gh api graphql` call: `pullRequest.commits(last: 100)` nodes plus
    one `object(oid:)` alias per extra SHA not among them (at most 50, newest
    first), using a shared `Commit` fragment. The fragment includes `status` only
    when `"status" in sources`.
    It returns the events and `check_signal`:
    - `{"state": "off"}` when `completion_signals.check is None` (and makes no call);
    - `{"state": "available"}`;
    - `{"state": "unavailable", "error": <first stderr line>, "remedy": "Add `checks: read` to the permissions of .github/workflows/review-gate.yml so the gate can read the reviewer's check runs."}`
      on the narrow refusal.
  - Extra SHAs: every bot review's `commit_id`, plus `_reviewed_sha` of every bot
    review body and every bot issue comment when `summary_in_issue_comments`.
  - `collect_state` passes `checks` to `final_review_outcome`,
    `incremental_review` and `finished_windows`. Right after `review_verdict`, and
    before the two carry steps: when `verdict in ("none", "pass")`, `count == 0`, and
    `head_reviewed_without_summary(...)` holds, it sets
    `verdict, reported_finding_count` from
    `thread_verdict(len(open_findings) + len(unthreaded_findings))`. That function
    is false whenever a pattern summary is on the head, so a pattern verdict is never
    overridden. Compute `open_findings` / `unthreaded_findings` before this step. It
    adds `"check_signal"` to the returned dict.
  - `review_gate.py` prints `::warning::<remedy>` to stdout once per PR when
    `state["check_signal"]["state"] == "unavailable"`.

- [ ] **Step 1: Write failing tests** (a local fake `_gh_json` that answers the
  checks query with commit nodes, or raises
  `subprocess.CalledProcessError(1, ["gh"], stderr="GraphQL: Resource not accessible by integration (repository.pullRequest.commits.nodes.0.commit.checkSuites)")`):
  - `collect_state` on a #3883-shaped PR (a request, no reply, no review, a finished
    check on the head) → `final_review_outcome == "finished"`, `verdict == "pass"`,
    `check_signal == {"state": "available"}`.
  - The #3862 shape with one open bot thread → `final_review_outcome == "finished"`,
    `verdict == "findings"`, `reported_finding_count == 1`.
  - The refusal → `check_signal["state"] == "unavailable"`, `remedy` mentions
    `checks: read`, and a #3862-shaped PR still reads `finished` (the review signal).
  - Any other `CalledProcessError` (stderr `HTTP 502`) → propagates.
  - A SHA that is both a PR commit and a review `commit_id` → one alias at most, and
    no duplicate events (Review Focus).
  - Signals off → no checks query issued (assert on the recorded calls).
  - `test_review_gate.py`: an unavailable `check_signal` makes the gate's per-PR run
    print `::warning::` with the remedy (`capsys`).
- [ ] **Step 2: Run** the new tests and expect them to fail.
- [ ] **Step 3: Implement** per the Interfaces.
- [ ] **Step 4: Run** `make machinery_tests`; everything passes, including the
  untouched assertions in `test_reviewer_state.py`.
- [ ] **Step 5: Commit** `Fetch the reviewer's checks for completion; degrade without checks: read (#156)`
  and push.

### Task 7: Gate workflow: `checks: read` and a `check_run` trigger

**Files:**
- Modify: `.github/workflows/review-gate.yml`
- Test: `tests/template/test_review_gate_workflow.py`

**Interfaces:**
- Consumes: Task 6's runtime behavior (the warning, the `check_signal` state).
- Produces: workflow shape that downstream repos copy (the README in Task 8 quotes it).

- [ ] **Step 1: Update tests first:**
  - `test_review_gate_triggers_and_permissions`: `set(wf["on"])` gains
    `"check_run"`; `wf["on"]["check_run"] == {"types": ["completed"]}`;
    `wf["permissions"]` gains `"checks": "read"`.
  - New `test_check_runs_from_actions_do_not_recompute`: the `compute` job's `if`
    contains `github.event.check_run.app.slug != 'github-actions'`.
  - New `test_check_run_events_resolve_their_pr`: the step's `PR` env contains
    `github.event.check_run.pull_requests[0].number`. It must be the last `||`
    operand before `inputs.pr`, so an empty value still reaches `--all-open`
    (Review Focus).
- [ ] **Step 2: Run** `uv run pytest tests/template/test_review_gate_workflow.py -q`
  and expect it to fail.
- [ ] **Step 3: Edit the workflow.**
  - Add the trigger with the comment `# The reviewer's check run finishing ends a review that submits no review.`
  - Add the permission.
  - Make the `if:` `(github.event_name != 'issue_comment' || github.event.issue.pull_request) && (github.event_name != 'check_run' || github.event.check_run.app.slug != 'github-actions')`.
  - Make the `PR:` expression `github.event.pull_request.number || github.event.issue.number || github.event.check_run.pull_requests[0].number || inputs.pr`.
  - Update the header comment to say the gate also reads the reviewer's check runs
    as completion evidence (never as the required check).
- [ ] **Step 4: Run** the file plus `make machinery_lint`; both pass.
- [ ] **Step 5: Commit** `Let the review gate read and react to the reviewer's check runs (#156)`
  and push.

### Task 8: Docs

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/SKILL.md` (the adapter-fields paragraph
  around line 58, and the "Reading the reviewer's result" note around line 291)
- Modify: `.agents/skills/resolve-pr-concerns/references/reviewers/coderabbit.md`
- Modify: `README.md` (the `.github/pr-reviewer.json` section; the review-gate
  section near line 169)
- Modify: `reviewer_state.py` module docstring (the `final_review_outcome`,
  `incremental_review_outcome` and verdict paragraphs; a new `check_signal`
  paragraph)

- [ ] **Step 1: SKILL.md.** Name `completion_signals` among the adapter fields.
  Refine the check stance: the vendor's check alone is still not evidence, and
  `review-gate` is still the required status, but a check matching the adapter's
  completion signal (the reviewer's app, finished, anchored to a request or on the
  head) is. Tell the agent that `check_signal.state == "unavailable"` means relaying
  `remedy` to the user.
- [ ] **Step 2: coderabbit.md.** Add an **(observed)** "v2 review harness
  (2026-12)" section:
  - no command reply;
  - reviews open `## Actionable comments` with no count, so the verdict comes from
    threads;
  - a clean full review submits no review;
  - the `CodeRabbit` check is now a check run: it starts about 20 s after the
    request, its title is `Finished` on success, and it completes about 10 s after
    the review.

  Replace the old "(observed) Check name … commit status" bullet. Mark the reply
  tables as v1 behavior, still honored when a reply exists. Document the shipped
  `completion_signals`.
- [ ] **Step 3: README.**
  - In the pr-reviewer section, add `completion_signals`: the two types, the
    default, `[]`, `sources`, and `not_reviewed_pattern`.
  - In the review-gate section, add a recopy note modeled on the `skills-update.yml`
    one ("Recopy at the first release after v0.4.1…"). A skills update never
    rewrites `review-gate.yml`. At the first release after v0.5.1, add
    `checks: read`, the `check_run` trigger, its `if:` filter and the `PR:`
    operand, or recopy the file. No Actions setting is involved. Without them, only
    agents (not the gate) see a clean review.
- [ ] **Step 4: Run** `make machinery_lint && make machinery_tests` (the doc and
  config seam tests read these files); both pass.
- [ ] **Step 5: Commit** `Document reviewer completion signals and the gate workflow change (#156)`
  and push.
