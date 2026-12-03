# Re-pin PR on Every Release + Lock-Lag Check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After every release, `release.yml` opens the template's re-pin PR and turns on its auto-merge. `skills drift` warns, then fails, when `.github/template-skills-lock.json` lags the newest published release.

**Architecture:** There are two independent pieces. (1) A new `lag` subcommand in the stdlib-Node `skills-lock.mjs` asks `gh api repos/{owner}/{repo}/releases/latest` for the newest release. The drift action runs it after the existing offline `check --template`, in template mode only. (2) A new `re-pin` job in `release.yml`, after the publish job, mints the skills-update App or PAT token from the `skills-update` environment, regenerates the lock with `make skills_lock TAG=<tag>`, pushes `release-pin-<tag>`, opens the PR, turns on auto-merge, and closes superseded re-pin PRs. The `release` skill's Step 5 and the template's `.agents/skill-config/release.md` follow it.

**Tech Stack:** GitHub Actions YAML with inline bash, Node 22 (stdlib only), `gh` CLI, pytest (tests run the real `node` and `bash` with a fake `gh`/`make` on `PATH`).

**Spec:** `docs/superpowers/specs/2026-12-03-release-repin-pr-and-lock-lag-design.md`

Stack: none - two reviewable concerns (the lag check, the re-pin automation), an expected diff well under 2k lines, and below the stack signals.

## Global Constraints

- The lag threshold is exactly **24 hours** from the release's `published_at`. Under it: warn and pass. At or over it: fail.
- The re-pin branch is `release-pin-<tag>`. The PR title is `Pin the template's skills to <tag>`. The PR base is `main`.
- The re-pin job is skipped (every later step a no-op, no secrets needed) when `.github/template-skills-lock.json` is absent.
- Secrets come from environment `skills-update` with `deployment: false`. The job's own token is `permissions: contents: read`. The App token gets `permission-contents: write` and `permission-pull-requests: write`.
- The no-secret error names `setup_skills_update_app.py`, says the release is already published, and says to re-run this job once the secrets are set.
- Workflow inputs, outputs and secrets reach `run:` scripts only through `env:`. No `${{ }}` inside any `run:`.
- The `release` skill (`.agents/skills/release/SKILL.md`) must still never mention `re-pin`, `make skills_lock` or `release-pin-v`. The existing test `test_the_shipped_release_skill_has_no_re_pin_step` stays green.
- No agent merges or turns on auto-merge. Only the workflow does.
- Default-lane tests never reach the network. A fake `gh` (and a fake `make` where needed) goes first on `PATH`.
- Bash must work on bash 3.2 (macOS) and on Ubuntu runners.
- Push after every commit (`.agents/rules/shared/push-every-commit.md`).

## Review Focus

1. **A manual re-run of an old release run after a newer release has published.** The job must not open a PR that moves the pin backwards. It compares the tag with the newest published release, and exits 0 with a notice when they differ. (Task 4 test.)
2. **`gh api` failures other than 404** (401, 500, network). They must fail the lag check with exit 2, never pass it. Only a 404 means "no release yet". (Task 1 test.)
3. **A lock whose entries disagree on `ref`, or that has no `ref` while a release exists.** Disagreeing refs are an error (exit 2). No `ref` counts as lagging. (Task 1 tests.)
4. **A leftover `release-pin-<tag>` branch on origin, with no open PR, from a failed earlier run.** The push overwrites it, and the PR opens. (Task 4 test.)
5. **A seeded repo with no template lock and no secrets.** The job must pass without touching secrets, because template detection gates every later step. (Task 3 test.)

---

### Task 1: `lag` subcommand in `skills-lock.mjs`

**Files:**
- Modify: `.github/actions/skills-drift/skills-lock.mjs`: the header usage comment, `USAGE`, a new `lag()` with its arg parser, the `main()` dispatch
- Test: `tests/template/test_skills_lock.py` (new section `# --- lag ---`)

**Interfaces:**
- Produces: CLI `node skills-lock.mjs lag [--root <repo>]`, with exit 0 for in sync, warning or no release; 1 for lagging 24h or more; 2 for a usage error, an unusable lock, a `gh` failure or an unreadable answer. The `gh` executable is `process.env.GH_CMD || 'gh'`, run with `cwd: root` and argv `['api', 'repos/{owner}/{repo}/releases/latest']`.
- Produces (stdout lines Task 2 and the README rely on): each starts with `IN SYNC:`, `NO RELEASE:`, `LAG (warning):` or `LAG:`.

- [ ] **Step 1: Write the failing tests**

Add a fake `gh`: a bash script that prints `$FAKE_RELEASE_JSON` and exits 0 when `FAKE_GH_EXIT` is unset. Otherwise it prints `$FAKE_GH_STDERR` to stderr and exits `$FAKE_GH_EXIT`. Pass its path as `GH_CMD`, using the `env` argument of `_node` with `os.environ` copied. Add a helper `_template_lock_repo(root, ref: str | None)` that writes `.github/template-skills-lock.json` (version 2, two skills both with `ref`, or none when `ref is None`). Add `_release(tag, hours_ago: float) -> str` that returns `{"tag_name": tag, "published_at": <UTC ISO now - hours_ago>}`.

```python
def test_lag_passes_when_the_lock_is_on_the_newest_release(tmp_path): ...
    # ref v0.5.0, release v0.5.0 published 100h ago -> rc 0, "IN SYNC:" in stdout
def test_lag_warns_while_the_newest_release_is_under_a_day_old(tmp_path): ...
    # ref v0.4.1, release v0.5.0 1h ago -> rc 0; stdout has "LAG (warning):", "v0.4.1",
    # "v0.5.0", "release-pin-v0.5.0"; no "::warning::" without GITHUB_ACTIONS
def test_lag_warning_is_an_actions_annotation_in_ci(tmp_path): ...
    # same, env GITHUB_ACTIONS=true -> "::warning::" in stdout
def test_lag_fails_once_the_newest_release_is_a_day_old(tmp_path): ...
    # ref v0.4.1, release v0.5.0 25h ago -> rc 1; stdout "LAG:" and
    # "make skills_lock TAG=v0.5.0" and "re-pin skills"
def test_lag_still_warns_just_under_a_day(tmp_path): ...  # 23h -> rc 0, "LAG (warning):"
def test_lag_passes_with_no_published_release(tmp_path): ...
    # FAKE_GH_EXIT=1, FAKE_GH_STDERR="gh: Not Found (HTTP 404)" -> rc 0, "NO RELEASE:"
@pytest.mark.parametrize("stderr", ["gh: Bad credentials (HTTP 401)", "error connecting to api.github.com"])
def test_lag_fails_when_github_cannot_answer(tmp_path, stderr): ...  # FAKE_GH_EXIT=1 -> rc 2
@pytest.mark.parametrize("answer", ["not json", '{"tag_name": "v1.0.0"}', '{"tag_name": "v1.0.0", "published_at": "soon"}'])
def test_lag_fails_on_an_unreadable_answer(tmp_path, answer): ...  # rc 2
def test_lag_counts_an_unpinned_lock_as_lagging(tmp_path): ...
    # ref None, release v0.5.0 25h ago -> rc 1, "LAG:"
def test_lag_rejects_a_lock_whose_entries_disagree_on_ref(tmp_path): ...
    # entries v0.4.0 and v0.5.0 -> rc 2
def test_lag_needs_the_template_lock(tmp_path): ...  # no lock file -> rc 2
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/template/test_skills_lock.py -k lag -v`
Expected: FAIL (exit 2 with "bad command or arguments: lag").

- [ ] **Step 3: Implement `lag(root)` in `skills-lock.mjs`**

- Add `const LAG_GRACE_HOURS = 24;`. Read the lock with `readLock(root, { template: true })`. Collect the distinct string `ref`s. More than one is a `RunError` naming them. None means `pinned = null`.
- Run `GH_CMD` with `execFile` through the existing `run`. When it rejects, treat stderr or stdout containing `HTTP 404` as no release. Anything else is a `RunError` that includes gh's message.
- Parse JSON. `tag_name` must be a non-empty string, and `Date.parse(published_at)` must be finite. Otherwise throw a `RunError`.
- Messages:
  - `IN SYNC: <lock> is pinned to <tag>, the newest release.`
  - `NO RELEASE: no published release yet; nothing to pin.`
  - `LAG (warning): <lock> is pinned to <ref or "no release">, but <tag> was published <N>h ago. Its re-pin PR (release-pin-<tag>) should be open; this check fails once <tag> is 24 hours old.` When `GITHUB_ACTIONS === 'true'`, also print the same text prefixed `::warning::`.
  - `LAG: <lock> is pinned to <ref or "no release">, but <tag> was published <N>h ago. Merge its re-pin PR (release-pin-<tag>), re-run the "re-pin skills" job of that release's release workflow run, or run \`make skills_lock TAG=<tag>\` in a PR.` Exit 1.
- Add `parseLagArgs` (only `--root`), a `lag` branch in `main()`, and the usage line `skills-lock.mjs lag [--root <repo>]` in `USAGE` and in the header comment. Add one header paragraph on what `lag` does and its exit codes.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/template/test_skills_lock.py -v`
Expected: all PASS, including the existing tests.

- [ ] **Step 5: Commit and push**

```bash
git add .github/actions/skills-drift/skills-lock.mjs tests/template/test_skills_lock.py
git commit -m "skills-lock: lag subcommand flags a template lock behind the newest release (#110)"
git push
```

### Task 2: The drift action runs `lag` in template mode

**Files:**
- Modify: `.github/actions/skills-drift/action.yml` (the one step's `run:` and `env:`, plus its `description`)
- Test: `tests/template/test_skills_lock.py` (`test_action_yml_wires_root_template_mode_and_the_cli_env` and new tests)

**Interfaces:**
- Consumes: the Task 1 CLI `lag --root <root>`, with exit codes 0/1/2.

- [ ] **Step 1: Write the failing tests**

```python
def test_action_runs_lag_after_the_template_check_only_in_template_mode() -> None:
    # still exactly one step; its run has `skills-lock.mjs" lag --root "$SKILLS_ROOT"`,
    # inside the template branch (after the check); env GH_TOKEN == "${{ github.token }}"

def test_action_reports_both_checks_and_fails_on_either(tmp_path) -> None:
    # Run the step's bash with GITHUB_ACTION_PATH pointing at a tmp dir holding a
    # fake skills-lock.mjs (`node` script that prints its argv and exits with
    # $FAKE_CHECK_RC for "check" and $FAKE_LAG_RC for "lag") and SKILLS_ROOT at a tmp
    # dir with scripts/init_template.py. Cases (check_rc, lag_rc) -> step rc:
    # (0,0)->0, (1,0)->1, (0,1)->1, (1,2)->1; lag ran in every case (both lines printed).
    # Without scripts/init_template.py: lag never runs.
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/template/test_skills_lock.py -k "action" -v`
Expected: FAIL (no `lag` in the run script).

- [ ] **Step 3: Change the step's `run:`**

Run `check` and record its status without stopping. In template mode, run `lag` too. Exit with the first non-zero status, so one CI run reports both checks. Add `GH_TOKEN: ${{ github.token }}` to `env`. Add one sentence to the action's `description` about the template's lag check.

- [ ] **Step 4: Run to verify they pass**

Run: `uv run pytest tests/template/test_skills_lock.py -v`
Expected: PASS

- [ ] **Step 5: Commit and push**

```bash
git add .github/actions/skills-drift/action.yml tests/template/test_skills_lock.py
git commit -m "skills drift: run the lag check in the template (#110)"
git push
```

### Task 3: `re-pin` job skeleton in `release.yml`: outputs, environment, template gate, token

**Files:**
- Modify: `.github/workflows/release.yml`: `release` job `outputs`, new job `re-pin`, header comment
- Test: `tests/template/test_release_workflows.py`. Change every `(job,) = workflow["jobs"].values()` for `release.yml` (in `test_release_requires_summary_and_publishes` and in `_drafter_step`) to `workflow["jobs"]["release"]`, and add the new tests.

**Interfaces:**
- Produces: `jobs.release.outputs.tag: ${{ steps.drafter.outputs.tag_name }}`.
- Produces: job `re-pin` (`name: re-pin skills`), step ids `template` (output `has_lock` = `true`/`false`), `secrets` (`has_app`, `has_pat`), `app`, `token` (output `value`). Task 4 adds its steps after `token` and gates them on `steps.template.outputs.has_lock == 'true'`.

- [ ] **Step 1: Write the failing tests**

```python
def test_release_job_exposes_the_published_tag() -> None:
    # jobs.release.outputs.tag == "${{ steps.drafter.outputs.tag_name }}"

def test_re_pin_job_wiring() -> None:
    # job = jobs["re-pin"]; name "re-pin skills"; needs == "release" (or ["release"]);
    # if == "github.ref == 'refs/heads/main'";
    # environment == {"name": "skills-update", "deployment": False};
    # permissions == {"contents": "read"};
    # first step actions/checkout@v7 with ref main, fetch-depth 0, fetch-tags true;
    # every step after `template` has an `if` containing "steps.template.outputs.has_lock == 'true'";
    # step `app` uses actions/create-github-app-token@v3 with permission-contents "write",
    # permission-pull-requests "write"; no `run:` in the job contains "${{".

def test_re_pin_template_gate(tmp_path) -> None:
    # run the `template` step's script with GITHUB_OUTPUT=tmp file, cwd = tmp repo:
    # with .github/template-skills-lock.json -> "has_lock=true"; without -> "has_lock=false" and
    # a notice naming the missing lock; exit 0 both ways.

def test_re_pin_secrets_reach_only_their_steps() -> None:
    # secrets.* appear only in env of steps `secrets`, `token` and in `with` of `app`;
    # never in job/workflow env.

@pytest.mark.parametrize(...)  # (app_id, key, pat) -> rc / outputs
def test_re_pin_secret_probe_and_token_choice(tmp_path, ...) -> None:
    # run `secrets` then `token` scripts: half an App -> rc 1; neither -> rc 1 and stdout
    # names "setup_skills_update_app.py", "already published" and "re-run";
    # App token wins over PAT; PAT alone works.
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/template/test_release_workflows.py -v`
Expected: the new tests FAIL. The existing tests still PASS after the helper change.

- [ ] **Step 3: Implement**

Add `outputs.tag` to job `release`. Add job `re-pin` with the wiring above. The steps mirror `.github/workflows/skills-update.yml`'s "Detect configured secrets", "Mint a GitHub App token" and "Choose the token". The detection step is renamed `template` and tests the lock file, not `scripts/init_template.py`. The no-secret message follows the Global Constraints. Extend the header comment: after publishing, the `re-pin skills` job opens the re-pin PR in the template, and does nothing in repos without `.github/template-skills-lock.json`.

- [ ] **Step 4: Run to verify they pass**

Run: `uv run pytest tests/template/test_release_workflows.py -v`
Expected: PASS

- [ ] **Step 5: Commit and push**

```bash
git add .github/workflows/release.yml tests/template/test_release_workflows.py
git commit -m "release.yml: re-pin job skeleton with the skills-update token (#110)"
git push
```

### Task 4: The re-pin job opens the PR, turns on auto-merge, closes superseded PRs

**Files:**
- Modify: `.github/workflows/release.yml`: new `re-pin` steps after `token`, all gated on `has_lock`
- Test: `tests/template/test_release_workflows.py`

**Interfaces:**
- Consumes: `needs.release.outputs.tag` and `steps.token.outputs.value` (Task 3).
- Produces: step `push-auth` (it swaps checkout's extraheader for the chosen token, the same script as the "Push with the token input" step of `.github/actions/skills-update/action.yml`), step `setup-node` (`actions/setup-node@v7`, node-version "22"), and step `open-pr` with env `TAG`, `GH_TOKEN` (the chosen token) and `BASE: main`. It writes the PR URL or the no-op reason to `$GITHUB_STEP_SUMMARY`.

- [ ] **Step 1: Write the failing tests**

Harness: a tmp bare repo as `origin`, plus a clone with `main` and `.github/template-skills-lock.json` committed and `origin/main` fetched. A fake `make` on `PATH` rewrites the lock's `ref` to `$TAG` when `FAKE_MAKE_CHANGES=1` and otherwise leaves it. A fake `gh` logs every argv line to `$GH_LOG` and answers:
- `release view --json tagName` with `$FAKE_LATEST`;
- `pr list --head …` with `$FAKE_OPEN_PR` (a number or empty);
- `pr list` for `release-pin-` heads with `$FAKE_OTHER_PINS` (JSON);
- `pr create` with `https://github.com/o/r/pull/42`;
- `pr merge` with exit `$FAKE_MERGE_RC`.

Run the `open-pr` step's script with `bash -euo pipefail` and cwd = the clone.

```python
def test_re_pin_opens_the_pr_and_turns_on_auto_merge(tmp_path): ...
    # TAG=v0.6.0, latest v0.6.0, lock changes, no open PR -> rc 0;
    # origin has branch release-pin-v0.6.0 whose lock has ref v0.6.0;
    # GH_LOG has "pr create" with "--base main", "--head release-pin-v0.6.0",
    # "Pin the template's skills to v0.6.0"; then "pr merge 42 --auto --squash";
    # commit author is github-actions[bot]
def test_re_pin_is_a_no_op_when_already_pinned(tmp_path): ...
    # FAKE_MAKE_CHANGES=0 -> rc 0; no "pr create"; stdout says already pinned to v0.6.0
def test_re_pin_converges_on_an_existing_pr(tmp_path): ...
    # FAKE_OPEN_PR=7 -> rc 0; no "pr create"; "pr merge 7 --auto --squash"
def test_re_pin_overwrites_a_leftover_branch(tmp_path): ...
    # origin already has release-pin-v0.6.0 at an unrelated commit, no PR -> rc 0, PR created,
    # origin branch now holds the new lock
def test_re_pin_fails_loudly_when_auto_merge_cannot_be_turned_on(tmp_path): ...
    # FAKE_MERGE_RC=1 -> rc 1; stdout has "gh pr merge 42 --auto --squash"
def test_re_pin_closes_superseded_re_pin_prs(tmp_path): ...
    # FAKE_OTHER_PINS=[{"number":5,"headRefName":"release-pin-v0.5.1","isCrossRepository":false},
    #  {"number":9,"headRefName":"release-pin-v0.5.1","isCrossRepository":true}]
    # -> "pr close 5" with "--delete-branch" and a comment naming #42 and v0.6.0;
    # no "pr close 9" (a fork's PR is not ours)
def test_re_pin_never_moves_the_pin_backwards(tmp_path): ...
    # TAG=v0.5.0, FAKE_LATEST=v0.6.0 -> rc 0, no push, no "pr create"; notice names both tags
def test_re_pin_steps_read_the_tag_only_through_env() -> None:
    # open-pr env TAG == "${{ needs.release.outputs.tag }}"; GH_TOKEN == "${{ steps.token.outputs.value }}"
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/template/test_release_workflows.py -k re_pin -v`
Expected: FAIL (there is no `open-pr` step yet).

- [ ] **Step 3: Implement the `open-pr` script**, in this order:
  1. If `gh release view --json tagName --jq .tagName` isn't `$TAG`, print a notice and exit 0.
  2. Set the git identity to `github-actions[bot]`, then run `git switch -C "release-pin-$TAG" "origin/$BASE"` and `make skills_lock TAG="$TAG"`.
  3. If `git diff --quiet -- .github/template-skills-lock.json` reports no change, print "already pinned", write the summary and exit 0.
  4. Look for an open same-repo PR from that head (the same `--jq` filter as `find_pr` in `.github/actions/skills-update/update-pr.sh`). If there is one, turn on its auto-merge and exit 0.
  5. Commit, then `git push --force origin "HEAD:refs/heads/release-pin-$TAG"`.
  6. Run `gh pr create`. Its body names the release and says the PR merges itself once the required checks pass. Take the number from the URL.
  7. Run `gh pr merge <n> --auto --squash`. If it fails, print `::error::` with that command and exit 1.
  8. Close the other open same-repo `release-pin-*` PRs, each with `--delete-branch` and a comment `Superseded by #<n> (<tag>).`
  9. Write the summary.

- [ ] **Step 4: Run to verify they pass**

Run: `uv run pytest tests/template/test_release_workflows.py -v`
Expected: PASS

- [ ] **Step 5: Commit and push**

```bash
git add .github/workflows/release.yml tests/template/test_release_workflows.py
git commit -m "release.yml: open the re-pin PR with auto-merge after each release (#110)"
git push
```

### Task 5: `release` skill Step 5 and the template's release notes follow the workflow

**Files:**
- Modify: `.agents/skills/release/SKILL.md` (Step 5's paragraph after `gh run watch`)
- Modify: `.agents/skill-config/release.md`: replace `## After Step 6: re-pin the skills` with `## After Step 6: follow the re-pin PR`, and update its red flags
- Test: `tests/template/test_release_workflows.py`. Replace `test_the_template_release_config_offers_the_re_pin_pr` and add a Step 5 test.

- [ ] **Step 1: Write the failing tests**

```python
def test_release_skill_judges_the_release_by_its_publish_job() -> None:
    step5 = _skill_text("release").split("## Step 5")[1].split("## Step 6")[0]
    assert 'select(.name == "publish release")' in step5
    assert "go on to Step 6" in step5
    assert "report the failure and stop" in step5  # publish job failed: unchanged

def test_the_template_release_config_follows_the_re_pin_pr() -> None:
    config = _RELEASE_CONFIG.read_text()
    section = config.split("## After Step 6: follow the re-pin PR", 1)[1]
    for needle in ["re-pin skills", "gh run view", "gh pr list --head release-pin-vX.Y.Z",
                   "gh pr checks", "gh pr view", "auto-merge", "already pinned",
                   "setup_skills_update_app.py", "gh run rerun",
                   "make skills_lock TAG=vX.Y.Z", "resolve-pr-concerns"]:
        assert needle in section, needle
    assert "AskUserQuestion" not in section  # no separate OK to open the fallback PR
    assert "one-off OK" in section           # the fallback PR: the user merges it
    assert "Merging the re-pin PR or turning on its auto-merge without the user's one-off OK." in config
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/template/test_release_workflows.py -k "publish_job or follows_the_re_pin" -v`
Expected: FAIL

- [ ] **Step 3: Edit the two files** following the spec's §3a and §3 (steps 1–5)
  - **Step 5 change:** `gh run watch --exit-status` fails when any job in the run fails. Read `gh run view <run-id> --json jobs --jq '.jobs[] | select(.name == "publish release") | .conclusion'`. If it isn't `success`, keep today's text ("report the failure and stop…"). If it succeeded and a later job failed, the release is out: report that job's failure by name and go on to Step 6.
  - **Keep out of SKILL.md:** `re-pin`, `make skills_lock` and `release-pin-v`, as the Global Constraints require.

- [ ] **Step 4: Run to verify they pass**

Run: `uv run pytest tests/template/test_release_workflows.py tests/template/test_skill_extension_points.py tests/template/test_validate_skill.py -v`
Expected: PASS

- [ ] **Step 5: Commit and push**

```bash
git add .agents/skills/release/SKILL.md .agents/skill-config/release.md tests/template/test_release_workflows.py
git commit -m "release: follow the workflow's re-pin PR; judge a release by its publish job (#110)"
git push
```

### Task 6: README: automatic re-pin, the template's secrets, the lag verdicts

**Files:**
- Modify: `README.md`, in "Cutting a release" ("**In this template**" paragraph) and "The drift check"
- Test: `tests/template/test_release_workflows.py`

- [ ] **Step 1: Write the failing test**

```python
def test_readme_covers_the_automatic_re_pin_and_its_secrets() -> None:
    readme = " ".join(_readme().split())
    release = readme.split("## Cutting a release", 1)[1].split("## Prerequisites")[0]
    for needle in ["re-pin skills", "release-pin-vX.Y.Z", "auto-merge",
                   "setup_skills_update_app.py --repo", "--no-lane",
                   "gh secret list --env skills-update",
                   ".deployment_branch_policy", "24 hours"]:
        assert needle in release, needle
    drift = readme.split("## The drift check", 1)[1].split("## Cutting a release")[0]
    for needle in ["LAG (warning):", "LAG:", "IN SYNC:", "24 hours"]:
        assert needle in drift, needle
```

- [ ] **Step 2: Run it to verify it fails**

Run: `uv run pytest tests/template/test_release_workflows.py -k automatic_re_pin -v`
Expected: FAIL

- [ ] **Step 3: Edit the README**
  - **"In this template":** rewrite the re-pin sentences. The `re-pin skills` job opens the PR and turns on auto-merge. `/release` follows it. Older re-pin PRs are closed.
  - **New paragraph or code block on the template's secrets:** run `python3 .agents/skills/upgrade-deps/scripts/setup_skills_update_app.py --repo <owner/name> --no-lane`, which first restricts `skills-update` to the default branch. Check that `gh api repos/<owner/name>/environments/skills-update --jq .deployment_branch_policy` isn't null and that `gh secret list --env skills-update --repo <owner/name>` lists the secrets. A PAT works with `--environment-only`. Until the secrets are set, the job fails after each release, and the release itself is unaffected.
  - **"The drift check":** the template's lag verdicts, with the 24-hour rule and the fact that it blocks every PR until a re-pin lands.
  - **Code blocks:** plain ASCII (`test_readme_new_code_blocks_are_plain_ascii`).

- [ ] **Step 4: Run to verify it passes**

Run: `uv run pytest tests/template/test_release_workflows.py tests/template/test_readme_workflow.py -v`
Expected: PASS

- [ ] **Step 5: Commit and push**

```bash
git add README.md tests/template/test_release_workflows.py
git commit -m "README: the automatic re-pin, the template's secrets, the lag check (#110)"
git push
```
