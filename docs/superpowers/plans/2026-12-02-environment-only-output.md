# --environment-only output — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `--environment-only` says which secrets are already set and prints steps only for what's missing; the leftover warning prints once, not as a command (#135).

**Architecture:** One new read (`environment_secrets`), a reworked print block in
`_environment_only`, and `move_steps` returning commands only, with the warning a
module constant both callers print after the commands.

**Tech Stack:** Python 3 stdlib script; pytest with the existing `FakeGh` (`uv run`).

**Spec:** `docs/superpowers/specs/2026-12-02-environment-only-output-design.md`

Stack: none - two small tasks in one script and its test file, well under the stack signals.

## Global Constraints

- Script: `.agents/skills/upgrade-deps/scripts/setup_skills_update_app.py` (stdlib only, numpy docstrings).
- Tests: `tests/template/test_setup_skills_update_app.py`, default lane (no network; `FakeGh`).
- Nothing the script creates or checks changes.

## Review Focus

1. **The env-secrets read fails** (a 403 for a non-admin token, a transient error): the run still exits 0 with the full steps and a "couldn't check" line. Pinned by `test_environment_only_unreadable_env_secrets_prints_full_steps`.
2. **The PAT is set and so is half an App**: NOT complete. The workflow fails on half an App whatever the PAT, so print the missing half plus how to delete the lone App secret. Pinned by `test_environment_only_pat_plus_half_app_is_not_complete` (corrected after the branch review).
3. **No leftovers**: no removal header and no warning. Pinned by `test_environment_only_no_leftovers_prints_no_warning`.
4. **App run with leftovers**: the warning appears once, not bulleted, after the commands and before the lane/prove lines. Pinned by `test_main_leftover_warning_prints_once_after_the_commands`.
5. **Existing tests** that don't configure env secrets must still pass (the fake returns an empty list by default).

---

### Task 1: The leftover warning prints once, after the commands

**Files:**
- Modify: `setup_skills_update_app.py` (`move_steps`; new `LEFTOVER_WARNING`; `_environment_only` and `_run` print it)
- Test: `tests/template/test_setup_skills_update_app.py`

**Interfaces:**
- Produces: `LEFTOVER_WARNING: str` (the existing sentence verbatim); `move_steps(...) -> list[str]` now commands only.

- [ ] **Step 1: Failing tests**
  - `test_move_steps_returns_only_commands`: `app.move_steps("owner/repo", 777, None, ["SKILLS_UPDATE_TOKEN"], [])` == `["gh secret delete SKILLS_UPDATE_TOKEN --repo owner/repo"]`; `move_steps(..., [], [])` == `[]`.
  - `test_main_leftover_warning_prints_once_after_the_commands` (App run via `_create`, `repo_secrets=["SKILLS_UPDATE_TOKEN"]`): `out.count(app.LEFTOVER_WARNING) == 1`; the line holding it doesn't start with `"  - "`; its index is after the `gh secret delete` line's and before `"Prove the install"`.
  - `test_environment_only_leftover_warning_prints_once` (`_env_only`, `repo_secrets=["SKILLS_UPDATE_TOKEN"]`): same three assertions, before `"Prove it"`.
  - `test_environment_only_no_leftovers_prints_no_warning`: no `"remove the copies"` and no `LEFTOVER_WARNING` in out.
- [ ] **Step 2:** `uv run pytest tests/template/test_setup_skills_update_app.py -k "move_steps or leftover_warning or no_leftovers" -q` → FAIL (no `LEFTOVER_WARNING`).
- [ ] **Step 3:** Move the sentence to `LEFTOVER_WARNING`; drop the append from `move_steps` (update its docstring); both callers print `f"    {LEFTOVER_WARNING}"` right after the bulleted commands when there are any. In `_run` the `couldn't check` fallback item gets no warning.
- [ ] **Step 4:** Whole test file passes.
- [ ] **Step 5:** Commit + push.

### Task 2: `--environment-only` says which secrets are set

**Files:**
- Modify: `setup_skills_update_app.py` (new `environment_secrets`; `_environment_only` print block)
- Test: `tests/template/test_setup_skills_update_app.py` (`_FAKE_GH`: answer `.../environments/skills-update/secrets` from `cfg["env_secrets"]` (default `[]`), or fail with `cfg["env_secrets_error"]`)

**Interfaces:**
- Produces: `environment_secrets(repo: str) -> list[str]` — the `SECRET_NAMES` present in the environment, in `SECRET_NAMES` order; raises `SetupError` when the read fails (via `_gh`).

- [ ] **Step 1: Failing tests**
  - `test_environment_secrets_lists_known_names_in_order(gh)`: `env_secrets=["SKILLS_UPDATE_TOKEN", "OTHER", "SKILLS_UPDATE_APP_CLIENT_ID"]` → `["SKILLS_UPDATE_APP_CLIENT_ID", "SKILLS_UPDATE_TOKEN"]`.
  - `test_environment_only_all_set_says_nothing_to_set`, parametrized over `[PAT]`, `[CLIENT_ID, KEY]`, `[PAT, CLIENT_ID]`: out contains `"Already set in the environment: "` with each name, `"Nothing to set."`, and no `"gh secret set"`.
  - `test_environment_only_half_app_prints_only_the_missing_step`: `env_secrets=[CLIENT_ID]` → `"gh secret set SKILLS_UPDATE_APP_PRIVATE_KEY --env skills-update --repo owner/repo < the-key.pem"` in out; no `"gh secret set SKILLS_UPDATE_TOKEN"`; no `"--body <client-id>"`. Mirror case `[KEY]` → `"--body <client-id>"` present, no `"< the-key.pem"`, no PAT.
  - `test_environment_only_none_set_prints_both_options`: default (`[]`) → PAT, client-id and key steps all present; no `"Already set"`.
  - `test_environment_only_unreadable_env_secrets_prints_full_steps`: `env_secrets_error="gh: HTTP 403"` → exit 0, all three steps, `"couldn't check"` in out.
  - Old-key note: extend `test_environment_only_repo_leftover_says_delete_old_key` with a case `env_secrets=[CLIENT_ID, KEY]` + `repo_secrets=[KEY]` → `"delete the old key"` absent.
- [ ] **Step 2:** Run them → FAIL.
- [ ] **Step 3:** `environment_secrets` (same pattern as `leftover_secrets.names`). In `_environment_only`: read it (catch `SetupError` → `None` = unknown); complete = PAT in set or both App names in set; print `Already set in the environment: <names>.` when any; then `Nothing to set.` or the missing steps (half App → only that App secret's step; none/unknown → today's block); the old-key note only when the App-key step printed.
- [ ] **Step 4:** Whole test file passes; `make machinery_lint`.
- [ ] **Step 5:** Commit + push.
