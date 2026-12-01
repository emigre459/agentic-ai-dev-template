# build-from-issue DoD cards Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `build-from-issue` proposes a definition-of-done (DoD) card once its siblings close, verifies the epic's End-state on a DoD card instead of building a PR, and wires every card it files under an epic to that epic's DoD card.

**Architecture:** Skill text only. A new `references/definition-of-done.md` holds the DoD path and the filing rule; `SKILL.md` gets short pointers (Step 0, Step 1, the workflow diagram, Step 11b, a red flag). `clean-up-kanban` and the README add `build-from-issue` to the `kanban.md` reader lists. Pytest skill-text tests pin each path.

**Tech Stack:** Markdown skills; pytest (`uv run pytest`).

**Spec:** `docs/superpowers/specs/2026-12-01-build-from-issue-dod-cards-design.md`

Stack: none - skill text and tests only (docs/config-only work, on the don't-stack list).

## Global Constraints

- Label: `definition-of-done`. DoD lookup: the epic's open sub-issue with that label (`plan-issues` Phase 2).
- Cap: newest `Child cap override — …` line in the epic body, else `max-epic-children` in `.agents/skill-config/kanban.md`, else 20 (`clean-up-kanban` §1a). Count: `sub_issues_summary.total` plus the cards being nested.
- Wiring mechanics are referenced, not restated: `plan-issues` Phase 5 "DoD edges", `clean-up-kanban` §1a/§1b/§3/§7.
- The DoD path never commits, never opens a PR, and closes nothing without the user's OK this session.
- Successor epic: created through `/plan-issues`; wired **blocked by** the predecessor epic; one gap card at the cap → recommend a +1 override (a one-card successor epic is refused by the would-be-epic rule); two or more → recommend a successor epic.
- Keep `SKILL.md` growth to pointers (it is already over the validator's 500-line warning).

## Review Focus

1. A DoD card invoked while siblings are still open → stop and offer the open siblings, no verification run. Pinned in Task 1 (`test_not_ready_dod_card_stops`).
2. A DoD card re-run after gap cards close → re-check the whole End-state, not just the gaps. Task 1 (`test_rerun_checks_whole_end_state`).
3. An epic with no open DoD card when a card is filed under it → offer to create one; DoD → epic edge only if missing. Task 1 (`test_filing_rule_creates_missing_dod_card`).
4. A DoD card target on a launcher-named branch → no rename, no branch (branch gates skipped). Task 2 (`test_step1_routes_dod_cards`).
5. Step 11b after a DoD run with no PR → next-card proposal still runs. Task 1 (`test_after_dod_run_proposes_next`).

---

### Task 1: The DoD reference file

**Files:**
- Create: `.agents/skills/build-from-issue/references/definition-of-done.md`
- Test: `tests/template/test_build_from_issue_dod_cards.py` (create)

**Interfaces:**
- Produces: the reference file with `## ` sections titled exactly `When it applies`, `Verify the End-state`, `Everything shown`, `A gap`, `At the cap`, `Successor epic`, `After`, `Filing cards under an epic`. Task 2 links to the file and names `Filing cards under an epic`.
- Test helpers: `_flat(path) -> str` and `_section(path, heading) -> str` as in `tests/template/test_build_from_issue_stack_up_front.py`.

- [ ] **Step 1: Write the failing tests** (all against `_REF = .../build-from-issue/references/definition-of-done.md`, flattened text):
  - `test_reference_exists_with_sections`: every heading above is present.
  - `test_dod_path_skips_build_steps`: `When it applies` contains `` `definition-of-done` ``, `1a–1e`, `no PR`, `1f`, `1g`.
  - `test_not_ready_dod_card_stops`: `When it applies` contains `still open` and `offer`.
  - `test_verify_uses_end_state_on_main`: `Verify the End-state` contains `` `## End-state` ``, `origin/main`, `Step 7b`.
  - `test_closing_needs_user_ok`: `Everything shown` contains `user's OK`, `merged PRs`, and closes the DoD card before the epic (index of `DoD card` < index of `epic` in the close sentence; assert `then close the epic` is present).
  - `test_gap_files_card_keeps_dod_open`: `A gap` contains `blocks the DoD card`, `stays open`, `no PR`.
  - `test_rerun_checks_whole_end_state`: `A gap` contains `whole End-state`.
  - `test_at_cap_one_vs_many`: `At the cap` contains `+1`, `would-be-epic`, `two or more`, `successor epic`.
  - `test_successor_epic_wiring`: `Successor epic` contains `/plan-issues`, `` `## Foundation` ``, `blocked by this epic`, `amendment`.
  - `test_after_dod_run_proposes_next`: `After` contains `Step 11b` and `item 1`.
  - `test_filing_rule`: `Filing cards under an epic` contains `` `max-epic-children` ``, `` `.agents/skill-config/kanban.md` ``, `default 20`, `sub_issues_summary.total`, `Phase 5`, `` `definition-of-done` ``.
  - `test_filing_rule_creates_missing_dod_card`: same section contains `every open sibling`, `only if that edge is missing`.

- [ ] **Step 2: Run** `uv run pytest tests/template/test_build_from_issue_dod_cards.py -q` → FAIL (file missing).
- [ ] **Step 3: Write the reference file** per the spec's "The DoD path" and "Filing rule" sections, using the needles above verbatim. Open with a one-paragraph purpose and a pointer to `clean-up-kanban` §1b.
- [ ] **Step 4: Run** the same command → PASS.
- [ ] **Step 5: Commit and push.**

### Task 2: SKILL.md pointers

**Files:**
- Modify: `.agents/skills/build-from-issue/SKILL.md` (Step 0 item 2/3, Step 1 item 4, the `digraph`, Step 11b items 1 and 3, Red Flags)
- Test: `tests/template/test_build_from_issue_dod_cards.py`

**Interfaces:**
- Consumes: `references/definition-of-done.md` and its `Filing cards under an epic` section (Task 1).

- [ ] **Step 1: Write the failing tests** (`_SKILL` sections by `## Step …` heading):
  - `test_step0_states_own_children_exclusion`: `## Step 0` contains `own sub-issues` and `DoD card`.
  - `test_step11b_states_exclusion_and_as_if_merged_dod`: `## Step 11b` contains `own sub-issues` and `last open sibling`.
  - `test_step1_routes_dod_cards`: `## Step 1: Fetch the Issue` contains `` `definition-of-done` `` and `references/definition-of-done.md`.
  - `test_workflow_diagram_has_dod_branch`: the `digraph` block contains `DoD card?`.
  - `test_step11b_filing_rule_points_to_reference`: `## Step 11b` contains `Filing cards under an epic` and `references/definition-of-done.md`.
  - `test_red_flag_dod_pr`: `## Red Flags` contains `DoD card` and `PR`.
- [ ] **Step 2: Run** → FAIL on the new tests.
- [ ] **Step 3: Edit SKILL.md** — one sentence each in Step 0 and Step 11b item 1 (exclusion; in 11b, the DoD card is the current track's pick when this PR closes the last open sibling); Step 1 item 4 routes a `definition-of-done` target to the reference file; diagram: `"1. Fetch issue" -> "DoD card?"` diamond, yes → `"DoD path\n(references/definition-of-done.md)"` → `Done`, no → `1a`; Step 11b item 3 points follow-on cards and re-homes at the filing rule; one Red Flags line ("Opening a PR or brainstorming a spec for a DoD card…").
- [ ] **Step 4: Run** the file's tests plus `tests/template/test_build_from_issue_branch_gate.py tests/template/test_build_from_issue_stack_up_front.py` → PASS.
- [ ] **Step 5: Commit and push.**

### Task 3: Reader lists

**Files:**
- Modify: `.agents/skills/clean-up-kanban/SKILL.md:163` ("today this one and `plan-issues`" → add `build-from-issue`)
- Modify: `README.md` (`build-from-issue` skills row config column; "Shared topic files" note)
- Modify: `tests/template/test_skill_extension_points.py` (README row needles for `build-from-issue`)
- Test: `tests/template/test_build_from_issue_dod_cards.py`

- [ ] **Step 1: Write the failing tests:**
  - `test_shared_config_lists_build_from_issue`: `clean-up-kanban` `## Shared config` contains `` `build-from-issue` ``.
  - `test_readme_shared_topic_note_lists_build_from_issue`: README text between `**Shared topic files.**` and the next `## ` contains `` `build-from-issue` ``.
  - In `test_skill_extension_points.py`'s `test_readme_skill_entry_names_its_config` parameters, add `("build-from-issue", (".agents/skill-config/kanban.md", "max-epic-children"))`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Edit** the three files (README row keeps "Branch pattern in its skill-config" and adds the cap).
- [ ] **Step 4: Run** `uv run pytest tests/template -q` → PASS; `uv run python .agents/skills/review-skill/scripts/validate.py .agents/skills/build-from-issue` → 0 failed.
- [ ] **Step 5: Commit and push.**
