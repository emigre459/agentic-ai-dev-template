# Live E2E kit: the harness reviewer (#164)

What this proves that the in-session tests can't: the `review-gate` workflow,
running on GitHub Actions with its own `GITHUB_TOKEN`, reads a harness round from a
PR comment, checks its author's write access, and posts the right status.

Why it waits for the merge: `review-gate.yml` always checks out and runs the
**default branch's** copy of `review_gate.py`. The stack's own PRs run main's old
script, so the first live harness gate is on the first PR opened after the stack
merges.

The one thing no test can settle: whether the Actions `GITHUB_TOKEN` (the workflow
grants `contents`, `pull-requests`, `issues`, `checks: read` and `statuses: write`)
may call `GET repos/{owner}/{repo}/collaborators/{login}/permission`. If it can't,
every harness round reads as "could not verify write access" and the gate never
goes green. Step 5 is the required check for it.

## Before you start

- The #164 stack is merged into `main`.
- You are signed in to `gh` as an account with write access (`gh auth status`).
- Run every command from a clone of the repo with `main` pulled.

```bash
REPO=emigre459/agentic-ai-dev-template
git switch main && git pull
```

## 1. Open a throwaway PR

```bash
git switch -c harness-gate-live-check
echo "harness gate live check" > docs/harness-gate-live-check.md
git add docs/harness-gate-live-check.md
git commit -m "Harness gate live check (throwaway)"
git push -u origin harness-gate-live-check
gh pr create --draft --title "Harness gate live check (throwaway)" --body "Live E2E for #164. Close without merging."
PR=$(gh pr view --json number --jq .number)
HEAD=$(gh pr view --json headRefOid --jq .headRefOid)
echo "PR=$PR HEAD=$HEAD"
```

## 2. The gate asks for a final round (no trigger comment)

Wait for the `review gate` run that `opened` started, then read the status:

```bash
gh run list --workflow "review gate" --limit 3
gh api "repos/$REPO/commits/$HEAD/statuses" \
  --jq '[.[] | select(.context=="review-gate")][0] | .state + "  " + .description'
```

Expected: `failure  Harness reviewer: no final round on <sha7>: record one with local_review.py --record --final`

Also check the PR has **no** bot trigger or final-review comment posted for it.

## 3. Record a clean final round

```bash
echo '[]' > /tmp/harness-findings.json
python3 .agents/skills/resolve-pr-concerns/scripts/local_review.py \
  --repo "$REPO" --pr "$PR" --record /tmp/harness-findings.json --final
echo "exit $?"
```

Expected: JSON with `"status": "reviewed"`, exit `0`, and a new PR comment
holding a `local-review:v1` marker for the head.

## 4. Let the comment re-run the gate

The marker comment fires the workflow's `issue_comment` trigger. Wait for it:

```bash
gh run list --workflow "review gate" --limit 3
gh run watch "$(gh run list --workflow 'review gate' --limit 1 --json databaseId --jq '.[0].databaseId')"
```

If no run started, dispatch one:

```bash
gh workflow run "review gate" -f pr="$PR"
```

## 5. REQUIRED: the status is green (token check)

```bash
gh api "repos/$REPO/commits/$HEAD/statuses" \
  --jq '[.[] | select(.context=="review-gate")][0] | .state + "  " + .description'
```

**Pass:** `success  Harness reviewer: final round on <sha7>, 0 finding(s) answered`

**Fail:** `failure  Harness reviewer: could not verify write access for <your login>; see references/reviewers/harness.md`
means the Actions token can't call the permission endpoint. Stop and report it,
with the log lines:

```bash
gh run view "$(gh run list --workflow 'review gate' --limit 1 --json databaseId --jq '.[0].databaseId')" --log \
  | grep -iE "permission|403|404|collaborators" | head -20
```

Any other failure text: copy it and the run log back to the build session.

## 6. Optional: an unanswered finding holds the gate

```bash
cat > /tmp/harness-findings.json <<'JSON'
[{"severity": "should-fix", "path": "docs/harness-gate-live-check.md", "line": 1,
  "title": "Throwaway finding", "body": "Live-check finding.", "disposition": "fix"}]
JSON
python3 .agents/skills/resolve-pr-concerns/scripts/local_review.py \
  --repo "$REPO" --pr "$PR" --record /tmp/harness-findings.json --final
```

After the gate re-runs, expected:
`failure  Harness reviewer: 1 finding(s) unanswered on <sha7>`.
Change the disposition to `"won't fix: live check"`, record again, and expect
`success  Harness reviewer: final round on <sha7>, 1 finding(s) answered`.

## 7. Optional: a non-writer's marker does not count

Only if you have a second account without write access: copy the newest
`local-review:v1` comment body, post it from that account on a fresh head (push
one more commit first), and expect the gate to stay at "no final round". Unit
tests cover this (`tests/template/test_harness_writer_check.py`), so skip it
without a second account.

## 8. Clean up

```bash
gh pr close "$PR" --delete-branch
git switch main && git branch -D harness-gate-live-check
```

## Pass / fail

- **Pass:** step 2 shows the "no final round" failure with no trigger comment, and
  step 5 shows the green "final round on <sha7>" status.
- **Fail:** anything else in step 2 or step 5. Report the status text and the
  run log back to the build session; a step-5 "could not verify write access" is
  the token gap, not a scripting bug.
