# Epic child cap and definition-of-done card (clean-up-kanban rules) — design

Issue: #114 (first child of epic #113, "Drainable epics").

## Intent

Epics should stay small enough to finish, and finishing one should be a card in
the ready set instead of a chore nobody picks up. `clean-up-kanban` owns the epic
rules that `plan-issues` (#115) and `build-from-issue` (#116) read, so this PR
defines the rules and the other two cards apply them.

The user added one requirement at read-back: every label a skill applies must be
created when a repo is set up from the template, not only `definition-of-done`.

## Goals

1. **Configurable child cap.** `max-epic-children` in
   `.agents/skill-config/clean-up-kanban.md` (optional file, one `key: value` per
   line, the daily-update format) sets the cap. Default **20**. It counts every
   sub-issue, open or closed, the DoD card included
   (`sub_issues_summary.total`). It replaces §1a's "~60" split signal. A value
   above the tracker's own limit (GitHub: 100) does not lift that limit.
2. **Recorded override.** A user's one-off override for one epic is a dated line
   in that epic's body: `Child cap override — YYYY-MM-DD: <N> (<reason>)`. The
   newest such line wins; overrides are never silent.
3. **The DoD card (new §1b).** One per epic, labeled `definition-of-done`, titled
   `[Epic DoD] <epic title without the [EPIC] prefix>` (the user's call: "Epic" keeps it
   from reading as a card's own acceptance criteria). Its acceptance is drawn from
   the epic's `## End-state`: each item shown working on `main` or a gap card
   filed under the epic, then the epic closed with a comment linking the merged
   PRs. Wiring: every sibling blocks the DoD card, and the DoD card blocks the
   epic. GitHub enforces none of this; the skills keep the convention. It is the
   last line of the epic's story and counts toward the cap.
4. **§7 own-children exclusion.** Ready-set rule (c) and the epic drain-order
   chain ignore an epic's blockers that are its own sub-issues. So the DoD → epic
   edge blocks only the epic, never its children's readiness. Epic-to-epic edges
   still count.
5. **§2 board-review checks.** Flag, each with a named resolver:
   - an epic over the cap with no recorded override (split into a successor epic,
     or record an override);
   - an epic with no DoD card, or one that doesn't block the epic (create or wire
     it);
   - an open child that doesn't block its epic's DoD card (wire it, §3).
6. **Labels skills apply are set-up labels.** Add `EPIC` and `definition-of-done`
   to `.github/repo-settings/labels.json` (colors and descriptions copied from
   this repo's live labels so nothing drifts). §1b says a repo set up before this
   change creates the label once with `gh label create`, using the values in
   `labels.json`.

## Non-goals

- `plan-issues` stopping at the cap and creating the DoD card (#115), including
  its own Phase 3 "~60" line.
- `build-from-issue` proposing and closing DoD cards (#116).
- Creating `.agents/skill-config/clean-up-kanban.md` in this repo (the default
  applies).
- Wiring #113 as blocked by #117 in this PR: it goes in the PR body as a
  post-merge step (the §7 exclusion must be on `main` first).

## Anti-goals

- A DoD → epic edge that makes the epic's children read as not-ready. The user
  kept the edge only because the §7 exclusion covers it.

## Approaches

- **Labels — chosen: set-up list plus a guard test.** `labels.json` (which
  `make apply_repo_settings_bootstrap` already applies) gains every label a skill
  applies, and a test scans the skills for `--label X` / `--add-label X` and
  fails on any label missing from `labels.json`.
- Rejected: skills creating labels at runtime (`gh label create --force` before
  each use) — scatters colors and descriptions across skill text so they drift
  from `labels.json`, and adds API calls per run. Rejected: both — new repos are
  already covered by set-up and existing repos by the README label one-liner.
- **DoD → epic edge — chosen: keep it** (visible "Blocked by" on the epic; the
  board review can check the wiring), made safe by the §7 exclusion. Rejected:
  dropping the edge and identifying the DoD card by label alone.

## Tests (skill-text and settings)

- New `tests/template/test_clean_up_kanban_rules.py`: the key and default 20 are
  named, "~60" is gone, the override line format, the DoD-card definition and its
  wiring (including "GitHub doesn't enforce"), the §7 exclusion, each §2 check.
- `test_skill_extension_points.py`: add `clean-up-kanban: ("max-epic-children",)`
  to `CONFIG_KEYS`, and the README skills row names
  `.agents/skill-config/clean-up-kanban.md`.
- Label guard test: every label a skill applies is in `labels.json`.
- Update the tests that pin the label set to patch/minor/major.

## Also touched

- README: the `clean-up-kanban` skills row names its config; "the three labels"
  wording becomes the labels in `labels.json`.
- `scripts/apply_repo_settings.py` module docstring: "the semver bump labels"
  becomes the labels the skills apply.

## Left to the builder

Exact wording and placement within the skill, the guard test's regex, and the
order of the new tests.
