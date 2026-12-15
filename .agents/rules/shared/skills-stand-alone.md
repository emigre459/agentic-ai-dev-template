---
description: Each skill works when installed alone — it never reads another skill's rules or runs its scripts, names other skills only in prose, and says what to do when a skill it calls isn't installed.
appliesTo: ".agents/skills/**"
---

# Skills stand alone

**The line.** A skill never reads another skill's rules or runs its scripts. An
orchestrator may call another skill as a step, provided the step says what to do when
that skill isn't installed. Background mentions and see-also handoffs are fine, written
by skill name, never as a path into the other skill's folder.

| Kind | Example | Verdict |
|------|---------|---------|
| Rule-read | "follow `clean-up-kanban` §7 for the epic template" | No: ship the rules this skill needs in its own folder |
| Script-run | `python3 <other skill dir>/scripts/x.py` | No: ship a copy of the script (see "How to share") |
| Orchestrator call | "invoke `resolve-pr-concerns`; when it isn't installed, follow its row in `## When a called skill isn't installed`" | Yes, with a fallback row naming a concrete action |
| Background mention | "for a cold read of a diff, see the `explain-diff` skill" | Yes, by name |

A skill that calls others has a `## When a called skill isn't installed` section: one
row per called skill (and per `superpowers:` skill) saying what to do without it — a
concrete action, never "improvise".

## Why

1. Repos install skills one at a time (`npx skills add <source> --skill <name>`), so a
   sibling may be absent, and a step that points at a missing sibling fails silently:
   the agent reads a path that isn't there and improvises.
2. `skills update` deletes and recreates each skill folder independently, so a path
   into another skill breaks when the two skills' versions drift.
3. A skill that states its own rules can be reviewed and changed alone; a change to
   one skill can't quietly change another's behaviour.

## How to share

When two skills need the same file, ship a copy in each and add the group to
`COPY_GROUPS` in `tests/template/test_skill_copies.py`, which fails when the copies
differ: fix the first path in the group and copy it to the rest. Never point across
folders, and never add a shared folder the skills read: `npx skills add` wouldn't
ship it. Reading repo-owned files (`.agents/rules/`, `.agents/skill-config/`,
`AGENTS.md`, the `Makefile`) is fine; they belong to the repo, not to a skill.

A copied script that runs a command the agent must not be prompted for gets its
exact command in that skill's `allowed-tools`, and the release notes name the allow
entry for downstream repos. A downstream repo's `.claude/settings.json` is its own,
and a skills bump doesn't add allow entries to it. `allowed-tools` covers only
Claude Code, and only for the turn that invokes the skill; the command gate and
other harnesses read the settings.

## Enforcement

`review-skill`'s validator fails a skill whose `SKILL.md`, `allowed-tools` or
`references/` point into another skill's folder (`../<name>/`,
`.agents/skills/<name>/`, a `<<name> skill dir>` placeholder) or run a script outside
its own. This rule covers what a regex can't: a rule-read written with no path at all
("follow `resolve-pr-concerns` Step 5a").
