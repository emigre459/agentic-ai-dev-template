# Each dev-workflow skill works when installed alone (#124)

## Intent

A repo can install any subset of this template's skills (`npx skills add … --skill <name>`).
Today several skills only work when a sibling is installed too: they run a sibling's
script, or tell the agent to follow rules written in a sibling's `SKILL.md`. When the
sibling is missing, nothing errors: the agent reads a path that isn't there and
improvises. This change makes every shipped skill self-sufficient and adds a rule and a
mechanical check so new coupling doesn't creep back.

**The line (agreed 2026-12-01, during #123):** a skill never reads another skill's rules
or runs its scripts. An orchestrator may call another skill as a step, provided the step
says what to do when that skill isn't installed. Background mentions and see-also
handoffs are fine, written by skill name, never as a path into the other skill's folder.

## Goals

1. No skill runs a script from another skill's folder.
2. No skill needs another skill's text to do its own job: what it uses ships in its own
   folder.
3. Every call to another skill, and to the `superpowers` plugin, says what to do when the
   called skill isn't installed.
4. `review-skill`'s validator fails a skill whose text or `allowed-tools` points into
   another skill's folder.
5. A shared agent rule states the line and the reasons.

## Non-goals

- Changing what any skill does when all skills are installed. Behaviour with the full
  set stays the same; only the wording of where rules live and the fallbacks change.
- Decoupling from repo-owned files (`.agents/rules/`, `.agents/skill-config/*.md`,
  `AGENTS.md`, `Makefile`). Those belong to the repo, not to a skill, so reading them is
  fine. `build-from-issue` keeps reading `write-teaching-notebook`'s skill-config file.
- Keeping `explain-diff` and `explain-diff-merge-review`'s two `render.py` copies in sync
  (they are deliberately independent today; out of scope).
- Open PR #103 (`draft-pr-review`): it adds no cross-folder pointer; the stricter check
  will cover it once both merge.

## Anti-goals

- A shared folder or repo-level file that every skill reads: `npx skills add` would not
  ship it, so a fresh install would still lack the rules.
- Copies that silently drift: every duplicated file is pinned identical by a test.
- Fallbacks so vague they amount to "improvise". Each fallback names a concrete action.

## Approaches considered

**Board rules** (the `clean-up-kanban` sections `build-from-issue` and `plan-issues` rely on):

1. **One reference file, identical copies (chosen by the user).** Move `clean-up-kanban`'s
   rule sections into `references/kanban-conventions.md`; ship byte-identical copies in
   `build-from-issue` and `plan-issues`; a test fails when the copies differ. One text, no
   drift; each skill carries a section or two it doesn't use.
2. Each skill restates only what it uses, in its own words. Leaner, but three wordings of
   the same rules with nothing keeping them aligned.
3. A shared repo file (`.agents/skill-config/kanban.md`) all three read. Rejected: the
   skills CLI doesn't ship repo files, so consumers would have to hand-create it.

**Shared script** (`single_flight.py`): copy into each skill that runs it, with a test
pinning the copies identical (chosen by the user), versus letting copies drift as
`render.py` does.

**Where the check lives:** tighten `review-skill/scripts/validate.py`'s existing
cross-skill check (chosen by the user; consumer repos get it too), versus a template-only
pytest.

## Design

### 1. Agent rule: `.agents/rules/shared/skills-stand-alone.md`

Frontmatter `description` plus `appliesTo: ".agents/skills/**"` (relevant when writing or
editing a skill, not always-on). Content:

- **The line** (as above), with one example of each class: a rule-read ("follow
  clean-up-kanban §7"), a script-run (`<other skill dir>/scripts/x.py`), an allowed
  orchestrator call with its fallback, and an allowed background mention.
- **Why:**
  1. Repos install skills one at a time, so a sibling may be absent, and a step that
     points at a missing sibling fails silently: the agent improvises.
  2. `skills update` deletes and recreates each skill folder independently, so a path
     into another skill breaks when the two skills' versions drift.
  3. A skill that states its own rules can be reviewed and changed alone; a change to one
     skill can't quietly change another's behaviour.
- **How to share:** ship a copy in each skill and add the pair to the copy-sync test
  (§5); never point across folders.
- **Enforcement:** `review-skill`'s validator catches folder paths; the rule covers what
  a regex can't (a rule-read written with no path at all).

Add a row to `AGENTS.md`'s rules table through `update-project-memory` (budget check).
Link it from `harness-agnostic-skills.md`'s neighbourhood only if the budget allows; the
`AGENTS.md` row is the required pointer.

### 2. `single_flight.py` copies

- Copy `resolve-pr-concerns/scripts/single_flight.py` byte-for-byte to
  `build-from-issue/scripts/`, `pr-check/scripts/` and `upgrade-deps/scripts/`. The lock
  lives at `/tmp/<repo>-<uid>/suite.lock` keyed on the repo, not the script's location,
  so every copy queues on the same lock.
- Each skill runs its own copy: `python3 <skill-dir>/scripts/single_flight.py suite --
  make pr_check` (build-from-issue Step 11 and `references/stacked-prs.md`; pr-check's
  body; upgrade-deps' three call sites).
- pr-check's `allowed-tools`: `Bash(python3 .agents/skills/pr-check/scripts/single_flight.py
  suite -- make pr_check)`; its body drops the "lock is a script in resolve-pr-concerns"
  sentence and the "without resolve-pr-concerns installed" fallback (keeps
  `SINGLE_FLIGHT=0`).
- `.claude/settings.json`: add allow-list entries for the pr-check, build-from-issue and
  upgrade-deps copies' exact command next to the existing resolve-pr-concerns one (same
  command, different path; no new capability).
- `.agents/rules/shared/pr-check-scope.md`: the command reads
  `python3 <skill dir>/scripts/single_flight.py suite -- make pr_check`, run from
  whichever installed skill ships it (pr-check, build-from-issue, resolve-pr-concerns,
  upgrade-deps), or `make pr_check` directly when none is installed.

### 3. Board rules: `references/kanban-conventions.md`

- Move `clean-up-kanban`'s §1–§7 and `## Shared config` verbatim (section numbers kept)
  into `clean-up-kanban/references/kanban-conventions.md`. `clean-up-kanban/SKILL.md`
  keeps its frontmatter, preflight, Overview, announce line and Quick reference, and
  tells the agent to read `references/kanban-conventions.md` before acting.
- Copy the file byte-identical to `build-from-issue/references/` and
  `plan-issues/references/`.
- Inside the shared file, mentions of a specific skill's steps become background
  mentions that restate the rule (e.g. §7's "the repo's branch pattern (by default a
  leading `{number}-`; a repo can set its own)", instead of "which build-from-issue
  Step 1a resolves"). The file must read correctly whichever of the three skills it
  ships in.
- `build-from-issue`: Steps 0, 1f, 11b and `references/definition-of-done.md` cite
  "`references/kanban-conventions.md` §N" instead of "`clean-up-kanban` §N" or the
  `.agents/skills/clean-up-kanban/SKILL.md` path. Its two reliances on `plan-issues`
  (the Phase 2 DoD lookup, the Phase 5 "DoD edges") are stated inline: the lookup
  command and the wiring command, as `definition-of-done.md` already half-does.
- `plan-issues`: the "read `../clean-up-kanban/SKILL.md` early" row and rule, the
  Phase 3/5 citations, become "`references/kanban-conventions.md` §N".

### 4. Orchestration fallbacks

Each skill that calls another skill or the `superpowers` plugin gets one section,
`## When a called skill isn't installed`, with a table: called skill → what to do
without it. "Not installed" means the harness doesn't list the skill (or, in a skills
folder, its folder is absent). Each row is a concrete action, e.g.:

| Called skill | Without it |
|---|---|
| `superpowers:brainstorming` / `writing-plans` | Write the spec and the plan yourself at the same paths, with the same approvals (approaches picked, spec approved, plan approved) |
| `superpowers:test-driven-development` | Write the failing test first, watch it fail, then the code, then watch it pass, per task |
| `superpowers:subagent-driven-development` | Execute the plan inline (5b) |
| `superpowers:using-git-worktrees` | `git worktree add` (or the harness's native worktree tool) |
| `superpowers:finishing-a-development-branch` | Verify the suite, push, `gh pr create` |
| `superpowers:verification-before-completion` / `systematic-debugging` / `receiving-code-review` / `requesting-code-review` | the one-line discipline each names (fresh evidence; root cause before fix; verify before implementing; a review subagent or self-review of the diff) |
| `resolve-pr-concerns` | `gh pr checks --watch` to a terminal state, read every review thread and reply/fix, `gh pr view --json mergeStateStatus` not `CONFLICTING`/`DIRTY` (nor `BEHIND` under strict up-to-date rules). Then read `.github/pr-reviewer.json` (repo-owned): with `"active": null`, report merge-ready; with an active reviewer, **stop short** and report "CI green, threads handled, the reviewer's final review not run", naming that adapter's `final_review_comment` for the user to post, and recommend installing `resolve-pr-concerns` (install line below). Never claim merge-ready on a PR whose final review hasn't run (user's call, 2026-12-01) |
| `update-project-memory` | Edit `AGENTS.md` directly, keeping it lean (prefer a rule) |
| `explain-diff-merge-review` | Skip the quiz and say so |
| `write-teaching-notebook` | Skip the notebook and say so (the kit stands without it) |
| `/plan-issues` | Create the cards with `gh issue create`, nest and wire per `references/kanban-conventions.md` §1–§3 |

Skills that get the section: `build-from-issue`, `resolve-pr-concerns`, `upgrade-deps`,
`plan-issues`. The table names every skill that skill calls. `build-from-issue` Steps 11
and 12 stop naming `resolve-pr-concerns`' scripts (`merge_gate.py`,
`wait_for_pr_checks.py`, `reviewer_state.py`) as the source of truth: they describe the
merge-ready conditions themselves (already mostly inline) and say `resolve-pr-concerns`
checks them when installed. The rule-reads of `resolve-pr-concerns` Steps 2f/5a become
inline statements of the condition.

**Recommend the missing skill.** Every fallback that replaces a sibling from this
template also tells the user how to get the real step, so installing it is one command
(the user runs it; skills never install tools themselves): "install it from the source
and ref `skills-lock.json` records for this skill: `npx skills add <source>#<ref>
--skill <name>`". Each section states this once above its table, and each row naming a
sibling skill ends with "(recommend installing it)". For the `superpowers` plugin the
recommendation is to install that plugin in the harness; no command is given, since
plugin installs are harness-specific.

**Which mentions are calls** (so they need a row): an instruction to invoke, run, hand
off to, or do the work "inside" another skill. The fallback test declares the call map
explicitly (rows below) and also picks up every `superpowers:<name>` mention
automatically:

- `build-from-issue` → the `superpowers` skills above, `resolve-pr-concerns`,
  `update-project-memory`, `explain-diff-merge-review`, `write-teaching-notebook`,
  `plan-issues`.
- `resolve-pr-concerns` → its `superpowers` skills (including
  `dispatching-parallel-agents` from `references/parallel-fixes.md`) and `upgrade-deps`
  (sweep mode; without it: list the foldable dependency PRs for the user and leave
  them).
- `upgrade-deps` → `resolve-pr-concerns`, `build-from-issue` (without it: run the
  card's fix on a branch named for the card and open the PR with `Closes #N`), and its
  `superpowers` skills.
- `plan-issues` → `superpowers:using-git-worktrees`, `superpowers:finishing-a-development-branch`.

Other rule-reads found by the review, rewritten inline: `clean-up-kanban`'s Overview
"same approval discipline as plan-issues Phase 4" (state the discipline: per-item user
approval before any write); `build-from-issue/references/stacked-prs.md`'s read of
`resolve-pr-concerns`' `references/reviewers/<active>.md` for the reviewer's file limit
(becomes: the adapter's repo-owned `notes` file names the limit when it has one;
CodeRabbit, for example, reviews at most 300 files). The closing "`resolve-pr-concerns`'
own `references/stacked-prs.md` has the details" stays as a see-also.

`write-teaching-notebook`'s "Read [explain-diff-merge-review] for the 'calls made'
mindset" becomes a one-sentence inline statement of that mindset.
`explain-diff-merge-review`'s `[explain-diff](../explain-diff/SKILL.md)` link becomes a
plain mention of `explain-diff`, and its `render.py` docstring drops the other skill's
path.

### 5. Tests and the validator

- **`validate.py`** — extend the "External references" category with a check, "No
  pointers into another skill's folder", over the `SKILL.md` body, the `allowed-tools`
  frontmatter value and every `references/**/*.md`. It fails on: a `../<name>/` path
  where `<name>` isn't this skill; a `skills/<name>/` path segment (covers
  `.agents/skills/` and `.claude/skills/`) naming another skill; a `<<name> skill dir>`
  placeholder naming another skill. The existing script-invocation check stays; its
  `../sibling/SKILL.md` allowance and the docstring line saying so go. Template tests
  cover each failing form and the passing forms (own folder, plain skill-name mention,
  generic `<skill-dir>`). `../` only counts at a path start (not inside `.../`, so the
  `gh api …/issues/{old}/sub_issue` paths in the kanban file pass), and an example skill
  folder in `review-skill`'s own text is rewritten to a placeholder. A reference file
  citing a sibling reference (`definition-of-done.md` → `kanban-conventions.md`) only
  draws the validator's existing WARN; acceptable.
- **Copy-sync test** (`tests/template/test_skill_copies.py`): a table of groups, each a
  list of paths that must be byte-identical: the four `single_flight.py` copies; the
  three `kanban-conventions.md` copies. The failure message names the differing file and
  says to copy the fix to every path in the group.
- **Fallback test**: for each skill, every `superpowers:<name>` it mentions and every
  sibling skill in a declared call map appears in its `## When a called skill isn't
  installed` section.
- **Pinned-text updates**: `test_pr_reviewer_seam.py`, `test_pr_check_scope.py`,
  `test_clean_up_kanban_rules.py`, `test_plan_issues_drainable_epics.py`,
  `test_build_from_issue_dod_cards.py` and any other test that pins the old text are
  updated to the new locations (e.g. clean-up-kanban rule assertions read
  `references/kanban-conventions.md`).
- `tests/template/test_validate_skill.py::test_every_shipped_skill_passes` is the
  end-to-end proof: every shipped skill passes the stricter check.

## Release

Minor bump: the stricter validator can start failing a consuming repo's own skills.

## Left to the builder

- Exact wording of each fallback row and of the rule.
- Whether a shared file keeps the "§N" headings verbatim (it should, so existing
  in-skill citations stay meaningful).
- Test file names and helper structure.
