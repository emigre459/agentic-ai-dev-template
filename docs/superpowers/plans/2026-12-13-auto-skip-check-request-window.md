# Auto-review skip checks never answer a review request — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A reviewer check that skipped an *automatic* review (matched by a new
optional `auto_skip_pattern`) never decides or closes an explicit review request's
window.

**Architecture:** The loader compiles `auto_skip_pattern` onto `CheckSignalSpec`;
`check_events` marks matching `not_reviewed` events with `CheckEvent.auto_skip`;
`signal_outcome` drops marked events from the window. Config and docs follow.

**Tech Stack:** Python 3 standalone script (`uv run`), pytest.

**Spec:** `docs/superpowers/specs/2026-12-13-auto-skip-check-request-window-design.md`

Stack: none - one module plus its config and docs, two tasks, well under the stack signals.

## Global Constraints

- No vendor default in code: `auto_skip_pattern` defaults to `None`.
- CodeRabbit's shipped value, verbatim: `(?i)automatic reviews are disabled`.
- Only an event whose outcome is `not_reviewed` may be marked `auto_skip`.
- A marked event keeps `outcome == "not_reviewed"`.
- No downstream org or repo names in any committed file, issue, or PR text.

## Review Focus

1. A pattern that matches a *finished* run's title (`Finished`) must not hide it:
   the event stays unmarked and still finishes the request (Task 1 test).
2. A status source (`description`) is matched the same as a check run's `title`
   (Task 1 test).
3. An auto-skip followed only by a later review in the window finishes the request
   (the skip no longer closes the window) (Task 2 test).
4. Without the pattern configured, behavior is unchanged: the auto-skip reads as a
   skip (Task 2 test).
5. The ambiguity guard (`_signals_ambiguous`) reads the earlier request through
   `signal_outcome`, so it inherits the filter; no separate change.

---

### Task 1: Load the pattern and mark auto-skip events

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/reviewer_state.py`
  (`CheckSignalSpec` ~431, `_load_check_signal` ~459, `_load_completion_signals`
  ~506, `CheckEvent` ~2016, `_run_event` / `_status_event` ~2063-2088)
- Modify: `.github/pr-reviewer.json` (coderabbit `completion_signals` check entry)
- Test: `tests/template/test_reviewer_state_signals.py`

**Interfaces:**
- Produces: `CheckSignalSpec.auto_skip_pattern: re.Pattern[str] | None` (last
  field, default `None`); `CheckEvent.auto_skip: bool` (last field, default
  `False`).

- [ ] **Step 1: Write the failing tests**

```python
_AUTO_SKIP_TITLE = "Review skipped: automatic reviews are disabled"

def test_auto_skip_pattern_defaults_to_none(tmp_path): # absent key -> None, also on the default check
    assert _signals(tmp_path).check.auto_skip_pattern is None
    sig = _signals(tmp_path, completion_signals=[{"type": "check"}])
    assert sig.check.auto_skip_pattern is None

def test_auto_skip_pattern_is_compiled(tmp_path):
    entry = [{"type": "check", "auto_skip_pattern": "(?i)automatic reviews are disabled"}]
    assert _signals(tmp_path, completion_signals=entry).check.auto_skip_pattern.search(_AUTO_SKIP_TITLE)
```

Add to `test_invalid_entries_fail_loudly`'s params:
`[{"type": "check", "auto_skip_pattern": "("}]`,
`[{"type": "check", "auto_skip_pattern": ""}]`,
`[{"type": "check", "auto_skip_pattern": 1}]`.

Extend `test_shipped_coderabbit_declares_check_and_review`:
`assert sig.check.auto_skip_pattern.pattern == "(?i)automatic reviews are disabled"`;
extend `test_shipped_bugbot_uses_the_default`:
`assert adapter.completion_signals.check.auto_skip_pattern is None`.

Event marking (CodeRabbit adapter, which ships the pattern after Step 3):
- `test_a_skipped_run_with_the_auto_skip_title_is_marked`: parametrize over
  `_run(conclusion="SKIPPED", title=_AUTO_SKIP_TITLE)` and
  `_run(title=_AUTO_SKIP_TITLE)` (success + skip title); assert
  `[(e.outcome, e.auto_skip) for e in events] == [("not_reviewed", True)]`.
- `test_a_skip_with_another_title_is_not_marked`: `_run(conclusion="SKIPPED",
  title="Review skipped: draft")` → `[("not_reviewed", False)]`.
- `test_a_finished_run_matching_the_pattern_is_not_marked`: adapter whose check
  `auto_skip_pattern=re.compile("Finished")`; `_run()` → `[("finished", False)]`.
- `test_a_status_with_the_auto_skip_description_is_marked`: `_status_adapter()`
  with `_context("SUCCESS", _AUTO_SKIP_TITLE)` → `[("not_reviewed", True)]`.
- `test_no_pattern_marks_nothing`: adapter with `auto_skip_pattern=None`,
  `_run(conclusion="SKIPPED", title=_AUTO_SKIP_TITLE)` → `[("not_reviewed", False)]`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/template/test_reviewer_state_signals.py -q`
Expected: FAIL (`AttributeError: ... auto_skip_pattern` / `auto_skip`).

- [ ] **Step 3: Implement**

- `CheckSignalSpec`: add `auto_skip_pattern: re.Pattern[str] | None = None`.
- `_load_check_signal`: allow the key; when present, require a non-empty string
  that compiles, errors via `_signals_error` worded like `not_reviewed_pattern`'s
  (`auto_skip_pattern must be a non-empty regex.` / `auto_skip_pattern is not a
  valid regex: {exc}`).
- `CheckEvent`: add `auto_skip: bool = False`; docstring says it marks a skip of an
  automatic review.
- Helper `_auto_skip(outcome: str, text: str | None, spec: CheckSignalSpec) -> bool`:
  true only when `outcome == "not_reviewed"` and the pattern is set and searches
  `text or ""`. `_run_event` passes the run `title`; `_status_event` the
  `description`.
- `.github/pr-reviewer.json`: add `"auto_skip_pattern": "(?i)automatic reviews are disabled"`
  to the coderabbit check entry.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/template/test_reviewer_state_signals.py -q`
Expected: PASS.

- [ ] **Step 5: Commit and push**

```bash
git add .agents/skills/resolve-pr-concerns/scripts/reviewer_state.py .github/pr-reviewer.json tests/template/test_reviewer_state_signals.py
git commit -m "Load auto_skip_pattern and mark auto-review skip checks (#159)"
git push
```

### Task 2: Leave auto-skips out of request windows, and document the field

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/reviewer_state.py`
  (`signal_outcome` ~2229; module docstring ~26 if it lists the check fields)
- Modify: `.agents/skills/resolve-pr-concerns/references/reviewers/coderabbit.md`
  (completion-signals bullets ~305-325)
- Modify: `README.md` (`completion_signals` check bullet ~311)
- Modify: `.agents/skills/resolve-pr-concerns/SKILL.md` (the "Completion signals"
  note ~293), one clause
- Test: `tests/template/test_reviewer_state_signals.py`

**Interfaces:**
- Consumes: `CheckEvent.auto_skip` from Task 1.

- [ ] **Step 1: Write the failing tests**

Helper: `_AUTO = _check("not_reviewed", anchor="2026-12-01T10:00:03Z", completed="2026-12-01T10:00:03Z")._replace(auto_skip=True)`.

- `test_an_auto_skip_alone_leaves_the_request_pending`:
  `_final([_command(REQUEST)], [], [_AUTO]) == "pending"` and
  `_incremental([_command(REQUEST, _TRIGGER)], checks=[_AUTO]).outcome == "pending"`.
- `test_an_auto_skip_then_the_requested_run_finishes`:
  `signal_outcome(REQUEST, None, [], [_AUTO, _check()], CODERABBIT) == SignalResult("finished", DONE)`.
- `test_an_auto_skip_does_not_close_the_window_to_a_later_review`: with
  `_LATER_REVIEW`, `_final([_command(REQUEST)], [_LATER_REVIEW], [_AUTO]) == "finished"`.
- `test_an_unmarked_skip_still_fails_the_request`: the same `_AUTO` with
  `auto_skip=False` → `_final(...) == "failed"`, and the incremental path reads
  `"not_completed"`.
- `test_the_cards_timeline_without_the_pattern_still_reads_failed`: run the
  real events through `check_events` with a CodeRabbit adapter whose
  `auto_skip_pattern=None`, a skip titled `_AUTO_SKIP_TITLE` alone → `"failed"`;
  with the shipped adapter → `"pending"`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/template/test_reviewer_state_signals.py -q -k auto_skip`
Expected: the pending/finished cases FAIL (read `failed`).

- [ ] **Step 3: Implement**

In `signal_outcome`, build `anchored` without events where `c.auto_skip` is true.
Leave `earlier` as is (a completed skip is never running at a review). Add one
sentence to the docstring: a check marked `auto_skip` is left out of the window, so
it neither decides nor closes it.

Docs, one short addition each:
- README check bullet: `auto_skip_pattern` (optional, no default) marks a skip of an
  *automatic* review (for example on a push with auto-review off); such a check
  never answers a review request, so the next check or a review decides.
- `coderabbit.md`: the shipped value and the 2026-12-10 observation (request, then
  the opening's auto-skip 3 s later, then the requested run): with the pattern the
  request reads `pending` until its run, instead of `failed`. Name no consumer.
- SKILL.md completion-signals note: a check matching `auto_skip_pattern` is left
  out of a request's window.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/template/test_reviewer_state_signals.py tests/template/test_reviewer_state.py -q`
Expected: PASS.

- [ ] **Step 5: Commit and push**

```bash
git add -A .agents/skills/resolve-pr-concerns README.md tests/template/test_reviewer_state_signals.py
git commit -m "Leave auto-review skip checks out of request windows (#159)"
git push
```
