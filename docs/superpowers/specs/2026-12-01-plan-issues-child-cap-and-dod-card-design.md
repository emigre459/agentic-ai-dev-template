# plan-issues: enforce the epic child cap and create the definition-of-done card — design

Issue: #115 (second child of epic #113, "Drainable epics"). Builds on #114 (PR #119),
which defined the rules in `clean-up-kanban` §1a (child cap, recorded override) and
§1b (the DoD card).

## Intent

`plan-issues` is where epics are created and cards are nested, so it is where the
cap and the DoD wiring have to be applied; otherwise #114's rules exist only on paper.

**Read-back change (the user's):** a setting several skills read must not live in
one skill's own config file. `max-epic-children` moves from
`.agents/skill-config/clean-up-kanban.md` to a shared, topic-named file,
`.agents/skill-config/kanban.md`. That location never shipped in a release (#119
merged after v0.3.1), so nothing downstream needs migrating.

## Goals

1. **Shared kanban config.** `.agents/skill-config/kanban.md` (optional, one
   `key: value` per line) holds board conventions that several skills read. Its
   first key is `max-epic-children` (default 20). `clean-up-kanban` §1a and its
   `## Config file` section point to it; `plan-issues` reads it there. Same
   precedence as a skill's own config: the user, `AGENTS.md` and `.agents/rules/`
   win over it, and it can't lift a hard stop.
2. **Phase 2/3 — the cap.** Phase 2 fetches each candidate epic's
   `sub_issues_summary.total`. Phase 3's parent-epic question checks the epic's cap
   (`max-epic-children`, or the newest `Child cap override — …` line in its body):
   an epic is at the cap when its total plus the cards this session would nest
   under it would go over the cap. At the cap, offer a successor epic (a new
   drainable epic naming this one in `## Foundation`). The user can override it
   for that epic this session; Phase 5 then appends the dated override line to the
   epic body. Replaces the "past ~60 children" line.
3. **Phase 4 — approval.** A new epic's draft is shown with its DoD card's draft
   (title `[Epic DoD] <epic title>`, label `definition-of-done`, acceptance drawn
   from the epic's `## End-state`); one approval covers both. Nesting under an
   existing epic that has no DoD card adds a draft DoD card to Loop A for the
   user's OK.
4. **Phase 5 — create and wire.** After the epic: create the DoD card, nest it,
   wire it to block the epic, and wire every child nested this session (new cards
   and re-homed existing ones) to block it, each edge read back. The epic story's
   last line names the DoD card (§1). Nesting under an existing epic wires the
   child to block that epic's open DoD card (the open sub-issue labeled
   `definition-of-done`), or to the one created with the user's OK.
5. **Would-be-epic guard.** The DoD card doesn't count toward the ≥2-member
   threshold; a would-be epic gets no DoD card.
6. **Tests.** A new skill-text test file pins the cap (shared file, default,
   `sub_issues_summary.total`, ~60 gone), the override (recorded line, newest wins)
   and the DoD wiring (both directions, readback, existing-epic case, would-be-epic
   exclusion). The clean-up-kanban and extension-point tests move to `kanban.md`.

## Non-goals

- `build-from-issue` reading the cap or wiring DoD cards (#116).
- Moving `daily-update`'s `project-owner` / `project-number` into `kanban.md`
  (follow-up card, offered at the kanban re-sync).
- Changing the per-skill preflight paragraph: each skill that reads a shared key
  names `kanban.md` where it uses it.

## Anti-goals

- A shared file that becomes a catch-all: `kanban.md` holds board conventions only;
  another topic gets its own `<topic>.md`.
- A child nested by `plan-issues` that doesn't block its epic's DoD card.

## Approaches (shared config)

- **Chosen: a topic file, `.agents/skill-config/kanban.md`.** Board conventions
  only, read by the board-touching skills; has a clear scope, so it can't grow into
  a grab-bag.
- Rejected: `.agents/skill-config/shared.md`, one catch-all for every cross-skill
  key — simplest to find, but collects unrelated keys over time.
- Rejected: keeping the key in `clean-up-kanban.md` and having other skills read it
  (the user's objection: one skill's config steering others).

## Calls made for the builder (correct any)

- `definition-of-done` label missing from the repo: created with the values in
  `.github/repo-settings/labels.json` as part of the approved epic, without a
  separate label question (its color and description are fixed, not a choice).
- An epic whose only DoD card is closed counts as having none.
- A guard test fails if a skill folder is ever named `kanban`, so the shared file
  can't be mistaken for one skill's config.
- README: a short "shared topic files" note in "Customizing the skills", and the
  `clean-up-kanban` / `plan-issues` rows name `kanban.md`.

Stack: none - skill-text and docs-only work (don't-stack list).

## Left to the builder

Exact wording and placement in each skill, test names and order.
