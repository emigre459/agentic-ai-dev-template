# Live test: the review gate finishes CodeRabbit v2 reviews from GitHub signals (#156)

This proves on a real consumer repo what the unit tests can't:
- a v2 full review that posts no "finished" reply reads `finished` (from its review or its check run);
- a clean v2 full review that submits no review at all reads `finished` and `pass` once the gate can read check runs;
- a private repo's token without `checks: read` degrades to a `::warning::`, never an erroring gate;
- with `checks: read` and the `check_run` trigger, the gate turns green within about a minute of CodeRabbit's check finishing, without the 30-minute sweep.

It runs on a consumer repo that uses CodeRabbit, after v0.6.0 is published. Expect about 30 minutes, most of it waiting for CodeRabbit.

**Live unknown.** A public repo's token reads check runs without `checks: read`. That was probed live on 2026-12-10, and both GraphQL and REST returned data with exit 0. What a **private** repo returns has not been seen yet. The script treats `Resource not accessible by integration`, `HTTP 403` and `FORBIDDEN` as "no access". Check C below is the first real look. If it shows a Python traceback instead of a warning, land the workflow edit (step 4) at once, and open an issue on the template with the log line.

**Pass criterion:**
- Check C: the gate run logs a `::warning::` naming `checks: read`, or nothing, and no traceback.
- Check E: a PR whose CodeRabbit full review came back clean shows `review-gate` `success`.
- Check F: the same holds within about a minute of the check run finishing, with no manual dispatch.

## 0. Variables

Run from any directory with `gh` logged in to an account that can read the consumer repo and run its workflows.

```bash
DOWNSTREAM=owner/repo          # the consumer repo that uses CodeRabbit
TEMPLATE=emigre459/agentic-ai-dev-template
gh release view v0.6.0 --repo "$TEMPLATE" --json tagName,publishedAt
```

**Check A.** It prints `"tagName":"v0.6.0"`. If v0.6.0 isn't published yet, stop here.

## 1. Before: pick the PRs to watch

Pick two open PRs where someone posted `@coderabbitai full review`:
- `PR_FINDINGS`: CodeRabbit's newest review starts with `## Actionable comments` and has no "Full review finished" reply.
- `PR_CLEAN`: CodeRabbit posted no review after the request, and its `CodeRabbit` check run on the head reads `Finished` / success.

If no clean one exists, post `@coderabbitai full review` on a small PR you expect to come back clean.

```bash
PR_FINDINGS=123
PR_CLEAN=456
for pr in $PR_FINDINGS $PR_CLEAN; do
  sha=$(gh pr view $pr --repo "$DOWNSTREAM" --json headRefOid --jq .headRefOid)
  echo "PR $pr $sha: $(gh api repos/$DOWNSTREAM/commits/$sha/statuses --jq '[.[] | select(.context=="review-gate")][0] | .state + " - " + .description')"
done
```

**Check B (before).** Both read `pending`, typically "CodeRabbit's full review is still running". That is the bug.

## 2. Take the skills update (resolve-pr-concerns at v0.6.0)

Follow the consumer's own rollout issue: dispatch the skills-update workflow, then let its PR merge. Then confirm the pin:

```bash
gh api repos/$DOWNSTREAM/contents/skills-lock.json -H "Accept: application/vnd.github.raw" \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['skills']['resolve-pr-concerns'])"
```

It names `v0.6.0`.

## 3. Without `checks: read`: the gate degrades, never errors

Run this before the workflow edit lands, while the consumer's `review-gate.yml` still lacks `checks: read`:

```bash
gh workflow run review-gate.yml --repo "$DOWNSTREAM" -f pr=$PR_FINDINGS
sleep 10; RUN=$(gh run list --repo "$DOWNSTREAM" --workflow review-gate.yml --event workflow_dispatch --limit 1 --json databaseId --jq '.[0].databaseId')
gh run watch "$RUN" --repo "$DOWNSTREAM" --exit-status; echo "exit=$?"
gh run view "$RUN" --repo "$DOWNSTREAM" --log | grep -E "::warning::|Traceback|Error" | head
```

**Check C.** `exit=0`. The grep shows either a `::warning::` line saying to add `checks: read` (a private repo refused) or nothing (the repo can read checks anyway), and no `Traceback`. Then:

```bash
sha=$(gh pr view $PR_FINDINGS --repo "$DOWNSTREAM" --json headRefOid --jq .headRefOid)
gh api repos/$DOWNSTREAM/commits/$sha/statuses --jq '[.[] | select(.context=="review-gate")][0] | .state + " - " + .description'
```

**Check D.** `PR_FINDINGS` now reads `success`, or `pending` for a reason other than "still running", such as a local review or code owners. The `review` signal finished it with no reply and no `checks: read`.

## 4. Add `checks: read` and the `check_run` trigger

Make the four edits the template README shows under the review-gate recopy note (`permissions`, `on: check_run`, the job `if:`, the `PR:` env line), or recopy the file from v0.6.0. Merge that PR. Then:

```bash
gh workflow run review-gate.yml --repo "$DOWNSTREAM" -f pr=$PR_CLEAN
sleep 10; RUN=$(gh run list --repo "$DOWNSTREAM" --workflow review-gate.yml --event workflow_dispatch --limit 1 --json databaseId --jq '.[0].databaseId')
gh run watch "$RUN" --repo "$DOWNSTREAM" --exit-status
gh run view "$RUN" --repo "$DOWNSTREAM" --log | grep -E "::warning::|Traceback" | head
sha=$(gh pr view $PR_CLEAN --repo "$DOWNSTREAM" --json headRefOid --jq .headRefOid)
gh api repos/$DOWNSTREAM/commits/$sha/statuses --jq '[.[] | select(.context=="review-gate")][0] | .state + " - " + .description'
```

**Check E.** No warning and no traceback. `PR_CLEAN` reads `success`, or `pending` only for a local review or code owners. The check run alone finished the clean review.

## 5. The `check_run` trigger, hands-off

On a PR whose head CodeRabbit hasn't reviewed, post the full review and don't dispatch anything:

```bash
PR=789
gh pr comment $PR --repo "$DOWNSTREAM" --body "@coderabbitai full review"
# wait until CodeRabbit's check on the head completes, then:
sha=$(gh pr view $PR --repo "$DOWNSTREAM" --json headRefOid --jq .headRefOid)
gh api "repos/$DOWNSTREAM/commits/$sha/check-runs?check_name=CodeRabbit" --jq '.check_runs[0] | .conclusion + " " + .completed_at'
gh run list --repo "$DOWNSTREAM" --workflow review-gate.yml --event check_run --limit 3 --json createdAt,conclusion
gh api repos/$DOWNSTREAM/commits/$sha/statuses --jq '[.[] | select(.context=="review-gate")][0] | .state + " - " + .description + " @ " + .created_at'
```

**Check F.** A `check_run`-triggered gate run started within about a minute of the check's `completed_at`. The `review-gate` status after it no longer says "still running".

## 6. If something is off

Run the script yourself to see the state the gate computed, from a checkout of the consumer repo on `main`:

```bash
python3 .agents/skills/resolve-pr-concerns/scripts/reviewer_state.py --repo "$DOWNSTREAM" --pr $PR_CLEAN \
  | python3 -c "import json,sys; d=json.load(sys.stdin); print({k: d.get(k) for k in ('final_review_outcome','final_review_ambiguous','verdict','reported_finding_count','check_signal','review_running')})"
```

- `final_review_ambiguous: true`: another command's request overlaps this one. Post the same command again; that always breaks the tie.
- `check_signal` `unavailable`: its `remedy` names the missing permission.
- `final_review_outcome: pending` with a finished `CodeRabbit` check on the head: check that the check started after the request comment. A check that started before it belongs to an earlier run.

A `pending` that none of these explain is a bug. Open an issue on the template with this output and the PR's comment and review timestamps.
