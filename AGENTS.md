# AI Agent Instructions — {{PROJECT_NAME}}

> This file is the single source of truth for AI assistants working in this repository.
> Shared cross-cutting rules live in `.agents/rules/` and are NOT duplicated here — treat them as authoritative for their declared scopes.

---

## Rules (read these; do not override them)

All shared, cross-cutting rules live in **`.agents/rules/`** — a platform-agnostic
directory that every coding agent (Claude Code, Cursor, …) must read and follow.
This is our team rule-sharing mechanism: durable conventions belong here, not in
any one developer's local agent memory. See `.agents/rules/shared/default-to-shareable-rules.md`.

Each rule is a Markdown file with frontmatter:
- `description` — one line; use it to judge whether the rule is relevant.
- `appliesTo` — optional glob hint. Map it to your own tool's mechanism (Cursor
  auto-attach `globs:`, Claude Code "load when working on matching files"). When
  absent or `alwaysApply: true`, the rule is relevant to every task.

| File | Applies to | Summary |
|------|-----------|---------|
| `.agents/rules/shared/push-every-commit.md` | always | Push to origin after EVERY commit (`-u` on the first) — the remote branch is the in-flight signal build-from-issue Step 0/11b and parallel sessions read |
| `.agents/rules/shared/no-hardcoded-waits.md` | always | Wait on the real event/state, not a fixed sleep; raw time only as the timeout, pacing through one named helper |
| `.agents/rules/shared/pr-check-scope.md` | always | Full `make pr_check` only when the diff can break the suite; otherwise the light check (lint + covering tests) and CI as the gate |
| `.agents/rules/shared/generalize-before-fixing.md` | always | Before planning, filing a card or writing a fix, run its checklist: fix the rule, not the instance |
| `.agents/rules/shared/skills-stand-alone.md` | `.agents/skills/**` | A skill never reads another skill's rules or runs its scripts; calls to one say what to do when it isn't installed |
| `.agents/rules/shared/*.md` | always / varies | Git, commit, issue-workflow, and meta conventions — read the directory |
<!-- STACK:python -->
| `.agents/rules/python/uv-python.md` | always | Use `uv` for all Python execution and dependency management |
| `.agents/rules/python/python-best-practices.md` | `**/*.py` | Style, type hints, TDD, API design, docstrings |
| `.agents/rules/python/no-blind-except.md` | `**/*.py` | Narrow excepts; catch-all only if it re-raises or a human agreed |
| `.agents/rules/python/tests-no-network.md` | `**/tests/**/*.py` | Default-lane tests can't reach the network (blocked in CI); mock, use an opt-in lane, or `enable_socket` with a reason |
| `.agents/rules/python/retries-through-tenacity.md` | `**/*.py` | Retries and polls go through one tenacity module; no hand-written loops; routine retries log at DEBUG |
| `.agents/rules/python/*.md` (others) | varies | dotenv loading, library-vs-scripts structure |
<!-- /STACK:python -->
<!-- STACK:react -->
| `.agents/rules/react/bun-react.md` | always | Use `bun` for all JS/TS execution and dependency management |
| `.agents/rules/react/react-best-practices.md` | `**/*.{ts,tsx}` | Components, hooks, Biome/Vitest/tsc conventions |
| `.agents/rules/react/no-blind-catch.md` | `**/*.{ts,tsx}` | Narrow catches and rethrow the rest; swallowing catch-all only if a human agreed |
<!-- /STACK:react -->

## Project Overview

{{DESCRIPTION}}

<!-- STACK:python -->
This is a **Python backend** project managed with `uv`. Source lives in `src/`,
tests in `tests/`. All quality gates run through the `Makefile`.
<!-- /STACK:python -->
<!-- STACK:react -->
This is a **React + TypeScript frontend** project built with Vite and managed with
`bun`. Source lives in `src/`. All quality gates run through the `Makefile`.
<!-- /STACK:react -->

## Quality Gates

Every change must pass `make pr_check` (lint + security + coverage) before a PR is
opened, or the light check `pr-check-scope` allows. Each stack's test config sets a
fixed per-test timeout that fails a hung test.

| Command | What it runs |
|---------|--------------|
| `make deps` | Install dependencies |
| `make format` | Auto-format the source tree |
| `make lint` | Format-check + lint + type-check |
| `make tests` | Unit tests |
| `make coverage` | Tests with an 80% coverage gate |
| `make security` | Dependency / SAST scan |
| `make pr_check` | `lint` + `security`, then `coverage` |
| `make apply_repo_settings_bootstrap TARGET_REPO=owner/repo` | Apply setup-safe repository settings before the initialization PR |
| `make finalize_repo_settings TARGET_REPO=owner/repo` | Enable final required CI checks and the merge queue after the initialization PR merges |
| `make cc` | Launch Claude Code with this repo's settings |

## Skills

Reusable agent workflows live in `.agents/skills/` (canonical). Claude Code reads
them through the `.claude/skills` symlink; Cursor reads `.agents/skills/` natively.
When writing or editing a skill, keep it harness-agnostic — see
`.agents/rules/shared/harness-agnostic-skills.md` (canonical paths, skill-root-relative
bundled files, and which `SKILL.md` frontmatter is portable vs Claude-Code-only).
Outside the template that publishes them, the vendored dev-workflow skills are
read-only (updates replace their folders): customize one through
`.agents/skill-config/<skill>.md`, `AGENTS.md`, `.agents/rules/` or
`.github/pr-reviewer.json`, never by editing `.agents/skills/` — see
`.agents/rules/shared/sync-core-dev-skills-upstream.md` and the README's
"Customizing the skills in your repo".
The `release` skill publishes the release that release-drafter drafts from merged
PRs, only on the user's explicit OK; label a PR `minor` or `major` to pick the
bump (no label means patch).

## Hooks

`.claude/hooks/run-tests-on-stop.sh` formats and runs tests when source files change
in a turn. `.agents/hooks/` holds the harness-neutral command gate: it forwards
allow-listed shell commands, defers everything else, and denies a repo-owned list of
banned patterns in shell commands and file edits.

## PR & Commit Guidelines

- Reference the issue in the PR body (`Closes #N`).
- Checkpoint-commit per logical slice (see `.agents/rules/shared/checkpoint-commits.md`).
- Squash-merge only; the `main` ruleset enforces PR review-thread resolution.
- Where GitHub offers it (org-owned repos), `main` uses a merge queue: merge with
  "Merge when ready", and don't merge `main` into a branch just because it's
  behind — the queue tests each PR against the latest `main`. Every required check
  must also run on `merge_group`, or the queue waits on it until it times out.

## Where LLM instructions live

`CLAUDE.md` imports this file so its contents load into every Claude Code session.
Shared rules live in `.agents/rules/` and are routed from the `## Rules` section
above. Skills live in `.agents/skills/`.
