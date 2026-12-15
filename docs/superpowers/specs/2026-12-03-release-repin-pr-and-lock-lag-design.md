# Re-pin the template's skills on every release, and flag a lagging lock (#110)

## Intent

The template's `.github/template-skills-lock.json` records the release tag and hash
of every skill, and `make init` turns it into a new repo's `skills-lock.json`. So a
stale pin means new repos start on old skills. It stayed on v0.1.0 through v0.2.0
because the re-pin is a manual follow-up the `release` skill only offers: a release
published without the skill never gets one, and `skills drift` only checks the lock
against the tag the lock itself names, so a stale pin stays green.

This change makes the re-pin automatic and self-landing, and makes a lagging pin
visible in CI. The user's goal (2026-12-03): `/release` goes all the way through,
re-pin included, with no human involvement after the release OK.

## Goals

1. After `release.yml` publishes, a second job opens the re-pin PR on
   `release-pin-<tag>` off `main` (running `make skills_lock TAG=<tag>`), using the
   skills-update App token (or PAT) so its CI runs, and turns on auto-merge so it
   lands once its required checks pass.
2. `skills drift`, in template mode, compares the lock's `ref` with the newest
   published release: passes when they match, warns while that release is under 24
   hours old, and fails after that.
3. The template's `release` notes (`.agents/skill-config/release.md`, "After Step 6")
   follow the workflow's re-pin PR to merged, and recover when the workflow didn't
   open it.
4. Tests pin the template-only skip, the token wiring, the auto-merge, the lag
   check's three states, and the release notes' wording.
5. The README says how to give the template repo the skills-update secrets (it has
   the `skills-update` environment, from #97, but no secrets as of 2026-12-03).

## Non-goals

- Consumer repos: the re-pin job is skipped there (no template lock), and the lag
  check runs only in template mode. Nothing changes for them.
- Keeping re-pin PRs out of the next release's notes or version (they count as a
  patch PR today; unchanged).
- Making the re-pin PR pass a required review. The template's live `main` ruleset
  requires no approving review and no `review-gate`; a repo that adds one would
  need its own lane for these PRs (not built here). *Update 2026-12-15 (#189): the
  ruleset now requires `review-gate`, and `.github/release-pin-lane.json` is that
  lane.*

## Anti-goals

- A re-pin failure must never undo or block the release: the release is already
  published when the re-pin job runs.
- The lag check must never pass silently when it can't tell (API error): it fails,
  like the consumer-mode check does on a network error.
- No agent merges anything: auto-merge is the workflow's, configured by the user's
  standing decision. The `release` skill never turns on auto-merge or merges.

## Constraints

- `release.yml` ships to seeded repos (README, "In your own repo"), so the new job
  must be a no-op there: skip when `.github/template-skills-lock.json` is absent.
- Secrets live in the `skills-update` environment, which should allow only the
  default branch. `release.yml` runs only from `main`, so its job can use it
  (`environment: {name: skills-update, deployment: false}`, as `skills-update.yml`
  does). **On the template repo today the environment exists with no deployment
  branch policy** (`deployment_branch_policy: null`, checked 2026-12-03), so secrets
  put in it now would reach any branch. `setup_skills_update_app.py` sets the policy;
  the README step runs it first and checks the policy before any secret is added.
- The release tag is pushed by a person and is lightweight (no date), so git alone
  can't tell a release's age.
- `skills-lock.mjs` is stdlib-only Node (no `npm install`). Default-lane Python tests
  can't reach the network (`.agents/rules/python/tests-no-network.md`).
- Repo hard stop: an agent never merges without the user's one-off OK, and a config
  file can't lift that. This applies to the skill's fallback path, not to the
  workflow.

## Approaches (how the lag check learns the release's age)

1. **Ask GitHub (picked by the user).** Read the latest published release
   (`tag_name`, `published_at`) from the API in a separate step of the same
   `skills drift` job. The existing offline hash check is unchanged. An API outage
   fails the check, as consumer mode already does.
2. Use the tagged commit's date: offline, but a release cut days after the last
   merge would fail every PR at once. Rejected.
3. Switch releases to annotated (dated) tags: offline and accurate, but changes the
   release skill, the README's manual steps, and needs a fallback for plain tags.
   Rejected.

## Design

### 1. The re-pin job in `release.yml`

- The `release` job exposes the published tag as a job output
  (`steps.drafter.outputs.tag_name`).
- New job `re-pin` (name `re-pin skills`), `needs: release`, same
  `if: github.ref == 'refs/heads/main'`, `environment: {name: skills-update,
  deployment: false}`, `permissions: contents: read` (the job token only reads;
  every write uses the App/PAT token).
- Steps, in order:
  1. Checkout `main` with full history and tags.
  2. **Detect the template lock.** If `.github/template-skills-lock.json` is absent,
     print a notice and skip every later step (step-output gating, as
     `skills-update.yml` does with `is_template`; a job-level `if:` runs before
     checkout).
  3. **Detect secrets / mint App token / choose token**: the same three steps as
     `skills-update.yml` (App client ID + key → `actions/create-github-app-token`
     with `contents: write` and `pull-requests: write`; else the PAT; half an App
     is an error; neither is an error). The no-secret error names
     `setup_skills_update_app.py`, says the release itself is already published,
     and says how to re-pin once the secrets are set: re-run this job.
  4. Setup Node 22 (`make skills_lock` runs `skills-lock.mjs`).
  5. **Build and open the PR** with the chosen token only in this step's env:
     - `git switch -c release-pin-<tag> origin/main`; `make skills_lock TAG=<tag>`.
     - No change to the lock → notice "already pinned to <tag>", exit 0.
     - An open PR from `release-pin-<tag>` already exists → make sure auto-merge
       is on, report it, exit 0 (a re-run converges).
     - Commit as `github-actions[bot]` (as the skills-update action does), push with
       the chosen token (replacing checkout's `GITHUB_TOKEN` extraheader, as the
       skills-update action does, or the push wouldn't trigger CI). A leftover
       remote branch from a failed earlier run is overwritten (the branch is the
       job's own).
     - `gh pr create --base main --head release-pin-<tag>`, title
       `Pin the template's skills to <tag>` (the title the manual re-pins used),
       body naming the release and saying the PR merges itself once its checks pass.
     - `gh pr merge <n> --auto --squash`. If that fails, the job fails and prints
       the command to run by hand.
     - **Superseded re-pin PRs** (my call, from the builder check): close every other
       open `release-pin-*` PR from this repo with a comment naming the new one, and
       delete its branch. Back-to-back releases (v0.4.0, v0.4.1) would otherwise
       leave two PRs editing the same lock lines, and the older one landing last
       would move the pin backwards.
  6. Write the PR URL (or the reason nothing was opened) to the step summary.
- The tag reaches every script only through `env`, never `${{ }}` in `run:`.

### 2. The lag check

- New subcommand `node skills-lock.mjs lag [--root <repo>]` (template only).
  - Reads `.github/template-skills-lock.json`'s `ref` (all entries share one; a lock
    without a `ref` counts as not pinned).
  - Asks `gh api repos/{owner}/{repo}/releases/latest` (run in `--root`; the
    executable comes from `GH_CMD`, default `gh`, as a test seam like
    `update-pr.sh`'s). That endpoint returns the newest published, non-draft,
    non-prerelease release.
  - Verdicts:
    - **No published release** (404) → pass, "no release yet".
    - **Lock `ref` equals `tag_name`** → pass, "in sync".
    - **Differs, release published under 24 hours ago** → warn and pass: name both
      tags, the release's age, and that its re-pin PR (`release-pin-<tag>`) should
      be open. In Actions (`GITHUB_ACTIONS=true`) also emit a `::warning::`
      annotation.
    - **Differs, 24 hours or older** → fail (exit 1), naming both tags and the
      remedy: merge the re-pin PR, or re-run the release workflow's `re-pin skills`
      job, or `make skills_lock TAG=<tag>` in a PR.
  - Blocking is intended: `skills drift` is a required check, so after 24 hours
    every PR fails it until a re-pin lands (the card's ask). The re-pin PR itself
    passes (its lock is in sync), and any PR can carry the re-pin itself with
    `make skills_lock TAG=<tag>`.
    - **Any other `gh` failure** or an unreadable answer → exit 2, failing the job.
- `.github/actions/skills-drift/action.yml`: in template mode, after the existing
  `check --template`, run `lag` with `GH_TOKEN` set to the job's own token. Consumer
  mode is unchanged. Both checks run even when the first fails, so one CI run reports
  both (the builder picks the mechanism).
- The check sees `tag_name` from the API, so it needs no tag fetch beyond what the
  job already does.

### 3a. The `release` skill's Step 5 (`.agents/skills/release/SKILL.md`)

My call, from the builder check: `gh run watch --exit-status` fails when any job
fails, and Step 5 says "if the run fails, report and stop", so a failed re-pin job
would stop the skill before the re-pin recovery below. Step 5 changes so the release
is judged by the `publish release` job: if it succeeded, the release is out and the
skill goes on to Step 6 even when a later job failed (report that job's failure;
the template's notes handle the re-pin job). If `publish release` failed, stop as
today. Consumer repos are unaffected in practice: their re-pin job is skipped.

### 3. The template's release notes (`.agents/skill-config/release.md`)

Replace "After Step 6: re-pin the skills" with a step that follows the workflow:

1. From the release run of Step 5, read the `re-pin skills` job's result
   (`gh run view <run-id> --json jobs`).
2. **It opened the PR** (`gh pr list --head release-pin-vX.Y.Z --state all`): report
   the link, wait for its checks (`gh pr checks <n> --watch`), then confirm it merged
   (`gh pr view <n> --json state,mergedAt`). Auto-merge lands it; the skill never
   merges it. If a check fails, report it and fix it like any PR (with
   `resolve-pr-concerns` where it's installed).
3. **It was already pinned** (the job says so) → report, done.
4. **It failed for missing secrets** → say so, point to the README's secrets setup,
   and once they're set re-run the job (`gh run rerun <run-id> --job <job-id>`);
   then continue at 2.
5. **It can't run** (the user won't set up secrets now) → open the PR by hand as
   before (branch, `make skills_lock TAG=vX.Y.Z`, commit, push, PR), without a
   separate OK. The user merges it, or gives a one-off OK to merge or turn on
   auto-merge: the skill never does either on its own.

The red flags change accordingly: merging the re-pin PR or turning on its auto-merge
without the user's one-off OK; asking for an OK to open the fallback PR is no longer
required.

### 4. README

- "Cutting a release", "In this template": the workflow now opens the re-pin PR and
  it merges itself; the skill follows it; `skills drift` warns, then fails, when the
  lock lags the newest release by 24 hours.
- New short subsection (under "In this template" or "Staying up to date") on giving
  the template repo the secrets: run
  `python3 .agents/skills/upgrade-deps/scripts/setup_skills_update_app.py --repo <owner/name> --no-lane`
  (the template needs no lane file: its nightly job is skipped and the re-pin
  branch isn't `skills-update`), or `--environment-only` plus a PAT. Then verify
  with `gh secret list --env skills-update`. Plain-ASCII code blocks.
- "The drift check": the template mode's lag verdicts.

### 5. Tests

- `tests/template/test_release_workflows.py` (or a new file): the `re-pin` job's
  wiring (needs, `if`, environment, read-only job permissions, token reaches only
  the PR step through env, App token permissions, the tag only through env), the
  template-only skip (the detection step's script run on a repo with and without
  the lock), the no-secret error naming `setup_skills_update_app.py`, the PR step's
  behavior with a fake `gh` (opens the PR and turns on auto-merge; no-op when the
  lock is already pinned; converges when the PR exists; fails when auto-merge can't
  be turned on).
- `tests/template/test_skills_lock.py`: `lag` with a fake `GH_CMD` for in sync,
  warning window, failing, no release (404), and `gh` error; `action.yml` runs `lag`
  in template mode only.
- The release skill's Step 5 judges the release by the `publish release` job.
- The release notes' wording: follows the workflow's PR, never merges or turns on
  auto-merge itself, re-runs the job after secrets are set, the fallback.
- README: the secrets setup command and the lag behavior.

## Left to the builder

- Inline `run:` scripts versus a small script file for the PR step (the existing
  tests run inline steps with a fake `gh`; either is fine if it's testable).
- Exact wording of messages, the PR body, and the README text.
- How `action.yml` keeps the second check running after the first fails.

## Live test (after merge, needs the secrets)

First, set the environment's branch policy and the secrets (README step) and check
`gh api repos/<owner/name>/environments/skills-update --jq .deployment_branch_policy`
is not null. Then the next release proves the job end to end: the re-pin PR opens
under the App, its CI runs, and auto-merge lands it. One live unknown: the live `main` ruleset has
`require_extra_approval_for_unattributed_changes: true`, which might hold a
bot-authored PR for approval. If it does, the fix is a ruleset decision for the user.
