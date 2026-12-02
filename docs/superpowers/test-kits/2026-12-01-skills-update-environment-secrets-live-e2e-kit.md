# Live test: the bot's token only on the default branch (#97)

This proves on real GitHub what the unit tests can't:
- the setup script creates a `skills-update` environment that only `main` can use, and puts the App's secrets there;
- a run from `main` mints the token;
- a run from any other branch can't: the environment refuses it, or, with the line removed, there's no secret;
- whether `deployment: false` still enforces the branch rule (it decides whether we switch modes);
- leftover repo-level secrets are reported, not deleted;
- **required before merge:** what happens on a private repo of a **GitHub Free** account.

It takes about 20 minutes and two browser clicks (Create, Install). Everything happens in throwaway repos you delete at the end.

**Pass criterion:**
- Check B's token step succeeds on `main`.
- Checks C and D get no token.
- Check G shows a job with `environment: skills-update` still runs on a Free private repo and reads its repo-level secret.

The update action itself fails later in these runs, because the scratch repo has no skills to update. That's expected: every check reads the **"Choose the token"** step, or whether the job started at all.

## 0. Variables and helpers

Run everything from one terminal, starting in your checkout of this branch. **Paste one block at a time, and wait for the prompt to come back before pasting the next.** A block pasted early is typed into the one still running and garbles it.

```bash
T=$(git rev-parse --show-toplevel)
ME=$(gh api user --jq .login)
REPO="$ME/skills-env-e2e"
BRANCH=97-skills-update-secrets-default-branch-only
SETUP="$T/.agents/skills/upgrade-deps/scripts/setup_skills_update_app.py"
git -C "$T" fetch -q origin && git -C "$T" switch -q "$BRANCH" && git -C "$T" pull -q --ff-only

# Dispatch skills-update.yml on a ref, wait for that run to finish, print its id.
latest() { gh run list -R "$REPO" --workflow skills-update.yml --branch "$1" --event workflow_dispatch --limit 1 --json databaseId --jq '.[0].databaseId // empty'; }
dispatch() {
  before=$(latest "$1"); gh workflow run skills-update.yml -R "$REPO" --ref "$1" >/dev/null   # newer gh prints the run URL
  until r=$(latest "$1") && [ -n "$r" ] && [ "$r" != "$before" ]; do sleep 2; done
  gh run watch "$r" -R "$REPO" >/dev/null 2>&1; echo "$r"
}
steps() { gh run view "$1" -R "$REPO" --json jobs --jq '.jobs[0].steps[] | "\(.name): \(.conclusion)"'; }
```

## 1. Scratch repo whose workflow lacks the line

Safe to rerun: it reuses the repo if `gh repo create` already made it (GitHub can report an error and still create it), and every line stops at the first failure, so nothing runs outside the scratch repo.

```bash
cd ~ && { gh repo view "$REPO" >/dev/null 2>&1 || gh repo create "$REPO" --public; } \
  && { [ -d ~/skills-env-e2e/.git ] || gh repo clone "$REPO" ~/skills-env-e2e; } \
  && cd ~/skills-env-e2e && git symbolic-ref HEAD refs/heads/main \
  && mkdir -p .github/workflows \
  && sed -e "s#uses: ./.github/actions/skills-update#uses: emigre459/agentic-ai-dev-template/.github/actions/skills-update@$BRANCH#" \
         -e '/^    environment: skills-update$/d' \
         "$T/.github/workflows/skills-update.yml" > .github/workflows/skills-update.yml \
  && echo "environment lines: $(grep -c '^    environment:' .github/workflows/skills-update.yml)" \
  && git add -A && git commit -qm "Seed without the environment line" && git push -q -u origin main \
  && echo "STEP 1 OK"
```

Expected: `environment lines: 0`, then `STEP 1 OK`. (The workflow's header comment also mentions `environment:`, so count only the job-level key.) No `STEP 1 OK` means it stopped; fix the error it printed and rerun the block.

**Check A: the script refuses before changing secrets.**

```bash
python3 "$SETUP" --repo "$REPO" --environment-only; echo "exit=$?"
```

Expected: `exit=1`, and the error shows the line `environment: skills-update` to add, and says to merge it first.

## 2. Add the line, then set up the App

```bash
sed "s#uses: ./.github/actions/skills-update#uses: emigre459/agentic-ai-dev-template/.github/actions/skills-update@$BRANCH#" \
    "$T/.github/workflows/skills-update.yml" > .github/workflows/skills-update.yml
grep -c '^    environment:' .github/workflows/skills-update.yml   # expect 1
git commit -qam "Run in the skills-update environment" && git push -q
python3 "$SETUP" --repo "$REPO"     # click Create, then Install (this repo only), then Enter
```

Expected summary: `Set SKILLS_UPDATE_APP_CLIENT_ID and SKILLS_UPDATE_APP_PRIVATE_KEY on the skills-update environment of <you>/skills-env-e2e (default branch main only).` There's no "Next" line about leftovers, because none exist yet.

```bash
gh api "repos/$REPO/environments/skills-update" --jq '.deployment_branch_policy'
gh api "repos/$REPO/environments/skills-update/deployment-branch-policies" --jq '.branch_policies[] | "\(.type) \(.name)"'
gh secret list -R "$REPO" --env skills-update
gh secret list -R "$REPO"
```

Expected:
- `{"custom_branch_policies":true,"protected_branches":false}`;
- exactly one line, `branch main`;
- both App secrets in the environment;
- nothing at repo level.

Run the setup again with `--environment-only`. Expected: no new policy, and "is ready" in the output (the setup is idempotent).

**Rerun keeps hand-added rules.** In Settings → Environments → skills-update, tick "Required reviewers" and add yourself. Then:

```bash
python3 "$SETUP" --repo "$REPO" --environment-only
gh api "repos/$REPO/environments/skills-update" --jq '[.protection_rules[].type]'
```

Expected: the list still has `"required_reviewers"`. The script leaves an environment whose policy is already right alone. Remove the reviewer again before Check B, or B waits for your approval.

## 3. Check B: `main` mints the token

```bash
RUN=$(dispatch main); steps "$RUN"
```

Expected: `Mint a GitHub App token: success` and `Choose the token: success`. A later step may fail: there's nothing to update.

## 4. Check C: another branch is refused

```bash
git switch -qc attacker && git commit -q --allow-empty -m "attacker branch" && git push -q -u origin attacker
RUN=$(dispatch attacker); gh run view "$RUN" -R "$REPO"
```

Expected: the run fails without running any step, with an annotation like `Branch "attacker" is not allowed to deploy to skills-update due to environment protection rules.`

## 5. Check D: drop the line, get no secret

```bash
sed -i.bak '/^    environment: skills-update$/d' .github/workflows/skills-update.yml && rm .github/workflows/skills-update.yml.bak
git commit -qam "no environment" && git push -q
RUN=$(dispatch attacker); steps "$RUN"; gh run view "$RUN" -R "$REPO" --log-failed | grep -m1 'No SKILLS_UPDATE'
```

Expected: `Choose the token: failure`, and the log line `No SKILLS_UPDATE_APP_CLIENT_ID/... secret is set in the skills-update environment (or at repo level)`. `Mint a GitHub App token` is `skipped`.

## 6. Check E: does `deployment: false` keep the branch rule?

```bash
python3 - <<'PY'
p = ".github/workflows/skills-update.yml"
s = open(p).read()
s = s.replace("    runs-on: ubuntu-latest\n", "    runs-on: ubuntu-latest\n    environment:\n      name: skills-update\n      deployment: false\n", 1)
open(p, "w").write(s)
PY
git commit -qam "deployment: false" && git push -q
RUN=$(dispatch attacker); gh run view "$RUN" -R "$REPO"; steps "$RUN"
```

Record which of these you see:
- **Refused with the same annotation as Check C** (`Branch "attacker" is not allowed to deploy to skills-update due to environment protection rules.`): `deployment: false` keeps the branch rule, so we can switch to it and stop the nightly deployment records. "No steps ran" alone isn't enough: a workflow-file error also runs no steps, so check the annotation.
- **Steps ran, and `Mint a GitHub App token: success`:** `deployment: false` bypasses the branch rule. We keep the default mode. (Delete this run's logs; nothing was pushed with the token.)
- **Steps ran, but `Mint a GitHub App token: skipped`** (no secrets reached the job): it doesn't bypass the rule, but it doesn't refuse cleanly either. Send it back as is.

## 7. Check F: leftovers are reported, not deleted

```bash
gh secret set SKILLS_UPDATE_TOKEN -R "$REPO" --body not-a-real-token
python3 "$SETUP" --repo "$REPO" --environment-only
gh secret list -R "$REPO"
```

Expected:
- the output lists `gh secret delete SKILLS_UPDATE_TOKEN --repo <you>/skills-env-e2e`, and says a workflow on any branch can still read it;
- the output has no "delete the old key" line (only the PAT is left over);
- `gh secret list` still shows `SKILLS_UPDATE_TOKEN`, because the script deleted nothing.

Then run the printed delete command.

## 8. Check G (required): a private repo on GitHub Free

This needs an account or org on the **Free** plan. If your personal account is Pro, create a free org at https://github.com/account/organizations/new (Free plan) and use it as the owner. With an org owner, pass `--org <org>` to the script.

```bash
FREE_OWNER=<a Free-plan user or org you admin>
FREE="$FREE_OWNER/skills-env-free-e2e"
cd ~ && gh repo create "$FREE" --private --clone && cd skills-env-free-e2e && git symbolic-ref HEAD refs/heads/main
mkdir -p .github/workflows
sed "s#uses: ./.github/actions/skills-update#uses: emigre459/agentic-ai-dev-template/.github/actions/skills-update@$BRANCH#" \
    "$T/.github/workflows/skills-update.yml" > .github/workflows/skills-update.yml
git add -A && git commit -qm seed && git push -q -u origin main
echo '{"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}' \
  | gh api -X PUT "repos/$FREE/environments/skills-update" --input - ; echo "exit=$?"
python3 "$SETUP" --repo "$FREE" --environment-only; echo "exit=$?"
```

Also try the later calls, in case GitHub accepts the PUT on this plan but refuses what follows:

```bash
gh api "repos/$FREE/environments/skills-update/deployment-branch-policies" ; echo "exit=$?"
gh secret set SKILLS_UPDATE_TOKEN --env skills-update -R "$FREE" --body not-a-real-token ; echo "exit=$?"
```

**Send back:** the raw output of all three `gh` calls (the PUT's error text is what `_NO_ENVIRONMENTS_RE` must match), and the script's output.

Then check that a job with `environment: skills-update` still runs there and reads a repo secret:

```bash
gh secret set SKILLS_UPDATE_TOKEN -R "$FREE" --body not-a-real-token
REPO="$FREE"; RUN=$(dispatch main); gh run view "$RUN" -R "$REPO"; steps "$RUN"
```

Expected (what the design assumes): the job runs, and `Choose the token: success` (it picked the repo-level dummy). A later step fails on the dummy token. **If the job is refused or never starts, stop and tell me:** the workflow's shape has to change before merge.

## 9. Clean up

```bash
gh repo delete "$ME/skills-env-e2e" --yes      # needs: gh auth refresh -s delete_repo
gh repo delete "$FREE" --yes
rm -rf ~/skills-env-e2e ~/skills-env-free-e2e
open "https://github.com/settings/apps"         # skills-env-e2e-skills-update > Advanced > Delete GitHub App
```

## Results to send back

| Check | Expected | Seen |
|-------|----------|------|
| A | `--environment-only` refuses without the workflow line, exit 1 | |
| 2 | environment is `custom_branch_policies: true`, one rule `branch main`, both App secrets in it, none at repo level | |
| B | `main`: Mint + Choose the token succeed | |
| C | `attacker` branch refused before any step | |
| D | no `environment:` line: Choose the token fails with the no-token error | |
| 2b | rerunning `--environment-only` keeps a hand-added required reviewer | |
| E | `deployment: false` from `attacker`: refused with Check C's annotation, or steps ran (Mint success / skipped)? | |
| F | repo-level leftover listed with its delete command, nothing deleted | |
| G | Free private: raw PUT error text; job still runs and reads the repo secret | |
