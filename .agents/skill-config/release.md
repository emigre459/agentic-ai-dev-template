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

## After Step 6: follow the re-pin PR

The template's own lock, `.github/template-skills-lock.json`, records each skill's
hash, and a release adds the tag, so repos that install the skills at `vX.Y.Z` can
verify them. (It is not at the root: the skills CLI would then hide every skill it
lists from `npx skills add`. `make init` turns it into the new repo's
`skills-lock.json`.)

The release workflow's `re-pin skills` job pins the lock to the new tag by itself. It
opens a PR and turns on auto-merge. The skill only follows it; it never merges.

1. From the release run of Step 5, read that job's result:
   `gh run view <run-id> --json jobs`.
2. **It opened the PR.** Find it with
   `gh pr list --head release-pin-vX.Y.Z --state all`, report the link, wait for its
   checks (`gh pr checks <n> --watch`), then confirm it merged
   (`gh pr view <n> --json state,mergedAt`). Auto-merge lands it, possibly a moment
   after the checks go green: re-check the PR's state for up to a few minutes,
   waiting on the state, not a fixed sleep (`.agents/rules/shared/no-hardcoded-waits.md`).
   If the checks are green but the PR stays open, report its `mergeStateStatus` and
   `reviewDecision` (`gh pr view <n> --json state,mergeStateStatus,reviewDecision`)
   to the user instead of waiting forever. `review-gate` passes this PR without a
   review (the release-pin lane); if it is red with "no final round" for over 30
   minutes, someone else pushed to the branch, or the lane file doesn't name the bot
   that opened the PR. If a check fails, report it and fix it
   like any PR (`pr-check-scope`, then `resolve-pr-concerns` where it's installed).
3. **No PR was needed**: the job says it was already pinned, or that a
   newer release exists ("not moving the pin backwards"). Report it, done. An empty
   `gh pr list` result means one of these; check the job's summary to be sure.
4. **It failed for missing secrets** (the error names `setup_skills_update_app.py`):
   say so, point to the README's secrets setup, and once the user has set them
   re-run the job (`gh run rerun <run-id> --job <job-id>`), wait for the re-run
   (`gh run watch <run-id> --exit-status`), re-read the job's result (step 1), and only
   then continue at step 2. (During the re-run `gh pr list` is still empty, which is
   not "no PR was needed".)
5. **It failed to turn on auto-merge**: the PR already exists, so do not open
   another. Follow that PR as in step 2. The user merges it, or gives a one-off OK
   to merge it or run the `gh pr merge <n> --auto --squash` the job printed. The
   skill never does either on its own.
6. **Any other `re-pin skills` failure** (the App token can't be minted, half an App,
   the push was rejected, `gh pr create` failed): report the job's error to the user
   and re-run the job once it's fixed; otherwise fall back to the by-hand case below.
7. **It can't run** (the user won't set up secrets now): open the PR by hand, with no
   separate OK. `git fetch origin --tags`,
   `git switch -c release-pin-vX.Y.Z origin/main`, `make skills_lock TAG=vX.Y.Z`,
   commit and push (the `push-every-commit` rule), then open a PR that names the
   release it pins. The PR follows this repo's normal PR rules: the pre-PR check
   `pr-check-scope` requires, green CI, and a final review round
   (`resolve-pr-concerns`), before you call it ready: `review-gate`'s release-pin lane
   passes only the bot's own PR. The user
   merges it, or gives a one-off OK to merge it or turn on its auto-merge. The skill never does either on its own.

## Red flags (on top of the skill's)

- Publishing a release that changes no skill without the user choosing to, or
  without showing them the changed skills first.
- Merging the re-pin PR or turning on its auto-merge without the user's one-off OK.
- Stopping at a failed `re-pin skills` job instead of following the recovery above.
