# plan-issues child cap and DoD card Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `plan-issues` enforces the epic child cap and creates and wires the definition-of-done card, reading the cap from a shared `.agents/skill-config/kanban.md`.

**Architecture:** Skill-text change. `clean-up-kanban` keeps owning the rules (§1a, §1b) but points its cap at the shared kanban file; `plan-issues` Phases 2–5 apply them. Pytest skill-text tests pin the wording.

**Tech Stack:** Markdown skills, pytest (`uv run pytest`).

**Spec:** `docs/superpowers/specs/2026-12-01-plan-issues-child-cap-and-dod-card-design.md`

Stack: none - skill-text and docs-only work (on the don't-stack list), three small tasks.

## Global Constraints

- Shared file: `.agents/skill-config/kanban.md`, optional, one `key: value` per line; key `max-epic-children`, default 20.
- Cap counts `sub_issues_summary.total` (every sub-issue, open or closed, DoD card included).
- Override line: `Child cap override — YYYY-MM-DD: <N> (<reason>)`, newest date wins.
- DoD card: title `[Epic DoD] <epic title without the [EPIC] prefix>`, label `definition-of-done` (values in `.github/repo-settings/labels.json`).
- Edges: every sibling blocks the DoD card; the DoD card blocks the epic; each read back.
- The string `~60` no longer appears in `plan-issues` or `clean-up-kanban`.
- The per-skill preflight paragraph is unchanged.

## Review Focus

1. An epic under the cap that this session's nestings push over it → treated as at the cap (Task 2 test: "would go over").
2. An epic carrying an override line → the newest override, not the config value, is its cap (Task 2 test: "newest").
3. A card re-homed (not newly created) under an epic → it also blocks the DoD card (Task 3 test: "re-homed").
4. An existing epic whose only DoD card is closed → counts as having none (Task 3 test).
5. A would-be epic (one member) → no DoD card, and the DoD card never counts toward the ≥2 members (Task 3 test).

---

### Task 1: Shared kanban config

**Files:**
- Modify: `.agents/skills/clean-up-kanban/SKILL.md` (§1a cap bullet; `## Config file` section)
- Modify: `README.md` (skills table rows for `plan-issues` and `clean-up-kanban`; a "Shared topic files" paragraph + fenced example at the end of `### .agents/skill-config/<skill>.md`; precedence bullet mentions `.agents/skill-config/<topic>.md`)
- Modify: `tests/template/test_clean_up_kanban_rules.py`, `tests/template/test_skill_extension_points.py`

**Interfaces:**
- Produces: the path `.agents/skill-config/kanban.md` and key `max-epic-children`, which Task 2 names.

- [ ] **Step 1: Update tests (RED)**
  - `test_cap_is_configurable_with_default_20`: assert `` "`.agents/skill-config/kanban.md`" in cap `` and `` "`.agents/skill-config/clean-up-kanban.md`" not in text ``.
  - `test_config_file_section_shows_the_key`: section heading becomes `## Shared config`; assert it names `.agents/skill-config/kanban.md`, `max-epic-children: 20` in its fence, and the phrase `several skills`.
  - `test_skill_extension_points.py`: README row needles for `clean-up-kanban` → `(".agents/skill-config/kanban.md", "max-epic-children")`; add `("plan-issues", (".agents/skill-config/kanban.md",))`. Add `SHARED_CONFIG = {"kanban": ("max-epic-children",)}` and `test_shared_config_name_is_no_skill` asserting no `SKILLS_DIR / name` exists for each key; add `test_readme_documents_shared_topic_files` asserting `.agents/skill-config/<topic>.md` and `kanban.md` in the customizing section.
- [ ] **Step 2: Run** `uv run pytest tests/template/test_clean_up_kanban_rules.py tests/template/test_skill_extension_points.py -q` → the new/changed asserts FAIL.
- [ ] **Step 3: Implement** the skill and README edits above. The clean-up-kanban section says the file is shared by the board skills (clean-up-kanban, plan-issues, build-from-issue), holds board conventions only, and follows the same precedence and hard stops as a skill's own config.
- [ ] **Step 4: Run** the same command → PASS.
- [ ] **Step 5: Commit + push.**

### Task 2: plan-issues enforces the cap

**Files:**
- Modify: `.agents/skills/plan-issues/SKILL.md` (Phase 2 epic inventory; Phase 3 step 1; Phase 5 override recording; rule-enforcement map row; quick-reference row)
- Create: `tests/template/test_plan_issues_drainable_epics.py`

**Interfaces:**
- Consumes: `.agents/skill-config/kanban.md` / `max-epic-children` (Task 1).
- Produces: the test module's `_flat()` and `_phase(name: str) -> str` helpers (returns the flattened `### Phase <name>` section up to the next `### `/`## ` outside a fence), reused by Task 3.

- [ ] **Step 1: Write failing tests**
  - `test_cap_comes_from_shared_kanban_config`: Phase 3 contains `` `max-epic-children` ``, `` `.agents/skill-config/kanban.md` ``, `default 20`; whole skill lacks `~60`.
  - `test_cap_counts_every_sub_issue`: Phase 2 or 3 contains `sub_issues_summary.total`.
  - `test_at_cap_includes_this_sessions_nestings`: Phase 3 contains `would go over`.
  - `test_at_cap_offers_a_successor_epic`: Phase 3 contains `successor epic`.
  - `test_override_is_recorded_and_newest_wins`: Phase 3 contains `newest`; Phase 5 contains `` `Child cap override — YYYY-MM-DD: <N> (<reason>)` `` and `this session`.
- [ ] **Step 2: Run** `uv run pytest tests/template/test_plan_issues_drainable_epics.py -q` → FAIL.
- [ ] **Step 3: Implement.** Phase 2: fetch each epic's `sub_issues_summary.total` (`gh api repos/<o>/<r>/issues/<n> --jq .sub_issues_summary.total`). Phase 3 step 1: replace the ~60 sentence with the cap check (cap = newest override line in the body, else `max-epic-children`, else 20; at the cap when total + this session's nestings would go over it; offer a successor epic naming this one in `## Foundation`; a user override this session is recorded in Phase 5; point to clean-up-kanban §1a for the 51 ceiling). Phase 5 step 4: append the override line to the epic body before nesting past the cap.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit + push.**

### Task 3: plan-issues creates and wires the DoD card

**Files:**
- Modify: `.agents/skills/plan-issues/SKILL.md` (Phase 4 Loop A; Phase 5 steps 1–4; would-be-epic guard; rule-enforcement map; red flags; quick reference; partial-success counts)
- Modify: `tests/template/test_plan_issues_drainable_epics.py`

**Interfaces:**
- Consumes: `_phase()` from Task 2.

- [ ] **Step 1: Write failing tests**
  - `test_new_epic_draft_carries_its_dod_card`: Phase 4 contains `[Epic DoD]`, `definition-of-done`, `` `## End-state` ``.
  - `test_dod_card_wiring_both_ways_with_readback`: Phase 5 contains `blocks the epic`, `block the DoD card`, `readback`.
  - `test_rehomed_cards_block_the_dod_card`: Phase 5 contains `re-homed`.
  - `test_existing_epic_without_dod_card`: Phase 4 or 5 contains `has no DoD card` and `user's OK`; and `closed` near DoD (`only DoD card is closed`).
  - `test_dod_card_not_counted_for_would_be_epic`: Phase 5 contains `The DoD card doesn't count` and `would-be epic gets no DoD card`.
  - `test_missing_label_comes_from_labels_json`: Phase 5 contains `labels.json` and `gh label create definition-of-done`.
  - `test_story_ends_with_dod_card`: Phase 5 contains `last line`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** Phase 4 Loop A: a new epic's draft shows its DoD card draft; nesting under an existing epic with no open DoD card adds a DoD draft for the user's OK (an epic whose only DoD card is closed has none). Phase 5: new step after epic creation creates the DoD card (label created from labels.json if missing), nests it, wires DoD → epic; step 3 wires every child nested this session (new and re-homed) → DoD card, read back; step 4 nesting under an existing epic wires to its open DoD card; epic story's last line names the DoD card. Would-be-epic count excludes the DoD card. Add enforcement-map row, red-flag lines, quick-reference row; partial-success report counts DoD edges within "dependencies".
- [ ] **Step 4: Run** `uv run pytest tests/template -q` → PASS.
- [ ] **Step 5: Commit + push.**
