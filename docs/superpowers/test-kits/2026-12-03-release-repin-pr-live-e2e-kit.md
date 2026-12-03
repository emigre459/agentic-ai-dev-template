# Live test: the re-pin PR opens and merges itself on a release (#110)

This proves on real GitHub what the unit tests can't:
- the `re-pin skills` job mints the App token from the `skills-update` environment after `publish release`;
- the re-pin PR it opens runs CI, because the App pushed it;
- auto-merge lands that PR with no human action, under this repo's `main` ruleset;
- `skills drift` warns on other PRs while the pin lags, and is back in sync after the merge;
- `/release` follows the PR to merged.

It runs on this repo at the next real release, after #110 merges. Expect about 15 minutes, plus two browser clicks (Create, Install) the first time.

**Live unknown.** The `main` ruleset has `require_extra_approval_for_unattributed_changes: true`. GitHub may hold a PR whose commits a bot pushed until someone approves it. If so, Check D shows the PR still open after green checks, with `reviewDecision: REVIEW_REQUIRED`. That decides whether auto-merge can be fully hands-off here: either turn the setting off, or approve each re-pin PR.

**Pass criterion:**
- Check D: the re-pin PR merges itself, with no human click.
- Check E: another PR shows `LAG (warning)` before the merge and `IN SYNC` after it.

## 0. Variables

Run everything from your checkout of `main` after #110 merges. Paste one block at a time, and wait for the prompt before pasting the next.

```bash
T=$(git rev-parse --show-toplevel)
REPO=emigre459/agentic-ai-dev-template
SETUP="$T/.agents/skills/upgrade-deps/scripts/setup_skills_update_app.py"
git -C "$T" switch -q main && git -C "$T" pull -q --ff-only
```

## 1. One-time: secrets for the `skills-update` environment

On 2026-12-03 the environment existed with `deployment_branch_policy: null` and no secrets. The script restricts it to `main` first, then adds the secrets.

```bash
python3 "$SETUP" --repo "$REPO" --no-lane     # click Create, then Install (this repo only), then Enter
gh api "repos/$REPO/environments/skills-update" --jq .deployment_branch_policy
gh secret list --env skills-update --repo "$REPO"
```

**Check A.** The policy prints `{"custom_branch_policies":true,...}`, not `null`. The list shows `SKILLS_UPDATE_APP_CLIENT_ID` and `SKILLS_UPDATE_APP_PRIVATE_KEY`.

## 2. Before the release: the pin matches the newest release

```bash
node "$T/.github/actions/skills-drift/skills-lock.mjs" lag --root "$T"; echo "rc=$?"
```

**Check B.** `IN SYNC: ... pinned to vX.Y.Z, the newest release.`, then `rc=0`.

## 3. Cut the release

Run `/release` in a Claude Code session and give the OK. It follows `release.yml` and then the re-pin PR. Note the run it reports, or find it:

```bash
RUN=$(gh run list -R "$REPO" --workflow release.yml --limit 1 --json databaseId --jq '.[0].databaseId')
gh run watch "$RUN" -R "$REPO" --exit-status
gh run view "$RUN" -R "$REPO" --json jobs --jq '.jobs[] | "\(.name): \(.conclusion)"'
TAG=$(gh release view -R "$REPO" --json tagName --jq .tagName); echo "$TAG"
```

**Check C.** `publish release: success` and `re-pin skills: success`. In the `re-pin skills` job, the "Mint a GitHub App token" step succeeded rather than being skipped:

```bash
gh run view "$RUN" -R "$REPO" --json jobs --jq '.jobs[] | select(.name == "re-pin skills") | .steps[] | "\(.name): \(.conclusion)"'
```

## 4. The re-pin PR

Run this block **as soon as the PR opens**, before it merges:

```bash
N=$(gh pr list -R "$REPO" --head "release-pin-$TAG" --state all --json number --jq '.[0].number'); echo "PR #$N"
gh pr view "$N" -R "$REPO" --json author,title,files,autoMergeRequest \
  --jq '{author: .author.login, title, files: [.files[].path], autoMerge: (.autoMergeRequest != null)}'
gh pr checks "$N" -R "$REPO" --watch
```

Then wait for the merge:

```bash
until s=$(gh pr view "$N" -R "$REPO" --json state --jq .state) && [ "$s" != OPEN ]; do sleep 10; done; echo "$s"
gh pr view "$N" -R "$REPO" --json state,mergedBy,mergeStateStatus,reviewDecision
```

**Check D:**
- The author is the App (`app/<name>`), not `github-actions`.
- The title is `Pin the template's skills to <tag>`.
- The only file changed is `.github/template-skills-lock.json`.
- `autoMerge: true`.
- The required checks ran on the PR and passed.
- The final state is `MERGED`, with nobody clicking anything.

If it is still `OPEN` a few minutes after the checks go green, stop the wait (Ctrl-C) and record `mergeStateStatus` and `reviewDecision`. That is the live unknown above.

## 5. The lag window on another PR

Choose any PR that was open while the re-pin PR was unmerged. If there was none, push an empty commit to a scratch branch and open a draft PR during step 4. Read its `skills drift` log:

```bash
gh pr checks <other-pr> -R "$REPO" | grep "skills drift"
gh run view <that-run-id> -R "$REPO" --log | grep -E "IN SYNC|LAG"
```

**Check E.** Before the re-pin merge, the drift check showed `LAG (warning): ...` and passed. After the merge, a re-run shows `IN SYNC`. Close the scratch PR if you made one.

## 6. The `release` skill's report

**Check F.** The `/release` session reports the re-pin PR by number and its merged state. It doesn't merge it or turn on auto-merge itself.

## Not covered here

- The missing-secrets error and the by-hand fallback. Unit tests pin the message, and Check A's setup removes the path.
- A newer release published before the re-pin job runs (the skip), and superseded `release-pin-*` PRs being closed. Unit tests cover both against a real git origin.
- No teaching notebook. The template has no notebook tooling.

## Results to send back

| Check | Expected | Seen |
|-------|----------|------|
| A | policy not null; both App secrets in the environment | |
| B | `IN SYNC` for the current release, rc 0 | |
| C | `publish release` and `re-pin skills` both succeed | |
| D | App-authored PR, lock file only, auto-merge on, CI ran, merged with no human click (else `mergeStateStatus` / `reviewDecision`) | |
| E | other PR: `LAG (warning)` before, `IN SYNC` after | |
| F | `/release` reports the merged re-pin PR without merging it itself | |
