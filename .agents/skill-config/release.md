<!-- .agents/skill-config/release.md: this template repo's own release notes -->

This file is the template repo's, not a consumer's: `make init` deletes it when a new
repo is made from the template, and `npx skills` never copies it (it installs only
`.agents/skills/` folders).

## Hold a release that changes no skill

A release of this repo is what consumer repos install: their nightly skills update
moves every pinned skill to the newest release and auto-merges it, whether or not a
skill changed. A release that changes no skill sends every consumer an update PR that
changes only the recorded versions.

So at the end of Step 2, show which skills the release changes. Compare
`.agents/skills/` (every folder in it is a published skill) with the last published
release, the `tagName` from Step 0's command:

```bash
git fetch origin --tags
git diff --stat <last published tag> origin/main -- .agents/skills/
```

List the changed skills by folder name next to the version. If none changed, say so,
recommend not releasing, and leave the draft to collect PRs until one changes a
skill. Go on only if the user chooses to release anyway (say, a workflow fix that
repos made from the template should start from); otherwise stop.

In Step 4, show the changed skills with the version and the paragraph.

## After Step 6: re-pin the skills

The template's own lock, `.github/template-skills-lock.json`, records each skill's
hash, and a release adds the tag, so repos that install the skills at `vX.Y.Z` can
verify them. (It is not at the root: the skills CLI would then hide every skill it
lists from `npx skills add`. `make init` turns it into the new repo's
`skills-lock.json`.)

Offer it to the user with `AskUserQuestion`; do it only on their OK, never
automatically. Then:

1. `git fetch origin --tags`, then branch off the latest `main`:
   `git switch -c release-pin-vX.Y.Z origin/main`.
2. `make skills_lock TAG=vX.Y.Z`, which records the tag and its hash for every skill
   in `.github/template-skills-lock.json`.
3. Commit and push (the `push-every-commit` rule), then open a PR that names the
   release it pins. It follows this repo's normal PR rules: the pre-PR check
   `pr-check-scope` requires and green CI first, then `resolve-pr-concerns`.
   The user merges it.

## Red flags (on top of the skill's)

- Publishing a release that changes no skill without the user choosing to, or
  without showing them the changed skills first.
- Merging the re-pin PR, or opening it without the user's OK.
