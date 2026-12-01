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
