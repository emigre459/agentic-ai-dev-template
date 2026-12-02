# setup_skills_update_app: --environment-only output (#135) — design

**Size:** a small change. Short design, approved at the read-back on 2026-12-02.

## Intent

#97's live test found two problems in `setup_skills_update_app.py`'s output:

- `--environment-only` always prints the "Put the secrets in it" steps, even when
  the `skills-update` environment already holds the secrets.
- `move_steps` appends its "Until these are gone, a workflow on any branch can still
  read those copies…" warning as a list item, so it prints like a command, in
  both `--environment-only` and the App run's `Next:` list.

## Goals

- `--environment-only` lists the environment's secret names
  (`gh api --paginate repos/<repo>/environments/skills-update/secrets --jq '.secrets[].name'`),
  names the ones already set, and prints set-up steps only for what's missing:
  - **half an App** (one of the two App secrets), checked first: only the missing
    App secret's step; no PAT option. The workflow's "Detect configured secrets"
    step fails on half an App even with the PAT set, so with the PAT also there it
    adds how to delete the lone App secret to use the PAT alone. Never complete.
  - **complete** (both App secrets, or the PAT with no App secret): `Nothing to set.`
  - **none set**: today's full steps (a PAT, or an App).
- The "delete the old key on the App's page" note prints only when the App-key step
  prints.
- If reading the environment's secrets fails, print the full steps plus one line
  saying it couldn't check which are set (the run doesn't fail: the environment
  itself is ready).
- `move_steps` returns only the removal commands. A new `LEFTOVER_WARNING`
  constant prints once, as a plain indented sentence directly after the removal
  commands (no `- ` bullet), in both outputs.

## Non-goals

What the script creates or checks (the environment, its branch policy, the
workflow check, the leftover lookup) is unchanged.

## Approaches

1. **Read the environment's secrets in `_environment_only` (chosen).** One
   `gh api` read, the same shape as `leftover_secrets`.
2. Let the person run `gh secret list --env` themselves. That's the manual step the
   card removes.

For the warning: (a) **keep it out of `move_steps`, print it after the commands
(chosen)**; (b) return a `(steps, warning)` tuple, which complicates both callers
for one sentence.

## Calls made (approved at read-back)

- Half an App prints only the missing App secret's step, and is never complete,
  even with the PAT set (found in the branch review: the workflow fails on it).
- The old-key note is tied to the App-key step.
- A failed environment-secrets read falls back to the full steps with a note.
