# review-gate false successes (#141) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `review-gate` stops posting success on open reviewer threads (any reviewer), past 100 threads, before a head has a status, and for CODEOWNERS lines GitHub skips.

**Architecture:** Four independent fixes in the vendored `resolve-pr-concerns` scripts: `review_gate.py` (item 1), `reviewer_state.py` `collect_state` / `_THREADS_QUERY` (items 2, 3), `path_owners.py` (item 4). Each is pinned by tests in `tests/template/`.

**Tech Stack:** Python 3.13, stdlib only in the scripts (they run without the project installed), pytest, `uv`.

**Spec:** `docs/superpowers/specs/2026-12-13-review-gate-false-success-design.md`

Stack: none - four small independent fixes below the stack signals; the user chose one PR.

## Global Constraints

- Scripts stay stdlib-only; `reviewer_state.py` must stay importable on its own (don't import `merge_gate` from it).
- Narrow excepts only (`.agents/rules/python/no-blind-except.md`); no network in tests (`tests-no-network.md`); fake `gh` via `monkeypatch.setattr(<module>, "_gh_json", ...)` as the existing tests do.
- Numpy-style docstrings, type hints, existing prose style (short plain sentences).
- Thread-failure wording is the local path's: `f"{open_threads} {name} thread(s) still open"`.
- Run tests with `uv run pytest <path> -q`; the pre-PR gate is `make pr_check` (Step 11 of build-from-issue, not per task).
- Commit after each task, then `git push` (push-every-commit rule).

## Review Focus

1. **Existing tests whose fake `gh` returns no statuses** (`_fake_gh` in `test_reviewer_state.py` returns `[]` for `/statuses`; other reviewer_state test files may too) and that expect `review_running`, `incremental_review_on_head` or a `no_changes` carry from timing alone. Task 3 changes that on purpose: give such a test a head status after the push, unless it is genuinely asserting the no-status case. Never weaken an assertion to make it pass.
2. **A single-page GraphQL response.** `_gh_json` returns a dict for one page and a list for several; Task 2 must handle both (as `merge_gate._pages` does). Test both.
3. **Open threads when the rules DO require resolution.** The gate must still pass (no lag); Task 1 tests it.
4. **Escaped space in tokenization.** `My\ Documents/ @x` must not split the pattern; Task 4 tests it.
5. **Team/email delegation unchanged.** The existing `test_team_owner_lines_are_skipped_not_fatal` and `test_a_mixed_user_and_team_line_is_skipped` must pass unmodified.

---

### Task 1: Open reviewer threads hold the gate for any reviewer

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/review_gate.py` (`gate_status` ~401-465, `_want` ~810-817)
- Test: `tests/template/test_review_gate.py`

**Interfaces:**
- Produces: `gate_status(state, *, threads_enforced: bool = False) -> tuple[str, str]` (signature unchanged; the docstring's "only a locally reviewed PR reads it" goes).

- [ ] **Step 1: Write the failing tests** (use the file's `_state(**over)` helper; set `open_findings` to a list of 2 finding dicts, `reviewer_name` as the helper does)

```python
@pytest.mark.parametrize("verdict", ["pass", "findings"])
def test_open_threads_fail_a_reviewed_head_when_rules_dont_hold_them(verdict):
    state = _state(verdict=verdict, final_review_outcome="finished",
                   open_findings=[{"id": "t1"}, {"id": "t2"}])
    status, text = review_gate.gate_status(state, threads_enforced=False)
    assert status == "failure"
    assert text.endswith("2 Cursor Bugbot thread(s) still open")  # match _state's reviewer_name

def test_open_threads_pass_when_the_rules_hold_them():
    state = _state(verdict="findings", final_review_outcome="finished",
                   open_findings=[{"id": "t1"}])
    assert review_gate.gate_status(state, threads_enforced=True)[0] == "success"

def test_open_threads_fail_a_carried_verdict_too():
    # verdict_carried_from set: the carry success path is guarded as well
    ...  # same as first test with verdict_carried_from="a"*40

def test_want_reads_the_rules_for_a_pr_round_reviewer_with_open_threads(monkeypatch):
    # _run/_Head harness: collect_state returns a non-local state with open_findings;
    # monkeypatch review_gate._threads_enforced to record the call and return True;
    # assert it was called and the posted state is "success".
```

- [ ] **Step 2: Run** `uv run pytest tests/template/test_review_gate.py -q` — Expected: the new failure-path tests FAIL (success returned), the `_want` test FAILS (rules never read).

- [ ] **Step 3: Implement.** In `gate_status`, before each `return "success", ...` in the non-local path, return `("failure", _clip(f"{n} {name} thread(s) still open"))` when `n = len(state.get("open_findings") or [])` is non-zero and `not threads_enforced`. In `_want`, drop the `local_review.configured` condition from `enforced` (rules read only when `open_findings` is non-empty); update its comment and `gate_status`'s docstring.

- [ ] **Step 4: Run** `uv run pytest tests/template/test_review_gate.py tests/template/test_pr_reviewer_seam.py -q` — Expected: PASS.

- [ ] **Step 5: Docs check.** Re-read `resolve-pr-concerns/SKILL.md` (lines ~28, ~143, ~584) and `references/reviewers/coderabbit.md` (~237): if any sentence says only a local reviewer is held by the gate, fix it; otherwise no edit. Run `uv run pytest tests/template/test_pr_reviewer_seam.py -q`.

- [ ] **Step 6: Commit + push** — `git commit -m "review-gate: hold any reviewer's open threads when rules don't (#141)"`.

### Task 2: Paginate review threads in `collect_state`

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/reviewer_state.py` (`_THREADS_QUERY` ~970-996, `collect_state` ~3184-3206)
- Test: `tests/template/test_reviewer_state.py`

**Interfaces:**
- Produces: `_THREADS_QUERY` declares `$endCursor:String` and `reviewThreads(first:100, after:$endCursor) { pageInfo { hasNextPage endCursor } nodes {...} }`; `collect_state` calls `gh api graphql --paginate ...`. A private `_graphql_pages(value: Any) -> list[Any]` (same contract as `merge_gate._pages`) in `reviewer_state.py`.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_threads_query_pages_with_a_cursor():
    requested = {l.strip() for l in reviewer_state._THREADS_QUERY.splitlines()}
    assert "reviewThreads(first:100, after:$endCursor) {" in requested
    assert "pageInfo { hasNextPage endCursor }" in requested

def test_collect_state_reads_the_101st_thread(monkeypatch):
    # fake _gh_json: graphql call (non-checkSuites) must include "--paginate" and
    # returns a LIST of two page dicts: page 1 = 100 resolved threads, page 2 = one
    # unresolved thread whose first comment is by the BUGBOT adapter's bot login
    # (copy the author/path/line/body shape an existing open_findings test uses).
    state = reviewer_state.collect_state("octo/example", 7, BUGBOT)
    assert len(state["open_findings"]) == 1
    assert state["unresolved_thread_total"] == 1

def test_collect_state_still_reads_a_single_page(monkeypatch):
    # the same fake returning one dict (not a list): existing behavior holds.
```

- [ ] **Step 2: Run** `uv run pytest tests/template/test_reviewer_state.py -q -k "pages_with_a_cursor or 101st or single_page"` — Expected: FAIL.

- [ ] **Step 3: Implement.** Add the cursor and `pageInfo` to the threads connection; pass `--paginate`; `pages = _graphql_pages(graph)`; read `headRefOid`, `mergeStateStatus`, `commits`, `prCommits` from `pages[0]`; `threads = [n for p in pages for n in p["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"]]`.

- [ ] **Step 4: Run** `uv run pytest tests/template/ -q -k reviewer_state` — Expected: PASS (existing single-dict fakes still work).

- [ ] **Step 5: Commit + push** — `git commit -m "reviewer_state: page review threads past 100 (#141)"`.

### Task 3: Fail closed until the head has a status of its own

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/reviewer_state.py` (`collect_state` ~3220-3274)
- Test: `tests/template/test_reviewer_state.py` (synthetic-timeline tests ~2100-2200), `tests/template/test_review_gate.py`

**Interfaces:**
- Consumes: nothing from Tasks 1-2.
- Produces: no new fields; `incremental_review_on_head` is false when the statuses were read and empty, unless `_verdict_review_since(...)` finds a verdict review of the head after the request.

- [ ] **Step 1: Write the failing tests**

```python
def test_synthetic_no_carry_before_the_head_has_a_status(monkeypatch):
    """Commit before the trigger, push after it: with no status yet, the trigger
    can't be placed, so the old verdict must not carry (the transient green)."""
    state = _state_as_of(monkeypatch, "11:40:00", HEAD_NO_CHANGES, statuses=[])
    assert state["incremental_review_on_head"] is False
    assert state["verdict"] == "none"
    assert state["verdict_carried_from"] is None
    assert state["needs_trigger"] is True

def test_synthetic_a_running_review_needs_a_head_status_too(monkeypatch):
    state = _state_as_of(monkeypatch, "11:29:00", HEAD_NO_CHANGES, statuses=[])
    assert state["review_running"] is False
```

Plus one `test_review_gate.py` test: `gate_status` on the resulting state (verdict none, not running) is `"failure"` (it already is; this pins the end-to-end answer).

- [ ] **Step 2: Run** `uv run pytest tests/template/test_reviewer_state.py -q -k "head_has_a_status or needs_a_head_status"` — Expected: FAIL (carry happens / running true).

- [ ] **Step 3: Implement.** In `collect_state`, track whether statuses were read (`adapter.incremental_review_done_pattern is not None`). If read and empty, `on_head` is only `requested is not None and bool(_verdict_review_since(raw_reviews, head_sha, requested, adapter))`; otherwise unchanged. Update the comment block above `head_at` to say why (first read must agree with later reads; see spec item 3).

- [ ] **Step 4: Run** `uv run pytest tests/template/ -q -k "reviewer_state or review_gate"` — Expected: PASS. Any pre-existing test that now fails because its fake returns no statuses: see Review Focus 1 (add a status after the push; don't loosen assertions). List each adjusted test in the commit message.

- [ ] **Step 5: Commit + push** — `git commit -m "reviewer_state: no timing-only on_head before the head has a status (#141)"`.

### Task 4: Parse CODEOWNERS as GitHub does

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/path_owners.py` (module docstring, `Rule` docstring, `_UNSUPPORTED`, `_translate`, `_compile`, `_resolvable`, `parse_codeowners`)
- Test: `tests/template/test_path_owners.py` (replace `test_bang_and_bracket_patterns_are_skipped`)

**Interfaces:**
- Produces: `parse_codeowners(text: str) -> list[Rule]` returns only lines GitHub applies (dropped lines absent). `Rule` unchanged (`skipped=True` now means delegated: a valid team/email line). `owners_for`, `ownership_status` unchanged.

Rules (spec item 4, verbatim behavior):
- Drop the line: unescaped `[` or `]`; `\` before anything but space, tab, `#`, `[`, `]`, `\`; `***`; any owner token not `@user`, `@org/team` or an email with a dot in its domain.
- Drop (owns nothing): escaped `\[` / `\]` counts unequal; a slash-less pattern starting with `\[`.
- Escapes `\ ` `\<tab>` `\#` `\[` `\]` `\\` are literal; tokenizing respects `\ ` / `\<tab>`; comment stripping cuts at the first unescaped `#` only.
- `!`: with a `/` in the pattern, a literal character. Without one, strip the `!` and match files only (`!secrets` owns `secrets`, `config/secrets`; not `secrets/key`).
- User login: `@` + `[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?` (existing `_LOGIN`); team: `@org/team` with exactly one slash; email: `local@domain` with a `.` in the domain.

- [ ] **Step 1: Write the failing tests** (helper `_owners(text, path)` exists: it parses and calls `owners_for`)

```python
def test_an_unescaped_bracket_line_is_dropped_so_the_earlier_owner_gates():
    text = "* @alice\n/app/[slug]/ @bob\n"
    assert [r.pattern for r in path_owners.parse_codeowners(text)] == ["*"]
    assert _owners(text, "app/[slug]/page.tsx") == ("alice",)

def test_escaped_brackets_match_literally():
    assert _owners("* @alice\n/app/\\[slug\\]/ @bob\n", "app/[slug]/page.tsx") == ("bob",)

@pytest.mark.parametrize("line", ["notes\\[1 @bob", "\\[draft\\]* @bob"])
def test_bracket_patterns_github_matches_nothing_are_dropped(line):
    assert _owners(f"* @alice\n{line}\n", "notes[1") == ("alice",)
    assert _owners(f"* @alice\n{line}\n", "[draft]notes.md") == ("alice",)

@pytest.mark.parametrize("line", ["\\*.bak @bob", "/tmp/*** @bob"])
def test_bad_escapes_and_triple_stars_drop_the_line(line):
    assert len(path_owners.parse_codeowners(f"* @alice\n{line}\n")) == 1

def test_bang_with_a_slash_is_a_literal_character():
    text = "* @alice\n!important/notes.md @bob\n"
    assert _owners(text, "!important/notes.md") == ("bob",)
    assert _owners(text, "important/notes.md") == ("alice",)

def test_bang_without_a_slash_matches_files_of_that_name_only():
    text = "* @alice\n!secrets @bob\n"
    assert _owners(text, "secrets") == ("bob",)
    assert _owners(text, "config/secrets") == ("bob",)
    assert _owners(text, "secrets/key") == ("alice",)

def test_escapes_are_literal():
    assert _owners("My\\ Documents/ @bob\n", "My Documents/a.txt") == ("bob",)
    assert _owners("win\\\\path @bob\n", "win\\path") == ("bob",)
    assert _owners("/src/C\\#/ @bob\n", "src/C#/x.cs") == ("bob",)

def test_an_unescaped_hash_still_starts_a_comment():
    assert _owners("* @alice\n/src/C#/ @bob\n", "src/C/x") is None   # ownerless /src/C

@pytest.mark.parametrize("owners", ["@first.last", "@acme/team/sub",
                                    "admin@localhost", "@acme/ok not-an-owner"])
def test_a_malformed_owner_drops_the_line(owners):
    assert _owners(f"* @alice\n/owned/ {owners}\n", "owned/x") == ("alice",)
```

- [ ] **Step 2: Run** `uv run pytest tests/template/test_path_owners.py -q` — Expected: new tests FAIL; delete `test_bang_and_bracket_patterns_are_skipped` (its premise is wrong, spec item 4).

- [ ] **Step 3: Implement.** Tokenize each line with a small scanner (escape-aware split on unescaped whitespace, stop at first unescaped `#`), validate the pattern and owners per the rules above, skip dropped lines, translate escapes to `re.escape` of the literal char in `_translate`, handle the slash-less `!` case in `_compile` (strip `!`, suffix `""` so directories don't recurse). Update the module and `Rule` docstrings: dropped vs delegated, and the out-of-scope quirks (`?` matches one byte on GitHub, one character here; escaped brackets also matching a path containing the backslashes).

- [ ] **Step 4: Run** `uv run pytest tests/template/test_path_owners.py tests/template/test_review_gate.py -q` — Expected: PASS, including the unmodified team/email tests.

- [ ] **Step 5: Commit + push** — `git commit -m "path_owners: drop the CODEOWNERS lines GitHub skips; read escapes and ! as GitHub does (#141)"`.
