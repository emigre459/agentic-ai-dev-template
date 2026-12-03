# CodeQL secret-name false positives — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close CodeQL alerts #12–#17 on `setup_skills_update_app.py` by renaming name-holding identifiers, with the printed output unchanged (#136).

**Architecture:** Pin the current output with tests first (they pass on `main`: they guard the rename), add a guard test for the old identifiers (RED), then rename.

**Tech Stack:** Python 3 stdlib script; pytest with the existing `FakeGh` (`uv run`).

**Spec:** `docs/superpowers/specs/2026-12-02-codeql-secret-name-false-positive-design.md`

Stack: none - one rename in one script plus its tests, well under the stack signals.

## Global Constraints

- Script: `.agents/skills/upgrade-deps/scripts/setup_skills_update_app.py`; tests: `tests/template/test_setup_skills_update_app.py`.
- The rename table in the spec, exactly. The constants' string values don't change.
- Printed output unchanged, byte for byte.

## Review Focus

1. **A missed reference** to an old name (in the script or the tests): `make machinery_lint` (ruff F821) plus the full test file catch it.
2. **Output drift** from a rename typo in an f-string: pinned by the exact-output tests in Task 1.
3. **A value-handling identifier renamed by accident** (`pem` on `AppCredentials`, `set_secrets`): grep the diff; `AppCredentials` and `set_secrets` must be untouched.
4. **CodeQL still flags something** (the heuristic matching a word not in the table): checked on the PR; any remaining alert is a Step 5 RED.

---

### Task 1: Pin the output, and guard against the old names

- [ ] **Step 1:** `test_main_done_lines_are_unchanged` (App run via `_create`, default config): the exact `Done:` block lines, copied from the current output, including the secrets line naming `SKILLS_UPDATE_APP_CLIENT_ID and SKILLS_UPDATE_APP_PRIVATE_KEY`.
- [ ] **Step 2:** `test_environment_only_output_is_unchanged`, parametrized over none-set, PAT-set, half-App (client ID only) and PAT-plus-half-App: the exact stdout from `main`, as literal strings.
- [ ] **Step 3:** `test_no_identifier_names_a_secret_name`: `[n for n in dir(app) if "SECRET_NAME" in n] == []`, and `app.SKILLS_UPDATE_VARS == ("SKILLS_UPDATE_APP_CLIENT_ID", "SKILLS_UPDATE_APP_PRIVATE_KEY", "SKILLS_UPDATE_TOKEN")`.
- [ ] **Step 4:** Run: Steps 1–2 PASS (they pin `main`), Step 3 FAILS. Commit + push.

### Task 2: Rename

- [ ] **Step 1:** Apply the spec's rename table in the script (with the comment at the constants), then in the tests.
- [ ] **Step 2:** `uv run pytest tests/template/test_setup_skills_update_app.py -q` passes; `make machinery_lint` is clean.
- [ ] **Step 3:** Commit + push.
