# Skills Stand Alone Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every shipped dev-workflow skill works when installed alone: no skill runs another skill's script or needs another skill's text, every call to another skill (or the `superpowers` plugin) has a fallback, and `review-skill`'s validator plus an agent rule keep it that way.

**Architecture:** Shared code and text are copied into each skill that needs them and pinned byte-identical by one copy-sync test. Each orchestrating skill gets a `## When a called skill isn't installed` section. `validate.py` gains a "No pointers into another skill's folder" check.

**Tech Stack:** Markdown skills, stdlib Python 3 (`validate.py`, `single_flight.py`), pytest (`tests/template/`), `gh stack`.

**Spec:** `docs/superpowers/specs/2026-12-01-skills-stand-alone-design.md`

## Global Constraints

- The line: a skill never reads another skill's rules or runs its scripts; an orchestrator may call another skill if the step says what to do when it isn't installed; background mentions and see-also handoffs are fine, by skill name, never as a path into another skill's folder.
- Behaviour with every skill installed does not change.
- Repo-owned files (`.agents/rules/`, `.agents/skill-config/*.md`, `AGENTS.md`, `.github/pr-reviewer.json`, `skills-lock.json`) may be read by any skill.
- Every duplicated file is byte-identical to its group's source, pinned by `tests/template/test_skill_copies.py`.
- Install recommendation wording: install from the source and ref `skills-lock.json` records for this skill: `npx skills add <source>#<ref> --skill <name>`; the user runs it, skills never install tools.
- Without `resolve-pr-concerns` and with an active reviewer (`.github/pr-reviewer.json` `"active"` not null), never report merge-ready: report "CI green, threads handled, the reviewer's final review not run", name the adapter's `final_review_comment`, recommend installing `resolve-pr-concerns`.
- Skill text style: plain, short sentences (this repo's skill-writing norm); no new always-on `AGENTS.md` bulk (one table row only, via `update-project-memory`).
- Run tests with `uv run pytest -n0 <files>`; the full gate is `make pr_check`.

## Review Focus

1. A `references/` file linking `../SKILL.md` or `../scripts/x.py` (its own skill root) must still pass the new pointer check — Task 5 test `test_a_reference_file_may_point_at_its_own_skill_root`.
2. `gh api …/issues/{old}/sub_issue` style paths (`.../`), URLs, and `<owner>/<repo>` placeholders must not trip `../` or `skills/<name>/` detection — Task 5 test `test_api_paths_and_placeholders_are_not_pointers`.
3. A placeholder skill segment (`.agents/skills/<name>/`, `.agents/skills/my-skill/` inside the skill named `my-skill`) passes — Task 5 tests.
4. Copies of `single_flight.py` must share one lock: the lock directory never derives from the script's own location — Task 1 test `test_single_flight_lock_does_not_depend_on_script_location`.
5. A fallback section that exists but omits a called skill must fail — Task 4 test `test_every_called_skill_has_a_fallback_row` parametrized per (skill, callee).

## Stack

| Layer | Branch | Tasks | Refs |
|---|---|---|---|
| L1 single-flight copies | `124-skills-work-when-installed-alone` | 1 | Refs #124 |
| L2 kanban conventions | `124-l2-kanban-conventions` | 2 | Refs #124 |
| L3 fallbacks, check and rule | `124-l3-fallbacks-check-rule` | 3-6 | Closes #124 |

Why a stack: five separately reviewable concerns (script copies + config, a ~180-line rule move into three skills, fallback sections across four skills, a validator change, a new agent rule), and the kanban move is large verbatim text that would bury the other changes in one diff. Each layer is green alone: L1 and L2 change only text, copies and the tests pinning them; the stricter validator lands in L3 with the last fixes it needs. Estimated files: ~35 (< 300).

---

### Task 1 (L1): `single_flight.py` copies

**Files:**
- Create: `.agents/skills/{build-from-issue,pr-check,upgrade-deps}/scripts/single_flight.py` (byte copies of `resolve-pr-concerns/scripts/single_flight.py`, mode 755 like the source)
- Create: `tests/template/test_skill_copies.py`
- Modify: `.agents/skills/build-from-issue/SKILL.md` (Step 11 command and Common Mistakes row), `.agents/skills/build-from-issue/references/stacked-prs.md:172`, `.agents/skills/pr-check/SKILL.md` (frontmatter + body), `.agents/skills/upgrade-deps/SKILL.md` (3 call sites), `.claude/settings.json`, `.agents/rules/shared/pr-check-scope.md:29`
- Modify tests: `tests/template/test_pr_reviewer_seam.py` (`test_single_flight_full_check_is_allow_listed`, `_ANCHORED_LOCK`, `test_pr_check_allow_lists_only_the_anchored_lock_command`)

**Interfaces:**
- Produces: `tests/template/test_skill_copies.py` with module constant `COPY_GROUPS: dict[str, tuple[str, ...]]` (group name → repo-relative paths, first is the source). Task 2 adds a `"kanban-conventions"` group.

- [ ] **Step 1: Write failing tests** in `test_skill_copies.py`:
  - `test_copies_match_their_source[<group>]`: for each group, every path exists and `read_bytes()` equals the first path's; failure message names the differing file and "copy the fix to every path in the group".
  - `test_single_flight_lock_does_not_depend_on_script_location`: `"__file__" not in` the source text.
  - Group `"single-flight"`: `resolve-pr-concerns/scripts/single_flight.py` then the three new copies.
  - In `test_pr_reviewer_seam.py`: allow-list test expects all four commands `Bash(python3 .agents/skills/<s>/scripts/single_flight.py suite -- make pr_check)` for `s` in resolve-pr-concerns, pr-check, build-from-issue, upgrade-deps; pr-check anchored-lock test expects `Bash(python3 .agents/skills/pr-check/scripts/single_flight.py suite -- make pr_check)` in `allowed-tools`, `<skill-dir>/scripts/single_flight.py` in the body, and `"resolve-pr-concerns" not in body`.
- [ ] **Step 2:** `uv run pytest -n0 tests/template/test_skill_copies.py tests/template/test_pr_reviewer_seam.py` → FAIL (missing copies, old pins).
- [ ] **Step 3: Implement.** `cp -p` the script three times. Each skill's command becomes `python3 <skill-dir>/scripts/single_flight.py suite -- make pr_check` (this skill's own copy). pr-check body: drop the "lock is a script in the `resolve-pr-concerns` skill" clause and the "Without the `resolve-pr-concerns` skill installed" fallback (keep `SINGLE_FLIGHT=0`); the canonical-dir sentence names `.agents/skills/pr-check`. `settings.json`: add the three new exact commands next to the existing one. `pr-check-scope.md`: `python3 <skill dir>/scripts/single_flight.py suite -- make pr_check` from any installed skill that ships it (pr-check, build-from-issue, resolve-pr-concerns, upgrade-deps), else `make pr_check` directly.
- [ ] **Step 4:** same pytest command → PASS; `uv run pytest -n0 tests/template/test_validate_skill.py tests/template/test_pr_check_scope.py tests/template/test_single_flight.py` → PASS.
- [ ] **Step 5: Commit + push** (`gh stack push`): `skills: ship single_flight.py in each skill that runs it (#124)`.

### Task 2 (L2): `references/kanban-conventions.md`

**Files:**
- Create: `.agents/skills/clean-up-kanban/references/kanban-conventions.md` (CUK §1–§7 + `## Shared config`, moved verbatim, headings kept), and byte copies in `build-from-issue/references/` and `plan-issues/references/`
- Modify: `.agents/skills/clean-up-kanban/SKILL.md` (keep frontmatter, preflight, Overview, announce line, Quick reference; add "Read `references/kanban-conventions.md` before acting: it holds §1–§7"; the Overview table's "(§N)" cells stay; Overview's "same approval discipline as plan-issues Phase 4" → "the user approves each change before it is written")
- Modify: `.agents/skills/build-from-issue/SKILL.md` (Steps 0, 1f, 11b; workflow-diagram labels if they name `clean-up-kanban`), `.agents/skills/build-from-issue/references/definition-of-done.md`, `.agents/skills/plan-issues/SKILL.md` (lines ~56, 72, 74, 209, 251, 278, 308, 417)
- Modify tests: `test_clean_up_kanban_rules.py`, `test_build_from_issue_dod_cards.py`, `test_plan_issues_drainable_epics.py`, `test_skill_extension_points.py`, `test_pr_reviewer_seam.py:553`, `test_build_from_issue_branch_gate.py` — point section reads at the conventions file; `test_skill_copies.py` adds the group.

**Interfaces:**
- Consumes: `COPY_GROUPS` (Task 1).
- Produces: citation form "`references/kanban-conventions.md` §N" used by Tasks 3–4.

- [ ] **Step 1: Failing tests.** `COPY_GROUPS["kanban-conventions"]` = CUK copy then BFI, PI copies. New test `test_board_skills_cite_their_own_conventions` (in `test_skill_copies.py`): for BFI `SKILL.md` + `references/definition-of-done.md` and PI `SKILL.md`, the text contains `references/kanban-conventions.md` and does not contain `clean-up-kanban` §-citations (regex ``clean-up-kanban`?\s*§``) nor `clean-up-kanban/SKILL.md`. Existing rule tests switch their file constant to `clean-up-kanban/references/kanban-conventions.md` (section helpers unchanged); `test_pr_reviewer_seam.py` replaces the `.agents/skills/clean-up-kanban/SKILL.md` pin with `references/kanban-conventions.md`.
- [ ] **Step 2:** run the six test files → FAIL.
- [ ] **Step 3: Implement.** Move the sections; in the moved text, rewrite skill-step mentions to read correctly from any of the three skills: §7 "(matching the repo's branch pattern, which `build-from-issue` Step 1a resolves (by default a leading `{number}-`)" → "(matching the repo's branch pattern: by default a leading `{number}-`; a repo can set its own in `.agents/skill-config/build-from-issue.md`)"; §7 "(two tiers, matching build-from-issue Step 1g)" stays as a background mention; §1b's "`plan-issues` creates and wires it, `build-from-issue` proposes…" stays (background). Copy the file twice. In BFI and PI, every "`clean-up-kanban` §N" / "clean-up-kanban §N" → "`references/kanban-conventions.md` §N"; BFI Step 1f "Read `.agents/skills/clean-up-kanban/SKILL.md` first…" → "Read `references/kanban-conventions.md` first…"; PI's table row and rule "Read `../clean-up-kanban/SKILL.md` early" → this skill's `references/kanban-conventions.md`. In `definition-of-done.md`, "the `plan-issues` Phase 2 DoD lookup prints its number" → state the lookup (the epic's open sub-issue labeled `definition-of-done`: `gh api repos/<o>/<r>/issues/<epic>/sub_issues --paginate --jq '.[] | select(.state=="open") | select(any(.labels[]; .name=="definition-of-done")) | "\(.number) \(.id)"'`); "as `plan-issues` Phase 5 'DoD edges' does" → the wiring command (`gh api -X POST repos/<o>/<r>/issues/<dod>/dependencies/blocked_by -F issue_id=<card-db-id>`, read back) per §3; "`clean-up-kanban` §4 sweep" → "the §4 orphan sweep (`references/kanban-conventions.md`)".
- [ ] **Step 4:** six files + `test_skill_copies.py` → PASS; `uv run pytest -n0 tests/template/test_validate_skill.py` → PASS.
- [ ] **Step 5: Commit + push:** `skills: ship the board conventions in each skill that uses them (#124)`.

### Task 3 (L3): inline the remaining rule-reads

**Files:** `build-from-issue/SKILL.md` (Steps 11, 12; Red Flags/Common Mistakes rows naming `merge_gate.py`/`wait_for_pr_checks.py`/`reviewer_state.py`), `build-from-issue/references/stacked-prs.md:97-100` and `:172` area, `write-teaching-notebook/SKILL.md:54-56`, `explain-diff-merge-review/SKILL.md:20`, `explain-diff-merge-review/scripts/render.py` docstring, `review-skill/SKILL.md:29-30`; tests `test_pr_reviewer_seam.py:536,561` pins.

- [ ] **Step 1: Failing test** `tests/template/test_skill_fallbacks.py::test_no_rule_reads_of_other_skills`: for each (file, forbidden) pair assert absence — BFI SKILL.md: `` `resolve-pr-concerns` Step 5a``, `` `resolve-pr-concerns` Step 2f``, `merge_gate.py`, `reviewer_state.py`, `wait_for_pr_checks.py`; BFI stacked-prs.md: `references/reviewers/`; write-teaching-notebook: `Read that skill`; explain-diff-merge-review SKILL.md: `../explain-diff/`; render.py: `.agents/skills/explain-diff`. Update `test_pr_reviewer_seam.py` to drop the `wait_for_pr_checks.py` pin for BFI (keep `explain-diff-merge-review`, now a call with a fallback).
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3: Implement.** BFI Steps 11/12 state the merge-ready conditions themselves (pushed, PR open, CI green from `gh pr checks` at a terminal state, the configured reviewer's verdict on the head plus its final full review when `.github/pr-reviewer.json` has an active reviewer, conversations resolved, merge state not `CONFLICTING`/`DIRTY`, nor `BEHIND` when the base requires up-to-date branches), and say `resolve-pr-concerns` checks and drives them when installed. stacked-prs.md reviewer limit: "the adapter's repo-owned `notes` file names the limit when it has one (CodeRabbit, for example, reviews at most 300 files)". write-teaching-notebook: one sentence stating the mindset (name each choice the change made, the alternative it rejected, and what would show it was wrong) — keep `explain-diff-merge-review` as a plain mention. explain-diff-merge-review: plain `explain-diff` mention; render.py docstring says "a copy of the `explain-diff` skill's renderer". review-skill: examples become `.agents/skills/<name>/`.
- [ ] **Step 4:** run → PASS (plus `test_pr_reviewer_seam.py`).
- [ ] **Step 5: Commit + push:** `skills: state the rules they borrowed from sibling skills (#124)`.

### Task 4 (L3): fallback sections

**Files:** `build-from-issue/SKILL.md`, `resolve-pr-concerns/SKILL.md`, `upgrade-deps/SKILL.md`, `plan-issues/SKILL.md` (each a new `## When a called skill isn't installed` section, placed after the Delegations/Overview block); `tests/template/test_skill_fallbacks.py`.

**Interfaces:**
- Produces: `CALLS: dict[str, tuple[str, ...]]` in `test_skill_fallbacks.py`; heading text `## When a called skill isn't installed` (exact).

- [ ] **Step 1: Failing tests.**
  - `CALLS = {"build-from-issue": ("resolve-pr-concerns", "update-project-memory", "explain-diff-merge-review", "write-teaching-notebook", "plan-issues"), "resolve-pr-concerns": ("upgrade-deps",), "upgrade-deps": ("resolve-pr-concerns", "build-from-issue"), "plan-issues": ()}`.
  - `test_every_called_skill_has_a_fallback_row[skill-callee]`: the section exists and contains `` `callee` `` for every callee in `CALLS[skill]` plus every `superpowers:<name>` found anywhere in that skill's `SKILL.md` and `references/**/*.md` (regex `superpowers:([a-z-]+)`).
  - `test_fallback_sections_recommend_installing[skill]`: section contains `npx skills add <source>#<ref> --skill` and `skills-lock.json` (for skills with sibling callees) and, when the skill uses `superpowers:`, the phrase `superpowers` plugin.
  - `test_merge_ready_fallback_stops_short_with_an_active_reviewer[skill]` for build-from-issue and upgrade-deps: the `resolve-pr-concerns` row contains `"active": null`, `final_review_comment`, and `final review not run`.
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3: Implement** the four sections per spec §4 table and its "Which mentions are calls" list: one install line above each table; one row per callee; sibling rows end "(recommend installing it)". RPC's rows cover `receiving-code-review`, `test-driven-development`, `systematic-debugging`, `dispatching-parallel-agents`, `using-git-worktrees`, `requesting-code-review`, `verification-before-completion`, and `upgrade-deps` (list foldable dependency PRs for the user and leave them). upgrade-deps' `build-from-issue` row: run the card's fix on a branch named for the card, open the PR with `Closes #N`.
- [ ] **Step 4:** run → PASS.
- [ ] **Step 5: Commit + push:** `skills: say what to do when a called skill isn't installed (#124)`.

### Task 5 (L3): validator check "No pointers into another skill's folder"

**Files:** `.agents/skills/review-skill/scripts/validate.py`, `tests/template/test_validate_skill.py`.

**Interfaces:**
- Produces: `check_cross_skill_pointers(skill_dir: Path, body: str, fm: dict[str, str]) -> None` (category `"External references"`, check `"No pointers into another skill's folder"`), called from `main()` right after `check_external_script_references`. Also `_cross_skill_pointers(skill_dir: Path, source_dir: Path, text: str) -> list[str]` returning offender descriptions.

- [ ] **Step 1: Failing tests** (`POINTER_CHECK = "No pointers into another skill's folder"`):
  - `test_a_sibling_skill_md_pointer_fails` (replaces `test_a_sibling_skill_md_pointer_is_allowed`): body with `../resolve-pr-concerns/SKILL.md` → exit 1, level FAIL.
  - `test_another_skills_dir_placeholder_fails`: `python3 <resolve-pr-concerns skill dir>/scripts/x.py` → FAIL; `<my-skill skill dir>` in skill `my-skill` → PASS.
  - `test_allowed_tools_is_scanned`: frontmatter `allowed-tools: Bash(python3 .agents/skills/other/scripts/x.py)` → FAIL (extend `make_skill` with an optional `frontmatter_extra: str = ""`).
  - `test_a_skills_segment_naming_another_skill_fails` for `.agents/skills/other/SKILL.md` and `.claude/skills/other/` in a `references/` file.
  - `test_a_reference_file_may_point_at_its_own_skill_root`: `references/x.md` containing `../SKILL.md` and `../scripts/tool.py` → PASS.
  - `test_api_paths_and_placeholders_are_not_pointers`: `gh api .../issues/{old}/sub_issue`, `repos/<owner>/<repo>/issues`, `.agents/skills/<name>/`, `https://example.com/a/../b/` → PASS.
  - `test_a_plain_skill_name_mention_passes`: "see the `explain-diff` skill" → PASS.
  - `test_every_shipped_skill_passes` now also asserts `levels(results, POINTER_CHECK) == ["PASS"]`.
- [ ] **Step 2:** `uv run pytest -n0 tests/template/test_validate_skill.py` → FAIL.
- [ ] **Step 3: Implement.** Scan the body, `fm.get("allowed-tools", "")` and each `references/**/*.md` (source dir = that file's dir). Offenders: (a) `(?<![\w.:/])((?:\.\./)+)([A-Za-z0-9_][\w.-]*)/?` whose lexical resolution from `source_dir` leaves `skill_dir`; (b) `_SKILLS_SEGMENT_RE` segment not in own names and without `_PLACEHOLDER_CHARS`; (c) `<([A-Za-z0-9][\w-]*) skill dir>` with a name not in own names. Own names as in `_problem_with`. FAIL detail: "Point only inside this skill; name other skills in prose: " + offenders. Update `check_external_script_references`' docstring to drop the "`../<sibling>/SKILL.md` are allowed" sentence.
- [ ] **Step 4:** run → PASS (every shipped skill included).
- [ ] **Step 5: Commit + push:** `review-skill: fail a skill that points into another skill's folder (#124)`.

### Task 6 (L3): the agent rule and its pointer

**Files:** Create `.agents/rules/shared/skills-stand-alone.md`; modify `AGENTS.md` rules table (via `update-project-memory`); test `tests/template/test_skill_fallbacks.py::test_rule_states_the_line_and_is_routed`.

- [ ] **Step 1: Failing test:** the rule exists with frontmatter `description` and `appliesTo: ".agents/skills/**"`; body contains `npx skills add`, `skills update`, `review-skill`, `## Why`; `AGENTS.md` contains `.agents/rules/shared/skills-stand-alone.md`.
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3: Implement** per spec §1 (the line with one example per class, three reasons, how to share, enforcement). Add the `AGENTS.md` row through `update-project-memory`; `tests/template/test_agents_md_budget.py` must stay green.
- [ ] **Step 4:** run the new test + `test_agents_md_budget.py` → PASS.
- [ ] **Step 5: Commit + push:** `rules: skills stand alone (#124)`.
