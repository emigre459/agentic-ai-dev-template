# agentic-ai-dev-template

A template repo that seeds new repos with AI-powered development best
practices — CI/CD, testing, agent rules/skills, and repo settings — for either a
Python backend or a React + TypeScript frontend.

<!-- INTERVIEW:start -->
## Two ways to use this repo

**1. Start a new repo from this template.** You get one of the two stacks, CI, repo
settings and the agent infrastructure, and the skills come already installed.
- [Start here: initialize this template](#start-here-initialize-this-template),
  the prompt that walks you through setup
- [What this template provides](#what-this-template-provides) and
  [Prerequisites](#prerequisites)

**2. Install the skills into a repo you already have.** This repo is also a
versioned source of harness-agnostic dev-workflow skills (`build-from-issue`,
`resolve-pr-concerns`, `plan-issues`, …). You install them with the `skills` CLI
and keep them current with a nightly update PR, without adopting the template.
- [The skills](#the-skills): what each one does
- [Installing the skills](#installing-the-skills): `npx skills add emigre459/agentic-ai-dev-template#vX.Y.Z`
- [Adopting the kit in an existing repo](#adopting-the-kit-in-an-existing-repo):
  the nightly update and drift-check workflows
- [Customizing the skills in your repo](#customizing-the-skills-in-your-repo):
  how to change a skill's behavior without editing the vendored copy
- [Staying up to date](#staying-up-to-date) and [The drift check](#the-drift-check)
- [Agent hooks](#agent-hooks): the command gate isn't installed by the `skills`
  CLI, so copy `.agents/hooks/` and the registration file for your harness by hand

## Start here: initialize this template

Paste the prompt below into your agentic coding harness (Claude Code, Cursor, …).
It interviews you, validates the local checkout and exact GitHub target, then
initializes the chosen stack through a pull request. Repository settings are
applied in two phases so the first PR is not blocked on CI jobs that do not exist
on `main` yet.

```text
You are initializing a new repository created from the
agentic-ai-dev-template repo. Drive this end to end.

FIRST: use your harness's native structured-interview tool if you have one
(e.g. Claude Code's AskUserQuestion, Cursor's equivalent) to ask the questions
below — these are easier to answer than free-form text. Only fall back to plain
chat questions if no such tool exists. Ask ONE question at a time.

Interview:
1. Is this a FRONTEND or BACKEND repo?
2. Confirm the stack, seeded with sensible defaults:
   - Backend default: Python 3.13 + uv (black, ruff, mypy, pytest, bandit).
   - Frontend default: Vite + React + TypeScript + bun
     (Biome [opinionated formatting], Vitest, tsc).
   The two shipped stacks are the only supported choices today; other
   languages/frameworks are a future template extension.
3. What is the project NAME (short, kebab-case) and a ONE-LINE description?
4. Should a PR that only touches docs (prose, tables and images under `docs/`,
   top-level Markdown other than AGENTS.md/CLAUDE.md) pass review-gate without a
   PR review? It still needs CI. Default: no.
5. Confirm the exact target GitHub repository in `owner/repository` form. First
   show `git remote -v`, the current branch and its tracking branch, and
   `gh auth status`. Store the confirmed value as `TARGET_REPO`; never infer it
   again from the current branch. If this is a fork, use `origin` for the fork and
   `upstream` for the template source.
6. For a backend, show the derived Python import package (`my-project` becomes
   `my_project`) and confirm it is acceptable.
7. Set up the GitHub App that opens the nightly skills update PR? It takes two
   clicks (Create, then Install) and lets that PR land on its own. Options: now
   (recommended) / I'll use a fine-grained PAT / later (the nightly run fails
   until one is set).

THEN run, in order:
- Run the non-mutating preflight BEFORE creating anything:
  `make init_preflight STACK=<python|react> TARGET_REPO="$TARGET_REPO"`.
  It must confirm the tools, GitHub account, exact `origin` target, administrator
  permission, enabled GitHub Issues, and a clean working tree. If it fails, stop
  and fix the named condition. Never discard, overwrite, or silently include
  existing local changes; ask the user to commit or stash them first.
- Create a "project setup" issue and linked branch explicitly in `TARGET_REPO`:
    - `gh issue create --repo "$TARGET_REPO" --title "Project setup: initialize from agentic-ai-dev-template" --body "..."`
      (brief bullet-checklist body; if the repo already has epics on its board,
      parent the issue under the one that fits — otherwise standalone is fine
      for this one-time bootstrap).
    - `gh issue develop <N> --repo "$TARGET_REPO" --name chore/<N>-project-setup --base main --checkout`
- `make init STACK=<python|react> PROJECT_NAME="<name>" DESCRIPTION="<desc>"`
  (this promotes the chosen stack to root, prunes the other, and removes the
  template machinery; it also refuses to run if local changes appeared after
  preflight).
- `make apply_repo_settings_bootstrap TARGET_REPO="$TARGET_REPO"`. This applies
  PR/merge preferences and security settings but deliberately defers the new
  required CI checks and the merge queue until the workflow exists on `main`. It prints the planned
  operations and asks for confirmation. If the shell cannot answer, show the plan
  to the user, confirm through the interview tool, then rerun as
  `python3 scripts/apply_repo_settings.py --repo "$TARGET_REPO" --phase bootstrap --yes`;
  never skip confirmation.
- Only if the user answered yes to the docs-only question (4), opt in now so the
  file lands in the initialization commit:
  `cp .agents/skills/resolve-pr-concerns/references/docs-only-paths.example.json .github/docs-only-paths.json`.
  On no, skip this: without that file every PR needs a review.
- Question 7. After `make init` the skills come from the release pinned in
  `skills-lock.json`, which may predate the App script: if
  `.agents/skills/upgrade-deps/scripts/setup_skills_update_app.py` doesn't exist,
  use the PAT path even on "now". Whatever writes `.github/skills-update-lane.json`
  here, it lands in the initialization commit.
    - On "now", with the script present:
      `python3 .agents/skills/upgrade-deps/scripts/setup_skills_update_app.py --repo "$TARGET_REPO"`
      (add `--org <org>` for an org-owned repo) and walk the user through the two
      clicks. It waits up to 10 minutes for the Create click and reads the install
      confirmation from stdin, so run it as a background or long-timeout command,
      or ask the user to run it in their own terminal. If the wait is cut short,
      rerun it with `--no-browser` and paste the redirect URL from its form, or the
      bare `code=` value from the earlier run's redirect, within the hour (GitHub's
      code expires after one hour). If an App was created but its key was never
      collected, delete that App (`<repo-name>-skills-update` unless renamed) at
      https://github.com/settings/apps, or
      `https://github.com/organizations/<org>/settings/apps` for an org, before
      retrying: App names are unique.
    - On PAT: the user makes a fine-grained PAT on a dedicated machine account,
      never a person, with contents and pull requests: write on the repo. Run
      `python3 .agents/skills/upgrade-deps/scripts/setup_skills_update_app.py --repo "$TARGET_REPO" --environment-only`
      (it creates the `skills-update` environment), then
      `gh secret set SKILLS_UPDATE_TOKEN --env skills-update --repo "$TARGET_REPO"`
      (it prompts for the value; never put the token in argv). If the installed
      script has no `--environment-only` (skills older than the release that added
      it), run `gh secret set SKILLS_UPDATE_TOKEN --repo "$TARGET_REPO"` instead,
      and move it after the next skills update (see "Moving repo-level secrets into
      the environment"). Then write the lane file with the machine account's login:
      `printf '{"branch": "skills-update", "authors": ["%s"]}\n' "<machine-login>" > .github/skills-update-lane.json`.
    - On later, say the nightly run fails until a secret is set, and give the
      command.
- Review `git status`, `git diff --stat`, and `git diff --name-status`. Confirm the
  changes are only legitimate initialization output, then stage and commit:
  `git add -A && git commit -m "chore: initialize from agentic-ai-dev-template"`.
- Run `make deps && make pr_check` yourself to confirm the stack is green
  (`pr_check` mirrors CI: lint, security, coverage gate;
  fix anything red before proceeding).
- Reconfirm `git remote get-url origin` matches `TARGET_REPO`, push only there,
  and open the PR explicitly against the same repository:
  `git push -u origin HEAD` then `gh pr create --repo "$TARGET_REPO" --base main`.
  Populate the repository's PR template with the stack, settings result, and test
  evidence, and include `Closes #<N>`; do not replace the template with a one-line
  body. Tell the user to review and squash-merge it.
- AFTER the setup PR merges, update local `main` and run
  `make finalize_repo_settings TARGET_REPO="$TARGET_REPO"`. Show the final plan
  and honor its confirmation prompt (same `--yes` fallback, with `--phase final`
  and only after the user confirms). This second phase enables the required
  `lint`, `tests`, and `security` checks now that the CI workflow exists on main,
  and a **merge queue** on `main`. Tell the user that from then on PRs merge with
  "Merge when ready": the queue tests each PR against the latest `main` (plus any
  PRs queued ahead of it) and merges them in order, so nobody catches branches up
  by hand when several agents land work at once. GitHub offers merge queues only
  on organization-owned repos (public, or private on Enterprise Cloud); on any
  other repo the script prints a "no merge queue" notice, skips the rule, and PRs
  merge directly as before.
- Tell the user the template ships with the **harness reviewer** active
  (`"active": "harness"` in `.github/pr-reviewer.json`): the coding agent reviews
  each PR with its own fresh-context subagents and records every round on the PR
  (`.agents/skills/resolve-pr-concerns/references/reviewers/harness.md`), with no
  reviewer app and no trigger comments. Once `review-gate` is a required check,
  every PR needs a round recorded by a writer's agent: Dependabot and Renovate PRs,
  PRs a GitHub App opens outside the skills-update lane, and PRs pushed without an
  agent stay red until a writer's agent records one. If the new repo has a reviewer
  subscription, switch to it — it is configured per-repo, not inherited from the
  template:
    1. Install the reviewer's GitHub App on the repo and enable the repo on the
       vendor's side. For Cursor Bugbot: approve the Cursor app
       (https://github.com/apps/cursor/installations), then enable the repo at
       https://cursor.com/dashboard/bugbot/installation, and copy
       `.github/review-guidelines.md` to `.cursor/BUGBOT.md` for its noise
       filters. For CodeRabbit, follow
       `.agents/skills/resolve-pr-concerns/references/reviewers/coderabbit.md`.
    2. Set `"active"` in `.github/pr-reviewer.json` to that adapter's key
       (`"bugbot"` or `"coderabbit"`).
  With either reviewer, once reviews arrive, the user can add the vendor-neutral
  `review-gate` status to the `main` ruleset's required checks — never a reviewer
  app's own check (see `.agents/skills/resolve-pr-concerns/references/reviewers/`).

Do not use implicit GitHub repository detection for any mutation. Do not invent
settings, skip confirmation prompts, or continue after a preflight failure.
```
<!-- INTERVIEW:end -->

## What this template provides

- **Dual stacks** under `stacks/python` and `stacks/react`, each runnable and
  CI-green out of the box; `make init` collapses to the one you choose.
- **Shared agent infra:** `AGENTS.md` (single source of truth) routing to
  `.agents/rules/`, plus harness-agnostic skills in `.agents/skills/` (Claude Code
  reads them via the `.claude/skills` symlink; Cursor natively).
- **`Makefile` orchestration** with identical verbs across stacks
  (`make deps|format|lint|tests|coverage|security|pr_check`) and `make cc` to drive
  Claude Code.
- **Canonical repo settings** in `.github/repo-settings/` — applied first with
  `make apply_repo_settings_bootstrap` and finalized after the setup PR merges
  with `make finalize_repo_settings`, which also turns on a merge queue where
  GitHub offers one.

## The skills

Each skill reads `.agents/skill-config/<skill>.md` when the repo has one (see
"Customizing the skills in your repo"); the last column names what else it reads.

| Skill | What it does | Repo-owned config |
|---|---|---|
| `build-from-issue` | Issue to merge-ready PR: brainstorm, spec and plan, TDD, E2E, acceptance audit, PR, follow-up; on a definition-of-done card, verifies the epic's End-state and closes it | Branch pattern in its skill-config; `max-epic-children` in the shared `.agents/skill-config/kanban.md` when it files cards under an epic |
| `plan-issues` | Decompose an idea or epic into issue cards on the board; stops at the epic child cap and creates each epic's definition-of-done card | `max-epic-children` in the shared `.agents/skill-config/kanban.md` |
| `clean-up-kanban` | Board review, epic template and hygiene rules, epic child cap and definition-of-done card | `max-epic-children` (epic child cap) in the shared `.agents/skill-config/kanban.md` |
| `resolve-pr-concerns` | Drive an open PR to merge-ready: reviewer rounds, CI, human reviews | `.github/pr-reviewer.json`; `.github/docs-only-paths.json` and `.github/skills-update-lane.json` (opt-in) |
| `draft-pr-review` | Review someone else's PR for you: verify each finding, post them as a pending review you submit yourself; stack mode for dependent PRs | Finder, voice, severity labels and scratch dir in `.agents/skill-config/draft-pr-review.md` (default: `/code-review` finder, `local/pr-review/`) |
| `pr-check` | `make pr_check` under the single-flight lock | — |
| `run-tests` | `make tests`, the fast iteration target | — |
| `review-skill` | Validate a skill's structure and quality | — |
| `explain-diff` | HTML explanation of any diff, branch or PR, with a quiz | — |
| `explain-diff-merge-review` | Pre-merge review of a PR this session wrote | — |
| `release` | Publish the release release-drafter drafted, on your OK | `.github/release-drafter.yml` |
| `upgrade-deps` | Sweep mode: fold security fixes and a clean skills refresh into one PR, close routine and superseded update PRs. Refresh mode: bring every dependency current | `.github/dependabot.yml` (projects and grouping policy); the `skills-update` action's `branch` input |
| `update-project-memory` | Gate edits to `AGENTS.md` behind its line and character budget | Caps in `.agents/skill-config/update-project-memory.md` (default soft 120 lines, hard 150 lines / 9,000 chars) |
| `daily-update` | Your standup: merged, in flight, next up, cards that need an owner; Slack only when asked | Board and Slack channel in `.agents/skill-config/daily-update.md` (default: the repo's linked board, no channel) |
| `write-teaching-notebook` | The notebook a live test kit ships: before and after on the same input. Python only (`make init STACK=react` drops it) | `check-command` and `open-command`, and a read-only `before-source`, in `.agents/skill-config/write-teaching-notebook.md`, or the stack's `notebook` dependency group |

## Customizing the skills in your repo

The dev-workflow skills in `.agents/skills/` are **vendored**: a repo gets them from
this template, by creating the repo from it or with `npx skills add`. Updates replace
each skill folder wholesale (`npx skills update` deletes it and copies it in again),
so an edit inside a skill folder is silently lost. Outside this template, treat skill
folders as **read-only**. Put repo-specific behavior in the five files below, which
your repo owns, and send a fix to a skill itself upstream as a PR to this repo.

Every skill's `SKILL.md` opens with a `**Repo config first:**` line that sets the
rules:

- **Precedence**, highest first: your instructions in the session, then `AGENTS.md`
  and `.agents/rules/`, then `.agents/skill-config/<skill>.md` (or a shared
  `.agents/skill-config/<topic>.md`), then the skill's own defaults.
- **Hard stops no file can lift.** Only you can, explicitly, in the session:
  - merging without your one-off OK;
  - resolving review threads;
  - opening or calling ready a PR without the pre-PR check `pr-check-scope` requires (the full `make pr_check` unless the diff qualifies for the light check; if the repo has no `pr-check-scope` rule, the full `make pr_check`) and green CI;
  - weakening a gate;
  - deleting issues;
  - skipping a confirmation;
  - installing tools;
  - posting to an outside channel unasked;
  - widening access, or sending output outside the repo.

  An agent that meets a config line trying any of these skips it and tells you which
  line it skipped.

### `AGENTS.md`: always-on, repo-wide instructions

Read by every agent on every task. Keep it lean, and route detail to rules.

```markdown
## Project Overview
Billing service for the payments team. Never touch `src/legacy/` without asking.
```

### `.agents/rules/`: shared rules

One Markdown file per rule, with frontmatter saying when it applies. Route each rule
from `AGENTS.md`'s `## Rules` table.

```markdown
---
description: Every database migration ships with a down migration.
appliesTo: migrations/**
---

# Migrations are reversible

Each migration file defines both `upgrade()` and `downgrade()`.
```

### `.github/pr-reviewer.json`: structured settings

Names the active PR reviewer and its adapter and the review-round caps
(`review_rounds`). To use a reviewer this
template doesn't ship, add an adapter entry and point its `notes` at a notes file your
repo owns. The skill reads it after any bundled notes; a path that leaves the repo or
names no file is rejected.

```json
{
  "active": "acme",
  "reviewers": {
    "acme": {
      "display_name": "Acme Review",
      "notes": "docs/reviewers/acme.md"
    }
  }
}
```

(A reviewer-app adapter, `"kind": "pr"` or no `kind`, needs every field the shipped
`bugbot` and `coderabbit` entries have; the fragment shows only the new ones. A
`"kind": "local"` adapter, like the shipped `harness` one, takes only `kind`,
`display_name`, `notes`, and its review engine: `review_skill`, the skill that reviews
each round (the template names `superpowers:requesting-code-review`, from
https://github.com/obra/superpowers), and `fallback_prompt`, used where that skill
isn't installed. A developer can send their own rounds to another vendor's CLI from an
uncommitted `.github/pr-reviewer.local.json`; see
`.agents/skills/resolve-pr-concerns/references/reviewers/harness.md`.)

`review_rounds` caps how many review rounds a PR gets around its one final full
review. A misspelled key or a negative value fails loudly.

| Key | Default | What it caps |
|-----|---------|--------------|
| `max_incremental_before_final` | 1 | PR incremental reviews (the trigger comment) before the final full review |
| `max_incremental_after_final` | 3 | PR incremental reviews after it |
| `max_fix_iterations` | 5 | The fix loop's passes |
| `max_local_before_final` | 3 | Local review rounds before the final full review (a reviewer with `local_review`). For the harness adapter: incremental rounds before its first final round; a final round is never refused for budget |
| `max_local_after_final` | 3 | Local review rounds after it. For the harness adapter: incremental rounds after its first final round; a final round is never refused for budget |
| `local_rounds_per_change_request` | 2 | Local rounds each human change request submitted after the final full review adds to the after-final cap |

An adapter's optional `completion_signals` list says which GitHub records show a
review request finished when the reviewer posts no "finished" reply. Absent, it
defaults to a `check` plus a `review`, so a skills update alone unblocks a reviewer
that stopped replying; `[]` turns the completion signals off, so only the reply
patterns finish a request and the thread-count verdict fallback is off too: `[]`
reproduces the behavior from before completion signals, completion and verdict alike.

- `{"type": "check"}`: the reviewer's check run, matched by its app (`bot_logins`)
  and `name` (default: the adapter's `check_name`). `sources` is `["check_run"]`
  (default), `["status"]` or both; reading commit statuses requires a
  `not_reviewed_pattern`, because a status can't say it was skipped.
  `not_reviewed_pattern` (default `(?i)\b(?:skipped|rate[- ]limited)\b`) marks a
  finished check whose title or description says it didn't review.
  `auto_skip_pattern` (optional, no default) marks a skipped check whose title or
  description says it skipped an *automatic* review, such as the one a push or a
  PR opening starts when the repo turned automatic reviews off. It acts only on a
  check that already reads as a skip (a `SKIPPED` conclusion, or a match for
  `not_reviewed_pattern`). Such a check never answers a review request: the next
  check or a review decides, and until then the request is `pending`. The shipped
  CodeRabbit adapter sets it to `(?i)automatic reviews are disabled`. Add it to a
  repo's own adapter only in the change that updates its skills to a release that
  supports it: an older `reviewer_state.py` fails on the unknown key, which breaks
  every run.
- `{"type": "review"}`: a submitted reviewer review with text.

A reply that matches a reply pattern still decides first. Reading check runs needs
`checks: read` on the gate workflow (below); without it only the review signal and
the replies work.

### `.github/docs-only-paths.json`: the opt-in docs-only lane

Optional; the template ships none, so by default every PR needs a review. With it on
the default branch, `review-gate` passes a PR whose every changed and renamed-from
path is on the list as `docs-only: no review required` (CI still runs, and a path
owner's approval is still required). To opt in, copy the shipped example, which
allows prose, tables and raster images under `docs/` and top-level Markdown, never
`AGENTS.md` or `CLAUDE.md`:

```bash
cp .agents/skills/resolve-pr-concerns/references/docs-only-paths.example.json .github/docs-only-paths.json
```

Edit its `dirs`, `dir_suffixes`, `top_level_suffix` and `excluded_names` to fit the
repo. A malformed file opts out: no PR is docs-only.

### `.github/skills-update-lane.json`: the opt-in skills-update lane

Optional; the template ships none. With it on the default branch, `review-gate`
passes the nightly update PR on both halves (the path owner's approval and the
review) as `skills-update: tag-pinned skills only, no review required`, so the PR
can merge on its own once CI is green. The PR must come from the file's `branch`, be
opened by one of its `authors`, have its head pushed by one of its `authors` (the
newest push on the branch, per GitHub's repository activity log), and touch only
`skills-lock.json` and the folders (`.agents/skills/<name>/`,
`.claude/skills/<name>/`) of skills whose lock `ref` is a `vX.Y.Z` tag. Anything
else, such as a skill that follows a branch, any other path, or anyone else's PR,
still needs the owner and the review. A push to the branch by anyone else, the
Update branch button included, takes the PR out of the lane until the bot pushes a
fresh head. CI still runs. "Pushed by the bot" holds because the bot's token can
only be minted on the default branch: its secrets live in the `skills-update`
environment (see "Staying up to date").

The file names the PR's author:

```json
{"branch": "skills-update", "authors": ["my-repo-skills-update[bot]"]}
```

For the App, the login is `<slug>[bot]`, and `setup_skills_update_app.py` writes the
file for you (see "Staying up to date"). For a PAT, it is the login of the machine
account that owns the token. To write it by hand, copy the example and edit it:

```bash
cp .agents/skills/resolve-pr-concerns/references/skills-update-lane.example.json .github/skills-update-lane.json
```

The tradeoff: upstream skill text reaches your agents without anyone reading it. That
is why only tag-pinned skills (released upstream versions) qualify. The file must
never list a person: the lane trusts its `authors`, so a person on it could land
unreviewed skill changes. A malformed file opts out. A person may still need to
resolve a reviewer's thread, since the `main` ruleset requires every thread resolved.

### `.github/release-pin-lane.json`: the template's release-pin lane

Only the template has this file; `make init` deletes it. The template's `main`
requires `review-gate`, and the re-pin PR that `release.yml` opens after each release
("Cutting a release") has no agent behind it to record a review. The file names the
bot that opens it, and `review-gate` passes that PR as `release-pin: template skills
lock only, no review required`. The branch and path are fixed in `review_gate.py`, so
editing the file can't widen them. The PR must:

- be opened by one of the file's `authors`, with its head pushed by one of them;
- go from a `release-pin-vX.Y.Z` branch in this repo (never a fork) into `main`;
- modify `.github/template-skills-lock.json`, and nothing else.

A push by anyone else, the Update branch button included, takes the PR out of the
lane. Only a run on `main` can mint the bot's token (the `skills-update`
environment), and the required `skills drift` check holds the lock's content: every
entry must name this repo as its source and match the hash at one `vX.Y.Z` release tag
(or, in a lock with no tags at all, the skill files on the branch). Never
list a person in `authors`.

### `.agents/skill-config/<skill>.md`: notes for one skill

Optional, one file per skill, named after the skill's folder. The skill reads it
before doing anything else and applies it on top of its defaults. In-repo paths and
conventions are fair game:

```markdown
<!-- .agents/skill-config/build-from-issue.md -->
- Write specs under `docs/design/` instead of `docs/superpowers/specs/`.
- Our E2E target is `make smoke`.

## Branch pattern

`{issue-number}-{kebab-case}`, required. Examples: `42-retry-failed-webhooks`; a
stack layer, `42-l2-retry-queue`. Launcher names such as `issue-42`,
`<user>/<slug>` and `worktree-<name>` don't match, so the skill renames them.
Why: `scripts/dev_env.sh` names each worktree's database after the leading issue
number.
```

`build-from-issue` defaults to `{issue-number}-{kebab-case}` when no pattern is set.
Its Step 1a renames a fresh launcher-named workspace (no commits, nothing pushed, no
PR) to the pattern before the first commit. Any other non-matching branch goes
through the usual mismatch question first; a pushed one is renamed only after you
agree, and an open PR's head is never renamed, because GitHub closes a PR whose head
branch is renamed. Set the pattern when your
tooling parses the issue number out of a branch name (a per-worktree database or
container name, a CI job keyed on the issue): a branch that doesn't match is
invisible to that tooling, and to the in-flight check that keeps two sessions off
the same card. Say why in the file, so the next reader knows what breaks.

A line like `Merge the PR yourself once CI is green.` would be skipped and reported:
merging without your one-off OK is a hard stop.

**Shared topic files.** A setting several skills read lives in
`.agents/skill-config/<topic>.md`, named after its topic rather than any one skill,
so no skill's config steers another. It ranks like a skill's own config. The only
one today is `.agents/skill-config/kanban.md`, for board conventions that
`clean-up-kanban`, `plan-issues` and `build-from-issue` share:

```markdown
<!-- .agents/skill-config/kanban.md -->
max-epic-children: 30
```

Without the file, the epic child cap is 20.

## Agent hooks

`.agents/hooks/` holds one harness-neutral command gate. It auto-allows a shell
command only when the command fits a small, strict grammar (no loops, groups,
unquoted `$` or unusual redirects) and every command in it matches an allow list, denies a repo-owned list
of banned patterns in shell commands and file edits, and gives no opinion on the rest.
Any doubt or error means no opinion, never a block. Policy lives in
`.agents/hooks/policy.json`; allow rules in the tracked `.claude/settings.json` apply in
every harness. Details, the policy schema and the recipe for adding a harness are in
[`.agents/hooks/README.md`](.agents/hooks/README.md).

| Harness | Status | Registration |
|---------|--------|--------------|
| Claude Code | Shipped | `.claude/settings.json` |
| Codex | Shipped (deny-only) | `.codex/hooks.json` |
| Copilot | Shipped (shell only) | `.github/hooks/command-gate.json` |
| Gemini CLI | Shipped | `.gemini/settings.json` |
| Factory | Shipped | `.factory/hooks.json` |
| Augment | Shipped (deny-only) | `.augment/settings.json` |
| Cursor | Via `.claude` loading | `.claude/settings.json` |
| Devin | Via `.claude` loading | `.claude/settings.json` |
| Windsurf, Cline, Antigravity, Kiro, Amp | Follow-up | none yet |
| OpenCode | Not possible: JS/TS plugins only, no command hooks | none |

## Installing the skills

A repo created from this template already has the skills: `make init` installs the
release pinned in the template's `.github/template-skills-lock.json` (the last
re-pinned tag, not necessarily the newest release) and keeps that pin as the new
repo's `skills-lock.json`. To add them to any other repo,
install a release by its tag with the [skills CLI](https://github.com/vercel-labs/skills):

```bash
npx skills add emigre459/agentic-ai-dev-template#vX.Y.Z
```

This needs v0.2.0 or later: earlier releases can't be installed by the skills CLI.

- **Pin a tag, not a branch.** `#vX.Y.Z` records that tag as the skill's `ref` in
  `skills-lock.json`, so the install is reproducible and the update PR (below) moves
  it forward one release at a time. Without a `#` suffix the skills track the
  default branch tip, which can change under you.
- **Opt out of telemetry** with `DISABLE_TELEMETRY=1`, for example
  `DISABLE_TELEMETRY=1 npx skills add ...`. The nightly workflow below sets it for you.
- Commit `.agents/skills/` and `skills-lock.json` together. Edits inside a skill
  folder are not kept: see "Customizing the skills in your repo".
- **Any CLI version's lock works.** The skills CLI 1.8 writes lock version 2; older
  versions wrote version 1. The kit's own steps run the exact CLI version it pins
  (`.github/actions/skills-cli/package.json` in this repo, moved forward by Dependabot
  and shipped with each release), which reads both.

## Staying up to date

The `skills update` workflow (`.github/workflows/skills-update.yml`) runs nightly,
after any merge to `main` that changes `skills-lock.json` (every update to a vendored
skill rewrites it; edits to your own skills don't trigger a run), and by hand from
the Actions tab. It opens, or refreshes, one pull request
titled "Update agent skills" from the `skills-update` branch, labeled `dependencies`:

- Skills pinned to a tag move to the newest stable release of their source (not a
  draft, not a pre-release, tagged `vX.Y.Z`). Skills with no tag follow their branch.
- The branch is rebuilt on the latest `main` each run. With nothing to update, an
  open update PR is closed, so one made stale by another merge closes within minutes,
  the way a superseded Dependabot PR does. When another merge covers only some of
  the updates, the PR shrinks to the rest.
- It turns on auto-merge when it pushes or opens the PR (through the merge queue
  where the repo has one), so the PR merges once its required checks pass. That
  needs "Allow auto-merge" (Settings, General), which repos made from the template
  get from `merge-settings.json`. If turning it on fails, the run fails and prints
  `gh pr merge <N> --auto --squash` to run by hand. On a repo with no required
  checks, `gh` may merge the PR at once instead of waiting for CI, so require the
  checks (template repos get them from `make finalize_repo_settings`). Without the
  opt-in lane (below) the PR still needs its review and the path owner's approval
  before it merges.
- It runs the skills CLI version the kit pins, never `npx skills` at whatever version
  is newest, so a CLI release can't change your lock or its hash format under you. A
  newer CLI reaches you with the next release of the kit.

Which identity opens the PR decides whether its CI runs, so the workflow needs one
of these secrets (the workflow has no `GITHUB_TOKEN` fallback, because pushes made
with that token do not trigger CI). They are **environment secrets** of the
`skills-update` environment, which only the default branch may use: the workflow's
job's `environment:` names `skills-update` (with `deployment: false`, so the nightly
run leaves no deployment record; the branch rule still applies). A repo or org
secret would reach a modified
copy of the workflow run from anyone's branch, which could then mint the bot's
token and push as the bot (the skills-update lane trusts those pushes).

| Secret | Effect |
|--------|--------|
| `SKILLS_UPDATE_APP_CLIENT_ID` + `SKILLS_UPDATE_APP_PRIVATE_KEY` | A GitHub App you install on the repo, with contents and pull requests: write. Recommended. Its pushes trigger the PR's CI normally. Set both: with only one of them set, the nightly run fails. Store the App's **Client ID** (a string like `Iv23li...`, on the App's settings page under "Client ID"), not the numeric App ID. |
| `SKILLS_UPDATE_TOKEN` | A fine-grained personal access token with contents and pull requests: write on the repo. Its pushes trigger the PR's CI normally. Own it with a dedicated machine account, never a person: the lane trusts the token's login. Create the environment with the setup script's `--environment-only` (below), then set it with `gh secret set SKILLS_UPDATE_TOKEN --env skills-update --repo <owner/name>`, which prompts for the value. |

With neither, the nightly run fails with an error that names the setup command. To
create the App, run:

```bash
python3 .agents/skills/upgrade-deps/scripts/setup_skills_update_app.py --repo owner/repo
```

It first creates the `skills-update` environment, limited to the default branch,
and checks that the default branch's `skills-update.yml` runs in it (it stops and
shows the line to add if not). Then it opens GitHub's own pages and you click
Create, then Install. It stores the secrets in the environment (the key never
touches disk), lists any copies still at repo or org level with the commands to
remove them, and writes `.github/skills-update-lane.json` for the App's bot login,
which you commit (`--no-lane` skips it). For a personal repo only the repo's owner
can run it. To confirm the install, run "skills update" by hand from the Actions
tab. `--environment-only` creates the environment and prints how to put a PAT or an
existing App's secrets in it, without making an App.

Add `--org <org>` for an org-owned repo (a private App can only be installed on the
account that owns it). `--org-secrets` sets the secrets once for the org, and
`--existing-app <slug>` adds another of the org's repos to that App and its org
secrets (a personal repo needs its own App, or a PAT). Org secrets can't be limited
to a branch, so those two options leave the gap above open; the script says so.

Private repos get the environment too, on GitHub Free as well (GitHub's docs say
otherwise; a live test showed a Free account's private repo creates it, keeps its
secrets and refuses other branches). If GitHub ever refuses to create it, the
script stops with GitHub's error rather than putting the secrets at repo level.

On public repositories, GitHub disables scheduled workflows after 60 days without
repository activity (private repositories are not affected). If the nightly PR stops
appearing, open the Actions tab, pick "skills update" and re-enable it.

### Moving repo-level secrets into the environment

A repo set up before the environment existed has its secrets at repo level (or at
org level). The nightly run keeps working, but the gap stays open until they move:

1. Make sure the default branch's `.github/workflows/skills-update.yml` has
   an `environment:` naming `skills-update` under its `skills-update:` job (the
   template's form is `name: skills-update` with `deployment: false`; merge that first:
   a skills update never changes this workflow).
2. Run the setup script with `--environment-only`. It creates the environment and
   prints the exact steps for this repo.
3. Set each secret again with `--env skills-update` (secret values can't be read
   back, so they are re-set, not copied). For an App, copy its Client ID from the
   App's settings page and generate a new private key there; an App shared through
   org secrets gets an additional key, and its old key stays.
4. Check that `gh secret list --env skills-update --repo <owner/name>` shows every
   secret you use (a missing one silently falls back to its repo copy, so the run
   below would still pass). Run "skills update" by hand to prove it, then remove
   the old copies with the
   commands the script printed: `gh secret delete` for a repo secret, and taking
   the repo off a shared org secret's list (never deleting it, other repos use it).

### Adopting the kit in an existing repo

Besides the install above, an existing repo needs two small caller workflows, which
call the template's released actions by tag. Use the same `vX.Y.Z` as the install.

The first is the nightly update. Copy `.github/workflows/skills-update.yml` from the
template at that tag and change its one `uses: ./.github/actions/skills-update` line to
`uses: emigre459/agentic-ai-dev-template/.github/actions/skills-update@vX.Y.Z`.

A skills update never rewrites this workflow, in an adopting repo or in one made
from the template, so a change to it reaches you only when you recopy it. When
you move to a newer tag, recopy `skills-update.yml` from that tag and redo the
`uses:` edit. Recopy at the first release after v0.4.1: it adds the
`environment:` block (see "Moving repo-level secrets into the environment") and
drops the job's own token to `contents: read`, because every write goes through
the App or PAT token. One recopy picks up both.

The same holds for `.github/workflows/review-gate.yml`, if your repo has a copy: a
skills update never rewrites it. At the first release after v0.5.1, add `checks:
read` to its `permissions:`, the `check_run: types: [completed]` trigger, its
`if:` filter that skips `github-actions` check runs and check runs with no PR, and
the `github.event.check_run.pull_requests[0].number` operand of `PR:`, or recopy
the file from that tag. The pieces, copied from the file (the `if:` clause is appended
to the job's existing condition, and the new `PR:` operand goes between
`issue.number` and `inputs.pr`):

```yaml
on:
  # ... your existing triggers ...
  # The reviewer's check run finishing ends a review that submits no review. One
  # with no PR attached (a branch push, a fork PR) is skipped: recomputing every
  # open PR for it costs too much of the token's GraphQL budget, and the schedule
  # below heals it.
  check_run:
    types: [completed]

permissions:
  # ... your existing permissions ...
  checks: read

jobs:
  compute:
    if: (github.event_name != 'issue_comment' || github.event.issue.pull_request) && (github.event_name != 'check_run' || (github.event.check_run.app.slug != 'github-actions' && github.event.check_run.pull_requests[0]))
    steps:
      # ... in the "Post the review-gate status" step's env:
          PR: ${{ github.event.pull_request.number || github.event.issue.number || github.event.check_run.pull_requests[0].number || inputs.pr }}
```

No Actions setting is involved. Without them, the gate can't
read the reviewer's check run, so only agents (not the gate) see a clean review
that submitted no review; `reviewer_state.py` reports `check_signal.state:
"unavailable"` with the fix, and the gate logs it as a warning. A completed check
run with no PR attached (a branch push, or a fork PR) is skipped, and the 30-minute
schedule heals it and anything else a run misses.

At the first release after v0.6.2, also switch the gate's `pull_request_target:`
trigger to `pull_request:` (same types), and append the fork skip to the job's
`if:`, or recopy the file from that tag. Since 2026-12-02 GitHub blocks
`pull_request_target` on public repos that have no Actions policy allowing it, so
in a public repo every run for an opened PR or a push ends in `startup_failure`,
and a new head gets no `review-gate` status until a comment, a check run or the
schedule arrives. A fork PR's `pull_request` token is read-only, so its runs are
skipped and the schedule heals them:

```yaml
on:
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review]

jobs:
  compute:
    if: <your existing condition> && (!github.event.pull_request || github.event.pull_request.head.repo.full_name == github.repository)
```

The second is the drift check, a job in your CI workflow. Name it `skills drift`, so
it can be a required check. It only reads the repo, so it keeps its token read-only;
without a `permissions:` block here or at the top of your workflow, CodeQL flags the
job (`actions/missing-workflow-permissions`):

```yaml
  skills-drift:
    name: skills drift
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-node@v7
        with:
          node-version: "22"
      - uses: emigre459/agentic-ai-dev-template/.github/actions/skills-drift@vX.Y.Z
```

Keep the copied workflow's `environment:` block (`name: skills-update`): its secrets live in
that environment. Give it a secret to open the PR with (see "Staying up to date"):

```bash
python3 .agents/skills/upgrade-deps/scripts/setup_skills_update_app.py --repo owner/repo
```

Your CI workflow's `skills drift` job must run on `pull_request`, `push` to `main`
and `merge_group`, so the required check reports on the update PR and in the queue.

Then add `skills drift` to the required checks of your `main` ruleset (repos made
from the template get this from `make finalize_repo_settings`).

## The drift check

`skills drift` fails a pull request when a vendored skill no longer matches the hash
recorded for it (`computedHash`) in `skills-lock.json`: an edited, added or deleted
file inside a skill folder, or a skill folder that is missing. It is the guard behind
"treat skill folders as read-only".

In your repo it asks the skills CLI itself, at the version the kit pins:
`npx skills check` hashes each installed skill against the lock. Its verdicts:

- `DRIFT <skill>`: the skill's files changed. The check fails.
- `MISSING <skill>`: the skill's folder (with its `SKILL.md`) is gone. The check fails.
- `UPDATE <skill>`: a newer version exists upstream, for a skill that follows a
  branch instead of a tag. The check passes: moving it is the update PR's job.

The CLI reads each skill's source from GitHub, so the job needs network access; it
uses the job's own token for those reads. A CLI run that fails for another reason, such
as a network error, fails the check rather than passing it: re-run the job. In this
template the check runs offline instead, against its own skills and its own lock,
`.github/template-skills-lock.json`.

Here it also fails an entry that `make skills_lock` would not have written
(`ENTRY <skill>`: another `source`, path or field, or a `ref` that isn't the lock's one
`vX.Y.Z` release tag), and a released skill the lock leaves out (`UNLOCKED <skill>`).
`make init` installs each entry in a new repo, whose nightly update then follows its
`source`.

Here it also runs `skills-lock.mjs lag`, which asks GitHub for the latest published
release and compares it with the ref in the lock:

- `IN SYNC:` the lock's ref is the newest release. The check passes.
- `NO RELEASE:` no release is published yet. The check passes.
- `LAG (warning):` a newer release is under 24 hours old. The check passes with a
  warning annotation, giving the re-pin PR time to merge.
- `LAG:` the newest release is 24 hours or more ahead of the lock. The check fails.
  `skills drift` is a required check, so after 24 hours every PR fails it until a
  re-pin lands; the re-pin PR itself passes.
- A `gh` error fails the check (exit 2).

When it fails:

- To keep repo-specific behavior, undo the edit and put it in
  `.agents/skill-config/<skill>.md`. A fix to the skill itself goes upstream as a PR.
- When the skills CLI or the update PR changed the skills, the lock file changes in
  the same commit. A skill folder that changed with no lock change is an edit, so
  the check fails.

Run on your machine, the check can report drift that CI does not. It hashes every
file on disk (except `__pycache__` folders and files named `metadata.json`, which the
CLI leaves out), so an untracked file inside a vendored skill, such as a `.DS_Store`,
changes the hash. CI runs it on a clean checkout, which is the result that counts. To
reproduce a failure locally, first remove the untracked files
(`git clean -n .agents/skills` lists them).

## Cutting a release

Releases are drafted for you and published by hand. On every push to `main`,
`release-drafter` (`.github/workflows/release-drafter.yml`) updates one draft GitHub
Release from the merged PRs, so there is no changelog file to maintain. Changing a
merged PR's label is not a push: re-draft by hand with
`gh workflow run release-drafter.yml --ref main` (or Actions, `release drafter`, Run
workflow).

**The version** comes from a label on each merged PR, and the largest bump wins:

| Label | Bump | Use for |
|-------|------|---------|
| `major` | X in vX.Y.Z | a breaking change |
| `minor` | Y | new functionality |
| `patch`, or no label | Z | everything else |

`make apply_repo_settings_bootstrap` creates these three, along with the other labels the
skills apply (all listed in `.github/repo-settings/labels.json`). `build-from-issue`
suggests a bump when it reads the card and applies the label once the PR exists.

Only a maintainer's label picks the bump. Dependabot labels its own PRs `major`,
`minor` or `patch` for the dependency's version jump whenever those three labels
exist, and a dependency's major is not yours. The `skip-release` label in the same
list turns that off: never put it on a PR, it works by existing. A repo set up
before it was added gets it from the label one-liner below, at a release that
includes it; the `release` skill checks for it, and for Dependabot-labeled PRs in the
draft, before each release.

**Publishing** is the `release` skill's job. It finds the draft, shows its version and
PR list, writes a summary of at most one paragraph, and asks you to approve both. Only
then does it push the tag (`vX.Y.Z`) at `main`'s head under your login, and run the
`release.yml` workflow (Actions, `release`, Run workflow, with required `summary` and
`version` inputs). That workflow runs only from `main`. It checks that release-drafter
still resolves the `version` you approved (for example `v0.2.0`) and that the tag is
already at `main`'s head, and fails without publishing if not, say because a label
changed since. Then it publishes the draft onto that tag with the summary on top. You
can do both by hand without the skill, pushing the tag with

```bash
git fetch origin && git push origin "$(git rev-parse origin/main):refs/tags/vX.Y.Z"
```

then running the workflow with the same inputs. Keep `$` out of the summary:
release-drafter substitutes `$VARIABLES` in it.

The workflow never creates the tag, so you can make releases yours alone: a tag
ruleset on `refs/tags/v*` that restricts creations, updates and deletions to repository
admins stops anyone else from pushing a release tag, with GitHub's rule-violation
message. (A workflow can't be let through such a rule in a personally owned repo,
which is why the tag is pushed by a person.)

The skill never publishes without your explicit OK for that release, and never merges
anything.

**The first release** needs a published release to compare with: release-drafter lists
the PRs merged since the last one and bumps its version. With none, it drafts `v0.0.1`
with no PRs listed and ignores the labels. `make apply_repo_settings_bootstrap`
publishes a `v0.0.0` baseline release in a new repo, at its initial commit. In a repo
that has no published release (this template before its first, or an existing repo
adopting the kit), the `release` skill offers to publish that baseline first, at a
commit you pick: by default the repo's first commit, so the first release lists every
PR merged so far.

**In this template**, a release is what consumer repos install: their nightly skills
update moves every pinned skill to the newest release, whether or not a skill changed.
So this repo's `.agents/skill-config/release.md` has the `release` skill list the
skills changed since the last published release, and when a release changes no skill,
recommend not releasing and leave the draft to collect PRs; you can still release
anyway. `make init` deletes that file, so a repo made from the template doesn't
inherit it. Each release also gets a follow-up, the re-pin: the `re-pin skills` job
in `release.yml` runs after `publish release`, runs `make skills_lock TAG=vX.Y.Z` on a
`release-pin-vX.Y.Z` branch (recording the tag and hashes in
`.github/template-skills-lock.json`), opens the PR "Pin the template's skills to
vX.Y.Z", turns on auto-merge, so it merges itself once the required checks pass (the
release-pin lane passes `review-gate` without a review), and
closes older `release-pin-*` PRs. It skips when a strictly newer release exists.
Repos made from the template start from that tag, with that file as their
`skills-lock.json`. It is a separate step because the tag cannot exist before the
release does. The `release` skill follows that PR to merged and judges the release by
its publish job. The template keeps no root `skills-lock.json`: the skills CLI hides
every skill a source repo's root lock lists, so `npx skills add` would find none.

The job pushes with the App or PAT secrets of the `skills-update` environment, so
they must be set once. Run the setup script, which first restricts the environment to
the default branch, so run it before any secret is added:

```bash
python3 .agents/skills/upgrade-deps/scripts/setup_skills_update_app.py --repo <owner/name> --no-lane
gh api repos/<owner/name>/environments/skills-update --jq .deployment_branch_policy
gh secret list --env skills-update --repo <owner/name>
```

The policy must not be null, and the secret list must show the secrets. A PAT works
with `--environment-only`. Until the secrets are set, the job fails after each
release, naming the script; the release itself is already out and unaffected. After
setting them, re-run the job. If a re-pin PR stays unmerged for 24 hours,
`skills drift` starts failing every PR (see the drift check).

**In your own repo**, the same flow works once it has the release pieces:
`.github/release-drafter.yml`, the `release-drafter.yml` and `release.yml` workflows,
and the labels (the three bump labels and `skip-release`). A repo made from the
template already has them; an existing
repo copies the files from the template at the tag it installed, and creates the labels
from the template's `.github/repo-settings/labels.json` at that tag (`--force` also
updates labels that already exist):

```bash
gh api -H "Accept: application/vnd.github.raw" "repos/emigre459/agentic-ai-dev-template/contents/.github/repo-settings/labels.json?ref=vX.Y.Z" > labels.json
jq -c '.[]' labels.json | while read -r l; do gh label create "$(jq -r .name <<<"$l")" --color "$(jq -r .color <<<"$l")" --description "$(jq -r .description <<<"$l")" --force; done
rm labels.json
```

A copied `release.yml` carries the `re-pin skills` job, which does nothing in your
repo: it needs `.github/template-skills-lock.json`, which only the template has. Its
`environment: skills-update` line makes GitHub create that environment if it doesn't
exist. If you don't want that, run the setup script's `--environment-only` yourself, or
delete the `re-pin` job from your copy. Without a published release
yet, let the `release` skill create the `v0.0.0` baseline (above).

## Prerequisites

| To… | You need |
|-----|----------|
| Run initialization preflight and repository settings | `git`, authenticated `gh`, repository administrator permission, enabled GitHub Issues, and **`python3`** available on PATH. |
| Initialize or work in a **React** repo | **`bun`** only — no Python toolchain at all. |
| Initialize or work in a **Python** repo | **`uv`** (Python 3.13). |
| Hack on the **template itself** (run `tests/template`, `make machinery_*`) | `uv` — the machinery's own test suite uses pytest. (Template maintainers only; not template *users*.) |

The preflight checks the selected stack's package manager before any mutation.
The initialization and repository-settings scripts themselves use only the
Python standard library.

## License

This project is licensed under the [MIT License](LICENSE).
