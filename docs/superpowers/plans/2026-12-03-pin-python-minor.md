# Pin the Python minor — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Both `.python-version` files pin `3.13`, tested; `uv_build>=0.13.8` (#137).

**Architecture:** Rewrite the pin test first (RED against `3.13.13`), then change the pins and the uv_build floor.

**Tech Stack:** pytest (`uv run`), TOML, plain-text pin files.

**Spec:** `docs/superpowers/specs/2026-12-03-pin-python-minor-design.md`

Stack: none - one small task (config plus its test), on the don't-stack list.

## Global Constraints

- Pin value `3.13` in `.python-version` and `stacks/python/.python-version`.
- `requires-python` stays `>=3.13.5,<3.14` in both pyprojects.
- `uv_build>=0.13.8,<0.14.0`.

## Review Focus

1. **The two pin files disagree** after an edit: `test_both_python_version_files_pin_the_same_minor` asserts one value.
2. **A future minor whose newest patch breaks `requires-python`** (e.g. a pin of `3.14` against `<3.14`): `test_newest_patch_of_the_pinned_minor_satisfies_requires_python` fails with the patch named.
3. **The manifest is unreachable** (offline run): the manifest test skips; the two local tests still run.
4. **A seeded repo's pin**: `test_initialize_python_promotes_and_prunes` asserts `3.13` after init.

---

### Task 1: Minor pin

- [ ] **Step 1:** Rewrite `tests/template/test_python_pin.py`: `test_both_python_version_files_pin_the_same_minor` (one value across both files, matching `3\.\d+`), and `test_newest_patch_of_the_pinned_minor_satisfies_requires_python` (newest `<pin>.x` in the manifest satisfies every clause of both pyprojects' `requires-python`; skip on `URLError`/`TimeoutError`). Add `assert (template_tree / ".python-version").read_text().strip() == "3.13"` to `test_initialize_python_promotes_and_prunes`.
- [ ] **Step 2:** Run both test files: the minor-pin test and the init assertion FAIL on `3.13.13`.
- [ ] **Step 3:** Write `3.13` to both `.python-version` files; set `uv_build>=0.13.8,<0.14.0`.
- [ ] **Step 4:** Both test files pass; `uv sync` and `make -C stacks/python tests` still resolve.
- [ ] **Step 5:** Commit + push.
