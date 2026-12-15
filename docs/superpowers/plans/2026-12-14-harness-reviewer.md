# Harness reviewer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `"kind": "local"` reviewer adapter whose rounds (final included) are run by the building agent's own subagent, recorded as `local-review:v1` markers by writers, and gated by `review-gate` on a final round on the head with every finding answered; the template ships it as `"active": "harness"`.

**Architecture:** A new adapter kind branches early in `reviewer_state.load_reviewer` and `collect_state`, so the bot path is untouched. `local_review.py` gains a `--record` mode. The gates (`review_gate.py`, `merge_gate.py`) and `wait_for_pr_checks.py` get a local-kind branch. Writer-only filtering is an injected `writer_check` callable, accept-all in L1 and real in L2.

**Tech Stack:** Python 3 stdlib scripts (no deps; the gate runs with bare `python3`), `gh` CLI, pytest.

**Spec:** `docs/superpowers/specs/2026-12-14-harness-reviewer-design.md`

## Global Constraints

- Scripts stay stdlib-only; subprocess calls keep the `# nosec B404/B603/B607` comments; NumPy docstrings (`.agents/rules/python/python-best-practices.md`).
- Bot adapters (`kind` absent or `"pr"`) validate and behave exactly as today: every existing test passes unchanged.
- A local adapter's allowed keys: `kind`, `display_name` (required), `notes` (optional). Any other key is a `ValueError` naming it.
- Severities: `blocking` | `should-fix` | `question` | `nit` | `follow-up`. Dispositions: `fix` | `won't fix: <reason>` | `follow-up: #<n>`. Answered = `won't fix` or `follow-up`.
- Marker record for a local round: `{"reviewer", "head", "base", "round", "phase", "final", "findings", "open", "fresh_context"}`.
- A final round is never refused for budget; only incremental rounds are budgeted.
- Tests never reach the network (`.agents/rules/python/tests-no-network.md`): inject `gh` / `git`.
- No vendor name in `resolve-pr-concerns` / `build-from-issue` files outside `references/reviewers/` (seam test).
- `make pr_check` passes on every layer's top (and `make lint` on each lower layer).

## Review Focus

1. A leftover marker from another reviewer (a repo switched from a bot reviewer) must not count for `harness` — test in Task 3.
2. A final round re-recorded on the same head (a corrected disposition): the newest counts — tests in Tasks 2 and 3.
3. An empty findings file on a final round is a clean pass — tests in Tasks 2 and 4.
4. A head that moved after the final round (a fix, a rebase) fails the gate naming the new SHA — test in Task 4.
5. A finding with `line: null` (file-level) records and renders — test in Task 2.

## Stack

Three layers, each green on its own (signals: 7 tasks across loader, CLI, state, gates and docs).

| Layer | Branch | Tasks |
|---|---|---|
| L1 | `164-harness-reviewer-subagents` | 1–5: the local-only kind end to end (writer check accept-all) |
| L2 | `164-l2-writer-only-markers` | 6: writer-only markers |
| L3 | `164-l3-harness-adapter` | 7: `harness` adapter, prompt, docs, Step 1b removal, `"active"` flip |

All new tests for L1 go in `tests/template/test_harness_reviewer.py` (load scripts by path like `test_local_review.py` does); L2 in `tests/template/test_harness_writer_check.py`.

---

### Task 1: The local adapter kind in the loader

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/reviewer_state.py` (`ReviewerAdapter`, `load_reviewer`)
- Modify: `.agents/skills/resolve-pr-concerns/scripts/human_review.py` (`load_bot_logins`, only if it breaks on an adapter with no `bot_logins`)
- Test: `tests/template/test_harness_reviewer.py`

**Interfaces:**
- Produces: `ReviewerAdapter.kind: str = "pr"` (last field, default); `LOCAL_ADAPTER_KEYS = frozenset({"kind", "display_name", "notes"})`; `load_reviewer` returns a `kind="local"` adapter with `check_name=""`, `trigger_comment=""`, `bot_logins=frozenset()`, all patterns/comments `None` or `()`, `local_review=None`, `local_preflight=None`.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_local_adapter_loads(tmp_path):
    a = load(tmp_path, {"kind": "local", "display_name": "Harness reviewer", "notes": None})
    assert a.kind == "local" and a.key == "h" and a.display_name == "Harness reviewer"
    assert a.bot_logins == frozenset() and a.final_review_comment is None and a.local_review is None

@pytest.mark.parametrize("key", ["check_name", "trigger_comment", "bot_logins", "local_review", "final_review_comment"])
def test_a_bot_key_on_a_local_adapter_is_rejected(tmp_path, key):
    with pytest.raises(ValueError, match=key):
        load(tmp_path, {"kind": "local", "display_name": "H", key: "x"})

def test_an_unknown_kind_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="kind"):
        load(tmp_path, {"kind": "remote", "display_name": "H"})

def test_shipped_bot_adapters_still_load_as_pr():
    assert reviewer_state.load_reviewer(key="coderabbit").kind == "pr"

def test_bot_logins_tolerate_a_local_adapter(tmp_path):
    # human_review.load_bot_logins over a config mixing a local adapter and a bot one
    assert human_review.load_bot_logins(path) == frozenset(BOT_LOGINS_OF_THE_BOT_ADAPTER)
```
(`load(tmp_path, entry)` writes `{"active": "h", "reviewers": {"h": entry}}` and calls `load_reviewer`.)

- [ ] **Step 2: Run** `uv run pytest tests/template/test_harness_reviewer.py -v` — expect FAIL (`kind` unknown).
- [ ] **Step 3: Implement** a `_load_local_adapter(path, key, raw) -> ReviewerAdapter` called from `load_reviewer` right after `raw` is fetched when `raw.get("kind") == "local"`; `kind` other than absent/`"pr"`/`"local"` raises. Notes go through the existing `_load_notes` / `_check_notes_file`. Fix `load_bot_logins` with `.get("bot_logins", [])` if the test fails there.
- [ ] **Step 4: Run** the new file plus `uv run pytest tests/template -q` — all PASS.
- [ ] **Step 5: Commit** `git commit -m "reviewer_state: a local-only adapter kind (#164)"`, push.

### Task 2: Recording an agent-run round (`local_review.py --record`)

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/reviewer_state.py` (finding format, records, budget)
- Modify: `.agents/skills/resolve-pr-concerns/scripts/local_review.py`
- Test: `tests/template/test_harness_reviewer.py`

**Interfaces:**
- Consumes: Task 1's `kind`.
- Produces (in `reviewer_state`):
  - `SEVERITIES = ("blocking", "should-fix", "question", "nit", "follow-up")`
  - `disposition_kind(text: str) -> str` → `"fix" | "wont_fix" | "follow_up"`; `ValueError` otherwise (`won't fix:` and `follow-up: #<digits>` need text after the colon).
  - `validate_findings(raw: Any) -> list[dict[str, Any]]` → each item has exactly `LOCAL_FINDING_FIELDS + ("disposition",)`; `line` int ≥ 1 or `None`; `ValueError` naming the item index and field.
  - `WriterCheck = Callable[[str], str]` returning `"writer" | "not_writer" | "unverified"`; `ACCEPT_ALL: WriterCheck` returns `"writer"`.
  - `agent_round_records(comments, adapter, writer_check) -> tuple[list[dict[str, Any]], list[str]]` → counted records oldest first (each with `at`, `author`), and the sorted logins that came back `"unverified"`. Counted = marker parses, `record["reviewer"] == adapter.key`, `writer_check(login) == "writer"`.
  - `agent_review_state(comments, adapter, caps, head_sha, *, reviews, writer_check) -> dict` with keys `configured: True`, `kind: "local"`, `phase`, `before_final {used, cap}`, `after_final {used, cap, from_change_requests}`, `allowed` (an incremental round may run), `reviewed_head` (an incremental round on the head), `head_final` (`{round, findings, open, fresh_context}` of the newest counted final on the head, else `None`), `unverified_authors`.
- Produces (in `local_review`): `EXIT_CODES["record_required"] = 64`; `Deps.writer_check: WriterCheck = ACCEPT_ALL` (new last field); `record(repo, pr, adapter, caps, deps, findings_text: str, *, final: bool, inline: bool) -> tuple[dict, int]`; CLI flags `--record PATH`, `--final`, `--inline`.

Budget rules (spec §3): `phase` is `after_final` once a counted final round exists; `used` counts **incremental** rounds only, before/after the first counted final; after-final cap = `local_after_final + requests * local_per_change_request` with `requests = change_requests_after(reviews, first_final_at, adapter)`. Final rounds are never refused.

- [ ] **Step 1: Write the failing tests** (fake `Deps` as in `test_local_review.py`; capture the posted body):

```python
def test_a_final_round_is_recorded_with_its_counts():      # 2 findings: one "fix", one "won't fix: x"
    result, code = record(..., findings_text=json.dumps(F), final=True, inline=False)
    assert code == 0 and result["status"] == "reviewed"
    rec = marker_of(posted_body)
    assert rec == {"reviewer": "h", "head": HEAD, "base": BASE, "round": 1, "phase": "before_final",
                   "final": True, "findings": 2, "open": 1, "fresh_context": True}
def test_inline_records_fresh_context_false(): ...            # rec["fresh_context"] is False, body says "inline"
def test_an_empty_final_round_is_clean(): ...                 # findings 0, open 0
def test_a_file_level_finding_renders(): ...                  # line None -> "`path`" in body, no ":None"
@pytest.mark.parametrize("bad", [{"severity": "major"}, {"disposition": "maybe"}, {"disposition": "won't fix:"},
                                 {"disposition": "follow-up: soon"}, {"line": 0}, {"extra": 1}])
def test_a_malformed_finding_is_a_usage_error(bad): ...       # code 64, nothing posted
def test_a_second_incremental_round_on_a_head_is_already_reviewed(): ...
def test_a_final_round_may_be_recorded_again_on_the_same_head(): ...   # posts; state's head_final is the newest
def test_incremental_rounds_past_the_cap_are_budget_spent(): ...       # code 65
def test_a_final_round_is_never_budget_spent(): ...                    # incremental budget spent, final posts
def test_a_head_mismatch_is_refused(): ...                             # code 65
def test_a_local_adapter_without_record_is_record_required(): ...      # review() -> 64, status record_required
def test_record_on_a_pr_adapter_is_a_usage_error(): ...                # main([... "--record", f]) -> 64
def test_change_requests_after_the_first_final_add_incremental_rounds(): ...
```

- [ ] **Step 2: Run** — expect FAIL.
- [ ] **Step 3: Implement** the `reviewer_state` functions above (reuse `local_review_marker`, `_LOCAL_RECORD_RE`, `change_requests_after`; read the author from `comment["user"]["login"]`), then `local_review.record`: head check (reuse the catch-up loop; factor it out of `review` rather than copy it), parse + `validate_findings`, state via `agent_review_state(..., writer_check=deps.writer_check)`, refusals, then post `_agent_record_body(record, findings)` — a visible list `- **<severity>** \`path:line\` title — <disposition>` (no `:line` when `None`), capped at `_MAX_LISTED`, ending with a `<sub>` line saying it was recorded by `local_review.py --record` and is not a review request. `review()` returns `record_required` for a local adapter. `main()` routes `--record`.
- [ ] **Step 4: Run** new tests + `uv run pytest tests/template/test_local_review.py -q` — PASS.
- [ ] **Step 5: Commit** `"local_review: record a round the agent ran (#164)"`, push.

### Task 3: Reviewer state for a local adapter

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/reviewer_state.py` (`collect_state`, `main`)
- Test: `tests/template/test_harness_reviewer.py`

**Interfaces:**
- Consumes: `agent_review_state`, `ACCEPT_ALL` (Task 2).
- Produces: `collect_local_state(repo, pr, adapter, caps, *, gh=_gh_json, writer_check=ACCEPT_ALL) -> dict`; `collect_state` returns it when `adapter.kind == "local"` (before any GraphQL). Keys (spec §5): `head_sha`, `merge_state_status`, `base_ref`, `reviewer`, `reviewer_name`, `check_name` (`""`), `notes`, `trigger_comment` (`""`), `verdict` (`pass` if `head_final.open == 0`, `findings` if > 0, `none` without), `open_findings: []`, `unthreaded_findings: []`, `unindexed_threads: 0`, `unresolved_thread_total: 0`, `needs_trigger: False`, `review_running: False`, `final_review_comment: None`, `final_review_outcome` (`finished` with a head final, else `not_requested`), `needs_final_review`, `rate_limit: {"limited": False}` (match the shape `rate_limit_state` returns for "not limited"), `local_review` (the Task 2 dict), `round_budget: None`.

- [ ] **Step 1: Write the failing tests** (fake `gh` returning the PR JSON, comments, reviews):

```python
def test_a_clean_final_on_the_head_passes(): s = collect_local_state(...); assert s["verdict"] == "pass" and s["final_review_outcome"] == "finished"
def test_an_open_finding_on_the_head_reads_findings(): ...   # verdict "findings", head_final["open"] == 1
def test_no_final_on_the_head_reads_none(): ...              # final on OLD only -> verdict "none", not_requested
def test_another_reviewers_marker_does_not_count(): ...      # record reviewer "coderabbit" -> head_final None
def test_the_newest_final_on_a_head_counts(): ...            # open 1 then open 0 on HEAD -> verdict "pass"
def test_collect_state_never_reads_graphql_for_a_local_adapter(): ...  # fake gh raises on "graphql"
```

- [ ] **Step 2: Run** — FAIL. **Step 3: Implement** (REST: `pulls/{pr}` for head/base/`mergeable_state` → map to the GraphQL `mergeStateStatus` vocabulary, or read `mergeStateStatus` via `gh pr view --json mergeStateStatus,headRefOid,baseRefName`, which needs no GraphQL budget concern; pick the `gh pr view` form). `main` prints it unchanged. **Step 4: Run** all `tests/template/test_reviewer_state*.py` + new — PASS. **Step 5: Commit** `"reviewer_state: state for a local adapter (#164)"`, push.

### Task 4: The gates

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/review_gate.py` (`gate_status`)
- Modify: `.agents/skills/resolve-pr-concerns/scripts/merge_gate.py` (`_reviewer_blockers`, `evaluate_gate`, `collect_and_evaluate`)
- Test: `tests/template/test_harness_reviewer.py`

**Interfaces:**
- Consumes: Task 3 state.
- Produces: `review_gate._agent_gate_status(state) -> tuple[str, str]`, dispatched first in `gate_status` when `state["local_review"].get("kind") == "local"`. `merge_gate.evaluate_gate(..., agent_final: dict | None = None, agent_review: bool = False)`; with `agent_review`, the verdict/final-outcome/trigger blockers are skipped and replaced by the two below.

Exact meanings (clip with `_clip`):
- no `head_final` → `("failure", f"{name}: no final round on {sha7}: record one with local_review.py --record --final")`; when `unverified_authors` is non-empty, instead `("failure", f"{name}: could not verify write access for {', '.join(logins)}; see references/reviewers/harness.md")`.
- `open > 0` → `("failure", f"{name}: {open} finding(s) unanswered on {sha7}")`.
- else `("success", f"{name}: final round on {sha7}, {findings} finding(s) answered")`, with `" (inline)"` appended when `fresh_context` is false.
- merge_gate blockers: `f"{name} has no final round on the current head — record one with local_review.py --record --final"`; `f"{open} {name} finding(s) unanswered on the current head"`.

- [ ] **Step 1: Write the failing tests**: one per description above (gate), the "(inline)" suffix, a moved head (final on OLD, head HEAD → failure naming HEAD's sha7), and merge_gate's two blockers plus "no trigger advice" (`"trigger" not in " ".join(blockers)`), and that a CODEOWNERS / docs-only order in `_want` is unchanged (reuse an existing `_want` test pattern with a local state).
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** `test_review_gate.py`, `test_merge_gate.py` + new — PASS. **Step 5: Commit** `"review_gate, merge_gate: gate a local adapter on its head's final round (#164)"`, push.

### Task 5: `wait_for_pr_checks.py` with a local adapter

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/wait_for_pr_checks.py` (`_check_names`, `main`'s expected bots, any bot-review read keyed on the adapter)
- Test: `tests/template/test_harness_reviewer.py`

- [ ] **Step 1: Failing tests**: `_check_names` over a config with a local adapter skips it; with a local adapter active, the expected bots are empty (waits on CI only) and the bot-review path is never consulted (follow the existing `test_wait_for_pr_checks.py` patterns for the `"active": null` case and mirror them).
- [ ] **Step 2–4:** run (FAIL), implement (`kind == "local"` behaves like `"active": null` for waiting, but the adapter is loaded and validated), run `test_wait_for_pr_checks.py` + new (PASS).
- [ ] **Step 5: Commit** `"wait_for_pr_checks: a local adapter waits on CI only (#164)"`, push. **L1 ends here**: `make lint` and `make machinery_tests` green.

### Task 6 (L2): Writer-only markers

**Files:**
- Modify: `reviewer_state.py` (`make_writer_check`, `collect_state` wiring), `local_review.py` (`real_deps`), `review_gate.py` (nothing beyond Task 4 if it already reads `unverified_authors`)
- Test: `tests/template/test_harness_writer_check.py`

**Interfaces:**
- Produces: `make_writer_check(repo: str, gh: Callable[[Sequence[str]], Any] = _gh_json) -> WriterCheck`, cached per login: `gh(["api", f"repos/{repo}/collaborators/{login}/permission"])["permission"]` in `("admin", "write")` → `"writer"`, other values → `"not_writer"`; `CalledProcessError` whose stderr contains `404` or `Not Found` → `"not_writer"`; any other `CalledProcessError` → `"unverified"`. `collect_state` (local kind) and `local_review.real_deps()` use it.

- [ ] **Step 1: Failing tests**: `write`/`admin`/`maintain`-as-`write` → writer; `read`/`none` → not_writer; 404 → not_writer; 403 → unverified; one `gh` call per login across many markers; a non-writer's final marker on the head leaves `head_final` None and the gate fails "no final round"; an unverifiable author's marker makes the gate say "could not verify write access"; a non-writer's incremental markers don't spend the budget.
- [ ] **Step 2–4:** FAIL → implement → PASS (`uv run pytest tests/template -q`).
- [ ] **Step 5: Commit** `"reviewer_state: count harness markers only from writers (#164)"`. Then `make lint` on this layer, `gh stack push`.

### Task 7 (L3): The `harness` adapter, its prompt, docs, and the switch

**Files:**
- Modify: `.github/pr-reviewer.json` — add `"harness": {"kind": "local", "display_name": "Harness reviewer", "notes": null}`; `"active": "harness"`.
- Create: `.agents/skills/resolve-pr-concerns/references/reviewers/harness.md`
- Modify: `.agents/skills/resolve-pr-concerns/SKILL.md` — remove Step 1b and every pointer to it (lines ~21, 52, 95, 261, 267–270, 507, 550, 584); new section "Harness review rounds (a local adapter)" after "Local review rounds"; the `"active": null` paragraph says there is no review at all and points to `harness`; Step 7's bar covers `local_review.kind == "local"` (final round on the head, every finding answered, the `review-gate` description).
- Modify: `.agents/rules/shared/pr-reviewer-auto-trigger.md` — local adapter: no trigger or final-review comment, rounds via `local_review.py --record`; template ships `"active": "harness"`; requiring `review-gate` with `harness` means every PR needs a writer's recorded round (Dependabot/App/agent-less PRs included).
- Modify: `README.md:155-158` — template ships the harness reviewer; the same requirement sentence; how to switch to an app reviewer.
- Modify: `tests/template/test_pr_reviewer_seam.py` — field/allow-list/preflight checks apply to `pr` adapters only; a local-adapter shape check; `test_step_1b_pre_pass_is_gone` (no "Step 1b" / "pre-pass" in `resolve-pr-concerns/SKILL.md` or the rule); notes-file checks (switching caveat, guidelines wiring) apply to `harness.md` too.

`harness.md` contents (spec §7, §4): the switching caveat; how a round runs (dispatch → verify each finding → dispositions → `--record` before pushing fixes → final round on the final head); **the reviewer-subagent prompt** as one fenced block, harness-neutral, with placeholders `{range}`, `{issue}`: inputs are only the diff for `{range}`, the issue body and the repo rules (`AGENTS.md`, `.agents/rules/`, this file); each finding verified against the code with a failure scenario; output only the JSON array of `severity/path/line/title/body` (no dispositions), `[]` when clean; how to pick the range (incremental: newest recorded round's head..HEAD; final: `merge-base HEAD origin/<base>`..HEAD); the no-subagent fallback (`--inline`); the statuses; the threat model and advisory note; the PRs-without-an-agent requirement; how `review-gate` reads it and that the first live gate runs on the PR after this one merges.

- [ ] **Step 1: Failing tests**: the seam tests above (`uv run pytest tests/template/test_pr_reviewer_seam.py -v` → FAIL).
- [ ] **Step 2: Write** the config, notes, SKILL.md, rule and README changes.
- [ ] **Step 3: Run** `uv run pytest tests/template -q` — PASS; `grep -n "Step 1b\|pre-pass" .agents/skills/resolve-pr-concerns/SKILL.md .agents/rules/shared/pr-reviewer-auto-trigger.md` — no output.
- [ ] **Step 4: Run** `python3 .agents/skills/resolve-pr-concerns/scripts/single_flight.py suite -- make pr_check` — exit 0.
- [ ] **Step 5: Commit** `"Ship the harness reviewer as the template's active reviewer (#164)"`, `gh stack push`.
