# Unknown review format verdict Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** CodeRabbit's current review layout reads correctly (config only), and no
reviewer's review whose format the adapter doesn't recognise can yield a false `pass`.

**Architecture:** The vendor wording lives in the `coderabbit` adapter of
`.github/pr-reviewer.json`. `reviewer_state.py` gains two vendor-neutral rules:
- top-level REST review comments give a non-summary review `findings`;
- only windows from replies or check runs (not the `review` signal) can make a
  head `pass`.

The #160 nits land in `signal_outcome` / `_follow_up`.

**Tech Stack:** Python 3 standalone script, pytest (`uv run pytest`), `gh` CLI.

**Spec:** `docs/superpowers/specs/2026-12-13-unknown-review-format-verdict-design.md`

Stack: none - a single concern in one script, one config file and two docs, well below the stack signals.

## Global Constraints

- No CodeRabbit wording in `reviewer_state.py`; vendor wording only in `.github/pr-reviewer.json` and `references/reviewers/coderabbit.md`.
- No downstream org/repo name, paths or customer text in any fixture, test, doc, commit or PR (redacted structures only).
- No new adapter config field. Every adapter pattern keeps exactly one capture group.
- With `completion_signals: []` behavior is unchanged except rule 1 (comments → `findings`).
- Default-lane tests can't reach the network: stub `_gh_json`.

## Review Focus

1. A reply-holder review (an empty body, comments all with `in_reply_to_id`) on the head inside a reply window must still read `pass`. Test in Task 2.
2. A summary review (pattern match) whose comments are counted must keep its pattern verdict, not the comment count. Test in Task 2.
3. Before `checks: read`, a review with only architecture rows (zero comments) in its own review-signal window must read `findings`, not `none`. Test in Task 3.
4. An issue-comment summary (`_comment_as_review`, `commit_id` None) whose id collides with a review id must not pick up comment counts. Test in Task 2.
5. `ignored` then `finished` on the same head is `pending`, not `finished`. Test in Task 4.

---

### Task 1: Config patterns for the `actionable-findings-layout:v1` format

**Files:**
- Modify: `.github/pr-reviewer.json` (`reviewers.coderabbit.findings_pattern`, `unthreaded_finding_patterns`)
- Create: `tests/template/fixtures/reviewer_state/coderabbit_layout_v1.py`. It holds four redacted body strings:
  - `INLINE_WITH_ROWS`: `**2 actionable comments inline**`, 2 `actionable-inline` markers, `### Architecture review (1)`, 1 row;
  - `ROWS_AND_ADDITIONAL_ONLY`: no count header, 2 rows, `### Additional findings (1)` with one `<details><summary><sub>…</sub> <strong>T</strong></summary>` entry that holds a nested `<details><summary><picture>…</picture> Prompt to fix issue</summary>` before its `<!-- cr-comment:v1:<hex> -->`;
  - `ADDITIONAL_COMMENTS`: `**5 actionable comments inline**`, 3 rows, `<details><summary><picture>…</picture> Additional comments: 2</summary>` with two per-file `<summary>path-1-2: 1</summary>` entries, each ending in a cr-comment marker;
  - `SINGULAR`: `**1 actionable comment inline**`.
- Test: `tests/template/test_reviewer_state_layout_v1.py` (new; load the module as `test_reviewer_state_signals.py` does, `CODERABBIT = load_reviewer(key="coderabbit")`)

**Interfaces:** Produces the fixture constants for Tasks 2–3.

- [ ] **Step 1: Write failing tests**
  - `test_inline_header_gives_findings_count`: `review_verdict([_rabbit(INLINE_WITH_ROWS)], "abc123", CODERABBIT) == ("findings", 2)`; `SINGULAR` gives `("findings", 1)`.
  - `test_rows_only_review_is_not_a_summary`: `ROWS_AND_ADDITIONAL_ONLY` → `review_verdict(...) == ("none", 0)` with no windows.
  - `test_each_architecture_row_is_an_unthreaded_finding`: `unthreaded_findings` on `INLINE_WITH_ROWS` → 1 entry; on `ROWS_AND_ADDITIONAL_ONLY` → 3 entries (2 rows + 1 additional, whose text contains `T`); on `ADDITIONAL_COMMENTS` → 5 (3 rows + 2 additional, texts start with the path).
  - `test_old_formats_still_match`: `Actionable comments posted: 3` → 3; an outside-diff body still yields its unthreaded block.
- [ ] **Step 2:** `uv run pytest tests/template/test_reviewer_state_layout_v1.py -q`. Expect FAIL (the counts and entries differ).
- [ ] **Step 3:** Set the patterns exactly as the spec's Config section states. Escape them for JSON.
- [ ] **Step 4:** Run the new file plus `tests/template/test_pr_reviewer_seam.py`. Expect PASS.
- [ ] **Step 5:** Commit and push.

### Task 2: Top-level review comments decide a non-summary review

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/reviewer_state.py`:
  - `review_verdict`
  - `carry_source`
  - `collect_state`
  - a new `review_comment_counts`
- Test: `tests/template/test_reviewer_state_layout_v1.py`

**Interfaces:**
- Produces `review_comment_counts(review_comments: Iterable[Mapping[str, Any]]) -> dict[int, int]`. It maps `pull_request_review_id` to the number of comments with `in_reply_to_id` null.
- `review_verdict(reviews, head_sha, adapter, windows=(), comment_counts: Mapping[int, int] | None = None) -> tuple[str, int]`. With no summary candidate on the commit, the sum of `comment_counts[r["id"]]` over the on-commit non-summary live bot reviews **with a non-None `commit_id`** gives `("findings", n)` when `n > 0`. This is checked before the window pass.
- `carry_source(..., comment_counts=None)` forwards it to `review_verdict`.
- `collect_state` fetches `repos/{repo}/pulls/{pr}/comments --paginate` once and passes the counts to both.

- [ ] **Step 1: Write failing tests**
  - `test_review_comment_counts_skips_replies`: `[{"pull_request_review_id": 1, "in_reply_to_id": None}, {"pull_request_review_id": 1, "in_reply_to_id": 9}, {"pull_request_review_id": 2, "in_reply_to_id": None}]` → `{1: 1, 2: 1}`.
  - `test_unreadable_review_with_comments_is_findings_outside_a_window`: a review with id 5, body `ROWS_AND_ADDITIONAL_ONLY`, counts `{5: 3}`, no windows → `("findings", 3)`.
  - `test_reply_holder_review_in_a_window_still_passes`: an empty-body review id 6, counts `{}`, inside `_WINDOW` → `("pass", 0)`.
  - `test_summary_pattern_wins_over_comment_count`: `INLINE_WITH_ROWS` id 7, counts `{7: 9}` → `("findings", 2)`.
  - `test_issue_comment_summary_never_takes_comment_counts`: an item with `commit_id: None` and `id` 5, a body naming the head as reviewed, counts `{5: 4}`, no window → not `findings`.
  - `test_carry_source_uses_comment_counts`: an older SHA's unreadable review with comments carries `findings`.
  - `test_collect_state_reads_review_comments`: the fake routes `pulls/7/comments` to one top-level bot comment on the head review, with no threads and a finished check → `state["verdict"] == "findings"` and `reported_finding_count == 1`.
- [ ] **Step 2:** Run. Expect FAIL (`review_comment_counts` missing, verdicts differ).
- [ ] **Step 3:** Implement per Interfaces.
- [ ] **Step 4:** Run the new file and all `tests/template/test_reviewer_state*.py`. Expect PASS. If an existing `_gh_json` fake now raises on `pulls/N/comments`, route it to `[]`.
- [ ] **Step 5:** Commit and push.

### Task 3: A review can't vouch for itself

**Files:**
- Modify: `reviewer_state.py`:
  - `finished_windows` (new keyword `review_signal: bool = True`)
  - `collect_state`
- Test: `tests/template/test_reviewer_state_layout_v1.py`

**Interfaces:**
- `finished_windows(comments, adapter, *, reviews=(), checks=(), review_signal: bool = True)`. When False, it computes with `adapter._replace(completion_signals=adapter.completion_signals._replace(review=False))`.
- `collect_state` computes `vouching = finished_windows(..., review_signal=False)`, or reuses `windows` when `completion_signals.review` is False. It passes `vouching` to `review_verdict` and `carry_source`. The thread fallback is entered with `windows`. When the fallback yields `pass` and `head_reviewed_without_summary(reviews, head_sha, adapter, vouching, checks)` is False, the verdict becomes `("none", 0)`.

- [ ] **Step 1: Write failing tests** (`collect_state` with stubbed `_gh_json`; a full-review request comment, then the review in its window, no reply, no checks):
  - `test_unreadable_review_without_comments_cannot_vouch_for_itself`: a body of nitpick-style text (matches no pattern), no review comments, no threads → `verdict == "none"`, `needs_trigger` True.
  - `test_unreadable_review_passes_with_a_finished_check`: the same plus a finished `CodeRabbit` check run on the head → `verdict == "pass"`.
  - `test_rows_only_review_reads_findings_before_checks_read`: `ROWS_AND_ADDITIONAL_ONLY`, no comments, checks refused (as in `_gh_fake(refuse=...)`) → `verdict == "findings"`, `reported_finding_count == 3`.
  - `test_finished_windows_without_review_signal`: a request plus a text review and no reply/check → `finished_windows(..., review_signal=False) == []`, while the default is non-empty.
- [ ] **Step 2:** Run. Expect FAIL.
- [ ] **Step 3:** Implement per Interfaces.
- [ ] **Step 4:** Run all `tests/template/test_reviewer_state*.py`, `test_review_gate.py` and `test_merge_gate.py`. Expect PASS. An existing test that asserts a self-vouched `pass` is the bug this card fixes: update it to `none` and say so in the commit message.
- [ ] **Step 5:** Commit and push.

### Task 4: #160 nits

**Files:**
- Modify: `reviewer_state.py`, `_follow_up` (`c.anchor >= cutoff`; a docstring stating no time bound and why) and `signal_outcome` (the follow-up only when `first.outcome == "not_reviewed"`; update the docstring's "One exception" sentence)
- Test: `tests/template/test_reviewer_state_signals.py` (next to the existing skip tests)

- [ ] **Step 1: Write failing tests**
  - `test_a_run_starting_the_second_the_skip_ends_follows_it`: skip `_check_on(H1, "…04:34:26Z", "…04:34:26Z", "not_reviewed")`, run anchored `"…04:34:26Z"` finished → `_final(...) == "finished"`.
  - `test_a_neutral_first_check_then_a_failed_run_on_the_head_is_pending`: `ignored` skip, then failed → `"pending"`.
  - `test_a_neutral_first_check_then_a_finished_run_on_the_head_is_pending`: `ignored`, then finished, with the review after the cutoff → `"pending"`.
- [ ] **Step 2:** Run. Expect FAIL (`failed` / `finished` / `failed` today).
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the signals file. Expect PASS.
- [ ] **Step 5:** Commit and push.

### Task 5: Docs

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/references/reviewers/coderabbit.md`. Add a section `## actionable-findings-layout:v1 (2026-12)` with:
  - the header (plural/singular), the rows, `Additional comments: N` / `### Additional findings (N)` and the cr-comment marker;
  - a review with no count header;
  - the thread-index lag (about 3 s);
  - the two generic rules.

  Also replace the ready-for-review skip note's "the request reads `finished`, not `failed`" with: the follow-up run's outcome decides (`finished`, `failed`, or `pending` while it runs).
- Modify: `.agents/skills/resolve-pr-concerns/SKILL.md`. Add one sentence after the `verdict` description (line ~66): a review in a format the adapter doesn't recognise reads `findings` from its top-level comments, or `none` until a reply or check run shows the review finished.

- [ ] **Step 1:** Write the docs.
- [ ] **Step 2:** `uv run pytest tests/template -q -k "skill or doc or reviewer"`. Expect PASS (doc guard tests).
- [ ] **Step 3:** Commit and push.
