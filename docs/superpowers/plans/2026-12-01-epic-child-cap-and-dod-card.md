# Epic child cap and definition-of-done card Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `clean-up-kanban` defines a configurable epic child cap (default 20), the
definition-of-done (DoD) card, the §7 own-children exclusion and the §2 checks; every
label a skill applies is in `.github/repo-settings/labels.json`.

**Architecture:** Skill-text changes to `.agents/skills/clean-up-kanban/SKILL.md`,
pinned by skill-text tests under `tests/template/`; one settings-data change
(`labels.json`) guarded by a test that scans the skills for labels they apply.

**Tech Stack:** Markdown skills, pytest (`uv run pytest`), `make pr_check`.

**Spec:** `docs/superpowers/specs/2026-12-01-epic-child-cap-and-dod-card-design.md`

Stack: none - skill-text and settings-data change with tests, two reviewable concerns, well under the stack signals.

## Global Constraints

- Config key `max-epic-children` (kebab-case), in `.agents/skill-config/clean-up-kanban.md`, one `key: value` per line; default **20**.
- The cap counts every sub-issue, open or closed, the DoD card included (`sub_issues_summary.total`); a value above the tracker's limit (GitHub: 100) does not lift it.
- Override line: `Child cap override — YYYY-MM-DD: <N> (<reason>)`; newest wins.
- DoD card title: `[Epic DoD] <epic title without the [EPIC] prefix>`; label `definition-of-done`.
- "~60" disappears from `clean-up-kanban` (plan-issues' own "~60" stays for #115).
- Skill examples stay generic (no downstream repo names); the preflight paragraph is untouched.

## Review Focus

1. A downstream repo set up before this change has no `definition-of-done` label: §1b must say how to create it (`gh label create` with the `labels.json` values) — pinned in Task 2.
2. An epic blocked by another epic AND by its own DoD card: only the DoD edge is ignored; the epic-to-epic edge still gates readiness — pinned in Task 2 (the text names both).
3. A config value above 100: the text says it does not lift the tracker's limit — pinned in Task 2.
4. Two override lines in one epic: the newest wins — pinned in Task 2.
5. Label color collision: `definition-of-done`'s live color equals `minor`'s (`0e8a16`); the shipped labels keep distinct colors, so `definition-of-done` gets `5319e7` and the live label is updated to match (builder's call, recorded in the PR) — pinned in Task 1.

---

### Task 1: Every label a skill applies is a set-up label

**Files:**
- Modify: `.github/repo-settings/labels.json` (append after `major`)
- Modify: `tests/template/test_apply_repo_settings.py` (label-set pins: `test_load_desired_reads_all_files`, `test_shipped_labels_are_the_three_bump_labels`, `test_apply_renames_a_case_variant_via_the_live_name`, `test_bootstrap_phase_includes_labels`, `test_final_phase_includes_labels`, `test_apply_updates_a_changed_label_via_gh`)
- Create: `tests/template/test_skill_labels.py`
- Modify: `scripts/apply_repo_settings.py:4-5` (docstring), `README.md:580` ("creates the three labels")

**Interfaces:**
- Produces: `labels.json` order `patch, minor, major, EPIC, definition-of-done`.
  `EPIC`: color `3e4b9e`, description `Drainable parent issue that maps its children`.
  `definition-of-done`: color `5319e7`, description `The card that verifies an epic's end-state and closes it; every sibling blocks it`.

- [ ] **Step 1: Write the failing guard test** `tests/template/test_skill_labels.py`:
  `test_every_label_a_skill_applies_is_a_setup_label` — regex
  `--(?:add-)?label[ =]+["']?([A-Za-z][\w-]*)` over every `.agents/skills/**/*.md`;
  the set found must be non-empty, contain `EPIC`, and be a subset of the `labels.json`
  names (message names the skill file). `test_skill_label_scan_sees_placeholders_as_non_labels`:
  `--label <name>` yields nothing.
- [ ] **Step 2: Update the pinned tests** to the five-label list/set; rename
  `test_shipped_labels_are_the_three_bump_labels` → `test_shipped_labels_have_distinct_colors_and_descriptions`
  (keeps the distinct-colors, bare-hex and description assertions over all five, plus
  `{"patch","minor","major"} <= names`).
- [ ] **Step 3: Run** `uv run pytest tests/template/test_skill_labels.py tests/template/test_apply_repo_settings.py -q` — expect FAIL (EPIC missing; five-label pins).
- [ ] **Step 4: Append the two labels** to `labels.json`; docstring line becomes "the labels the skills apply (the semver bump labels, `EPIC`, `definition-of-done`; labels are only ever created or updated, never deleted)"; README line 580 becomes "`make apply_repo_settings_bootstrap` creates these labels, along with the other labels the skills apply (listed in `.github/repo-settings/labels.json`)."
- [ ] **Step 5: Run** the same command — expect PASS.
- [ ] **Step 6: Commit + push.**

### Task 2: clean-up-kanban rules (cap, override, DoD card, §7 exclusion, §2 checks)

**Files:**
- Modify: `.agents/skills/clean-up-kanban/SKILL.md` (Overview table row, §1 story line for the DoD card, new §1b, §1a, §2, §7 rule (c) and ordering (4), new `## Config file` section before `## Quick reference`, Quick reference rows)
- Modify: `README.md:197` (`clean-up-kanban` row: config column names `max-epic-children` in `.agents/skill-config/clean-up-kanban.md`)
- Modify: `tests/template/test_skill_extension_points.py` (`CONFIG_KEYS` gains `"clean-up-kanban": ("max-epic-children",)`; `test_readme_skill_entry_names_its_config` gains `("clean-up-kanban", (".agents/skill-config/clean-up-kanban.md", "max-epic-children"))`)
- Create: `tests/template/test_clean_up_kanban_rules.py`

**Interfaces:**
- Consumes: Task 1's `definition-of-done` label values (§1b's `gh label create` line names them via `labels.json`).

- [ ] **Step 1: Write the failing tests** in `test_clean_up_kanban_rules.py` (text flattened with `" ".join(text.split())`; a `_section(heading)` helper returns text up to the next `## `):
  - `test_cap_is_configurable_with_default_20`: `max-epic-children`, `.agents/skill-config/clean-up-kanban.md`, `default 20` / `Default: 20`, `sub_issues_summary.total`, `open or closed`, `DoD card included` in the skill; `~60` absent.
  - `test_cap_does_not_lift_the_tracker_limit`: `100` and `does not lift` in §1a.
  - `test_override_is_a_dated_line_in_the_epic_body`: `Child cap override — YYYY-MM-DD: <N> (<reason>)` and `newest` in §1a.
  - `test_dod_card_is_defined`: §1b contains `definition-of-done`, `[Epic DoD]`, `## End-state`, `every sibling blocks`, `blocks the epic`, `GitHub doesn't enforce`, `gh label create`, `labels.json`.
  - `test_ready_set_ignores_an_epics_own_children_as_blockers`: §7 contains `own sub-issues` and `epic-to-epic` edges `still count`.
  - `test_board_review_flags_cap_and_dod_wiring`: §2 contains `over the cap`, `no recorded override`, `no DoD card`, `doesn't block the epic`, `don't block its DoD card` / `doesn't block`.
  - `test_config_file_section_shows_the_key`: `## Config file` section has a fenced `max-epic-children: 20`.
- [ ] **Step 2: Run** `uv run pytest tests/template/test_clean_up_kanban_rules.py tests/template/test_skill_extension_points.py -q` — expect FAIL.
- [ ] **Step 3: Edit the skill and README** per the spec's Goals 1-5 so each test's phrases appear in the right section; keep the epic template's story section noting the DoD card is the story's last line.
- [ ] **Step 4: Run** the same command plus `uv run pytest tests/template/test_skill_frontmatter.py tests/template/test_validate_skill.py tests/template/test_no_org_names.py -q` — expect PASS.
- [ ] **Step 5: Commit + push.**

### Task 3: Gate

- [ ] **Step 1:** `make lint` and the full `make pr_check` (through `single_flight.py`) — exit 0.
- [ ] **Step 2:** Update the live `definition-of-done` label color to `5319e7` (`gh label edit definition-of-done --color 5319e7`) so settings and repo agree.
