# Skills-update environment secrets Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Put the skills-update App/PAT secrets in a `skills-update` deployment environment that only the default branch can use, so a run from any other branch can't mint the bot's token (#97).

**Architecture:** The workflow's job gains `environment: skills-update`. `setup_skills_update_app.py` creates that environment with a custom deployment-branch policy for the default branch, refuses when the default branch's workflow doesn't use it, stores secrets with `--env`, reports leftover repo- and org-level copies, and gains `--environment-only` for the PAT and migration paths. The README documents it.

**Tech Stack:** Python 3 stdlib (the script), `gh` CLI, GitHub Actions YAML, pytest with the existing fake `gh` on `GH_CMD`.

**Spec:** `docs/superpowers/specs/2026-12-01-skills-update-environment-secrets-design.md`

## Global Constraints

- Environment name: `skills-update` (constant `ENVIRONMENT`).
- Branch policy: PUT body `{"deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}`, plus one policy `{name: <default_branch>, type: "branch"}`. Never "protected branches only".
- Workflow: short form `environment: skills-update` on the job (default deployment mode).
- Secrets never in argv, output, errors or on disk. The key goes on `gh` stdin only (the existing no-leak tests must keep passing).
- Nothing is ever deleted automatically: leftovers become printed commands.
- Org-secret mode (`--org-secrets`, `--existing-app`) makes no environment calls and prints the branch-gap warning.
- Free-private fallback only when the env PUT fails on a private repo **and** its stderr matches `_NO_ENVIRONMENTS_RE`. Any other failure is a `SetupError`.
- The script stays stdlib-only, runs with `python3`, and is a vendored skill file. Keep it harness-agnostic, and don't import from other skills.
- Prose style: plain, short sentences (house style; see existing messages in the script).

## Review Focus

1. **Repo with existing repo-level secrets, upgraded workflow, reruns the script:** expect env secrets set, plus delete lines for the repo copies, with nothing deleted (Task 3 test `test_main_reports_repo_level_leftovers_without_deleting`).
2. **Org repo whose App secrets are shared org secrets, running `--environment-only`:** expect the "additional key, de-list this repo, never delete the shared key" steps, and no "delete the old key" line (Task 4 test `test_environment_only_shared_org_app_never_deletes_the_key`).
3. **Paid private repo where the env PUT fails with a 403 or 5xx:** expect an error, not a silent fallback (Task 2 test `test_ensure_environment_private_other_failure_raises`).
4. **Workflow on the default branch uses the mapping form (`environment:` then `name: skills-update`), or quotes the name:** expect it to be accepted (Task 2 test `test_workflow_uses_environment_accepts_forms`).
5. **Rerun on an already-correct environment:** expect no second policy POST (Task 2 test `test_ensure_environment_is_idempotent`).

---

### Task 1: Workflow runs in the `skills-update` environment

**Files:**
- Modify: `.github/workflows/skills-update.yml` (header comment lines 5-10, job block ~line 40, "Choose the token" error ~line 114)
- Test: `tests/template/test_skills_update.py`

**Interfaces:**
- Produces: the job key `environment: skills-update`, and the no-token error text containing `skills-update environment` and `--environment-only`.

- [ ] **Step 1: Write the failing tests** in `tests/template/test_skills_update.py`:

```python
def test_update_workflow_runs_in_the_skills_update_environment() -> None:
    (job,) = _workflow("skills-update.yml")["jobs"].values()
    assert job["environment"] == "skills-update"
    text = (_WORKFLOWS / "skills-update.yml").read_text()
    assert "default branch" in text  # the header says why
```

Extend `test_token_step_fails_with_neither_app_nor_pat` with:
`assert "skills-update environment" in shown` and `assert "--environment-only" in shown`.

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/template/test_skills_update.py -k "environment or neither" -q`
Expected: FAIL (`KeyError: 'environment'`, missing text).

- [ ] **Step 3: Edit the workflow.** Add `environment: skills-update` to the job. In the header comment, say the secrets are environment secrets of `skills-update`, which only the default branch may use, so a run from another branch mints no token. Make the no-token `::error::` say that no App or PAT secret is set in the skills-update environment (or at repo level), keep the existing setup command, and add: for a PAT, run the script with `--environment-only`, then `gh secret set SKILLS_UPDATE_TOKEN --env skills-update`.

- [ ] **Step 4: Run the whole file**

Run: `uv run pytest tests/template/test_skills_update.py -q`
Expected: PASS (including `test_update_workflow_survives_init_and_points_at_release` and the existing token-precedence test).

- [ ] **Step 5: Commit and push**

```bash
git add .github/workflows/skills-update.yml tests/template/test_skills_update.py
git commit -m "skills-update workflow: run in the default-branch-only environment (#97)"
git push
```

### Task 2: Environment primitives in the setup script

**Files:**
- Modify: `.agents/skills/upgrade-deps/scripts/setup_skills_update_app.py` (constants ~line 60, `Preflight` + `_preflight` ~line 640-728, new functions next to `org_secret_exists`)
- Test: `tests/template/test_setup_skills_update_app.py` (fake `gh` + new tests)

**Interfaces:**
- Produces:
  - `ENVIRONMENT = "skills-update"`; `_NO_ENVIRONMENTS_RE: re.Pattern[str]` (start with `re.compile(r"\(HTTP 404\)|not available", re.IGNORECASE)`; the live check pins it).
  - `Preflight` gains `default_branch: str` and `private: bool` (read in the same `gh api repos/<repo> --jq` call).
  - `workflow_uses_environment(repo: str, default_branch: str) -> bool`: GET `repos/<repo>/contents/.github/workflows/skills-update.yml?ref=<branch>` with `--jq .content`, base64-decode, and regex for the job's `environment: skills-update`. Accept the string form (bare, `"…"` or `'…'`) and the mapping form whose `name:` is `skills-update`. A 404 returns False. Other failures raise `SetupError`.
  - `ensure_environment(repo: str, default_branch: str, private: bool) -> bool`: `gh api -X PUT repos/<repo>/environments/skills-update --input -` with the Global-Constraints body on stdin. Then GET `repos/<repo>/environments/skills-update/deployment-branch-policies` (raw JSON `{"branch_policies": [{"id", "name", "type"}]}`). POST `-f name=<branch> -f type=branch` if the default branch's policy is missing. Raise `SetupError` naming each other policy, with `gh api -X DELETE repos/<repo>/environments/skills-update/deployment-branch-policies/<id>`. Returns False only for a private repo whose PUT stderr matches `_NO_ENVIRONMENTS_RE`.
  - `leftover_secrets(repo: str, org_owned: bool) -> tuple[list[str], list[str]]`: (repo-level, org-level) names among the three secret names. It uses `gh api --paginate repos/<repo>/actions/secrets --jq '.secrets[].name'`, and, when `org_owned`, `repos/<repo>/actions/organization-secrets` the same way.

- [ ] **Step 1: Extend the fake `gh`** (before its generic `repos/` preflight branch) so it answers these endpoints from new config knobs. Defaults give the happy path, so existing `main()` tests keep passing:
  - `default_branch="main"` and `private=False`, both added to the preflight JSON;
  - `workflow`, defaulting to a job with `    environment: skills-update`, served base64 for `contents/`; `workflow_missing=True` returns 404;
  - `env_put_error=None`, a stderr string that makes the PUT exit 1;
  - `policies=[]` for the policies GET; POST and DELETE succeed;
  - `repo_secrets=[]` and `org_visible_secrets=[]`, printed one name per line.

- [ ] **Step 2: Write the failing tests:**

```python
def test_ensure_environment_creates_it_with_a_default_branch_policy(gh): ...
    # ensure_environment("owner/repo", "main", False) is True
    # PUT argv == ["api","-X","PUT","repos/owner/repo/environments/skills-update","--input","-"]
    # json.loads(put stdin) == {"deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}}
    # a POST to .../deployment-branch-policies with "name=main" and "type=branch"
def test_ensure_environment_is_idempotent(gh): ...
    # policies=[{"id":1,"name":"main","type":"branch"}] → no POST call
def test_ensure_environment_refuses_an_extra_policy(gh): ...
    # policies=[main, {"id":7,"name":"release/*","type":"branch"}] → SetupError mentioning "release/*" and ".../deployment-branch-policies/7"
def test_ensure_environment_public_failure_raises(gh): ...
    # env_put_error="gh: Not Found (HTTP 404)", private=False → SetupError
def test_ensure_environment_private_plan_limit_falls_back(gh): ...
    # env_put_error="gh: Not Found (HTTP 404)", private=True → returns False, no policy calls
def test_ensure_environment_private_other_failure_raises(gh): ...
    # env_put_error="gh: Forbidden (HTTP 403)", private=True → SetupError
@pytest.mark.parametrize("snippet", [
    "    environment: skills-update\n",
    '    environment: "skills-update"\n',
    "    environment:\n      name: skills-update\n",
])
def test_workflow_uses_environment_accepts_forms(gh, snippet): ...  # True
def test_workflow_uses_environment_false_without_it_or_on_404(gh): ...
    # workflow without the line → False; workflow_missing=True → False
    # contents argv ends with "?ref=main"
def test_leftover_secrets_splits_repo_and_org(gh): ...
    # repo_secrets=["SKILLS_UPDATE_TOKEN","OTHER"], org_visible_secrets=["SKILLS_UPDATE_APP_PRIVATE_KEY"]
    # leftover_secrets("acme/repo", True) == (["SKILLS_UPDATE_TOKEN"], ["SKILLS_UPDATE_APP_PRIVATE_KEY"])
    # leftover_secrets("owner/repo", False) makes no organization-secrets call
```

Write each with real assertions on `gh.calls()` as the comments describe.

- [ ] **Step 3: Run them to verify they fail**

Run: `uv run pytest tests/template/test_setup_skills_update_app.py -k "environment or leftover" -q`
Expected: FAIL (`AttributeError: ... has no attribute 'ensure_environment'`).

- [ ] **Step 4: Implement** the Interfaces above in the script, numpy-style docstrings like its neighbors.

- [ ] **Step 5: Run the whole file**

Run: `uv run pytest tests/template/test_setup_skills_update_app.py -q`
Expected: PASS (existing tests unaffected).

- [ ] **Step 6: Commit and push**

```bash
git add .agents/skills/upgrade-deps/scripts/setup_skills_update_app.py tests/template/test_setup_skills_update_app.py
git commit -m "setup_skills_update_app: create the default-branch-only environment (#97)"
git push
```

### Task 3: Wire the environment into the App setup flow

**Files:**
- Modify: `.agents/skills/upgrade-deps/scripts/setup_skills_update_app.py` (`set_secrets`, `_recovery`, `_run`, module docstring)
- Test: `tests/template/test_setup_skills_update_app.py`

**Interfaces:**
- Consumes: `ENVIRONMENT`, `ensure_environment`, `workflow_uses_environment`, `leftover_secrets`, `Preflight.default_branch/.private` (Task 2).
- Produces:
  - `set_secrets(repo: str, creds: AppCredentials, org_secrets_org: str | None, environment: str | None = None) -> None`. With `environment`, the scope is `["--env", environment, "--repo", repo]`.
  - `_move_steps(repo: str, repo_id: int, org: str | None, repo_left: list[str], org_left: list[str]) -> list[str]`: the "Next:" lines. For each repo leftover: `gh secret delete <NAME> --repo <repo>`. For each org leftover: `gh api -X DELETE orgs/<org>/actions/secrets/<NAME>/repositories/<repo_id>` (take this repo off it), and "never delete the org secret or the App's old key: other repos use them". Each line says that until it's done, a workflow on any branch can still read the secret. Task 4 reuses it.

Run order in `_run` (normal App run, no org flags): preflight → `ensure_environment` → if True, `workflow_uses_environment`, which refuses when False → `_create_app` → `set_secrets(..., environment=ENVIRONMENT if env_ok else None)` → install → lane → leftovers (only if `env_ok`). `ensure_environment` runs before the workflow check so the Free-private fallback skips that check. A refusal there leaves an empty, default-branch-only environment, which is harmless. This refines the spec's "nothing has changed yet".

Refusal text when the workflow lacks the line: name `.github/workflows/skills-update.yml` on `<default_branch>`, show the line `    environment: skills-update` under the `skills-update` job, and say to merge that first, then rerun.

- [ ] **Step 1: Write the failing tests:**

```python
def test_main_create_flow_sets_environment_secrets(gh, tmp_path, monkeypatch, capsys): ...
    # as test_main_create_flow_end_to_end; every `secret set` argv contains
    # ["--env", "skills-update", "--repo", "owner/repo"]; the PUT to environments/ comes
    # before the /app-manifests/ conversion call; out says "skills-update environment"
def test_main_refuses_when_the_workflow_lacks_the_environment(gh, ...): ...
    # workflow without the line → main(...) == 1, err has "environment: skills-update" and "merge"
    # no /app-manifests/ call, no `secret set`
def test_main_private_free_plan_falls_back_to_repo_secrets(gh, ...): ...
    # private=True, env_put_error="gh: Not Found (HTTP 404)", workflow_missing=True → exit 0
    # secret set argv has "--repo" and no "--env"; out names the gap ("any branch") and "Pro, Team or Enterprise"
def test_main_reports_repo_level_leftovers_without_deleting(gh, ...): ...
    # repo_secrets=["SKILLS_UPDATE_APP_CLIENT_ID","SKILLS_UPDATE_TOKEN"] → out has
    # "gh secret delete SKILLS_UPDATE_APP_CLIENT_ID --repo owner/repo" and the TOKEN line;
    # no call argv contains "delete"
def test_main_org_secrets_mode_skips_the_environment_and_warns(gh, ...): ...
    # --org acme --org-secrets → no environments/ or contents/ call; out says org secrets
    # can't be limited to a branch
def test_main_existing_app_warns_of_the_gap(gh, ...): ...  # same assertion for --existing-app
```

Also update `test_main_secret_failure_explains_recovery_without_the_key`: its recovery text now has `--env skills-update --repo owner/repo`.

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/template/test_setup_skills_update_app.py -k "main_" -q`
Expected: the new tests FAIL; the old ones still pass.

- [ ] **Step 3: Implement** `set_secrets(environment=…)`, `_move_steps`, the `_run` order above, the environment scope in `_recovery`, Done/Next lines (environment mode: "Set … in the skills-update environment of <repo> (default branch <b> only)"; fallback and org-mode gap lines per the spec), and module-docstring step 5 plus the org-gap note.

- [ ] **Step 4: Run the whole file**

Run: `uv run pytest tests/template/test_setup_skills_update_app.py -q`
Expected: PASS, including every no-leak test.

- [ ] **Step 5: Commit and push**

```bash
git add .agents/skills/upgrade-deps/scripts/setup_skills_update_app.py tests/template/test_setup_skills_update_app.py
git commit -m "setup_skills_update_app: store App secrets in the environment, report leftovers (#97)"
git push
```

### Task 4: `--environment-only` for the PAT and migration paths

**Files:**
- Modify: `.agents/skills/upgrade-deps/scripts/setup_skills_update_app.py` (`_parser`, `_validate`, `_run` early branch)
- Test: `tests/template/test_setup_skills_update_app.py`

**Interfaces:**
- Consumes: Task 2's functions; `_move_steps` (Task 3).
- Produces: the CLI flag `--environment-only`.

Flow: preflight (`want_root=False`) → `ensure_environment` → on False print the fallback message and return (exit 0) → `workflow_uses_environment`, refusing as in Task 3 → `leftover_secrets` → print:
- PAT: `gh secret set SKILLS_UPDATE_TOKEN --env skills-update --repo <repo>` (it prompts);
- App: copy the Client ID from the App's settings page,
  `gh secret set SKILLS_UPDATE_APP_CLIENT_ID --env skills-update --repo <repo> --body <client-id>`,
  generate a new private key there,
  `gh secret set SKILLS_UPDATE_APP_PRIVATE_KEY --env skills-update --repo <repo> < the-key.pem`,
  then delete the downloaded file. The "delete the old key on the App's page" line appears **only** when there's a repo-level leftover and no org-level one. With an org leftover the wording is "generate an **additional** key", plus "never delete the App's old key or the org secret".
- then `_move_steps(...)`.

No App creation, no install prompt, no lane file.

- [ ] **Step 1: Write the failing tests:**

```python
def test_environment_only_creates_the_environment_and_prints_steps(gh, monkeypatch, capsys): ...
    # main(["--repo","owner/repo","--environment-only"]) == 0; a PUT to environments/;
    # no /app-manifests/ call, no `secret set`; out has
    # "gh secret set SKILLS_UPDATE_TOKEN --env skills-update --repo owner/repo"
    # and "gh secret set SKILLS_UPDATE_APP_PRIVATE_KEY --env skills-update --repo owner/repo"
def test_environment_only_shared_org_app_never_deletes_the_key(gh, monkeypatch, capsys): ...
    # repo acme/repo, org_visible_secrets=ORG_SECRETS → out has "additional" and
    # "orgs/acme/actions/secrets/SKILLS_UPDATE_APP_PRIVATE_KEY/repositories/777";
    # out has no "delete the old key"
def test_environment_only_repo_leftover_says_delete_old_key(gh, monkeypatch, capsys): ...
@pytest.mark.parametrize("extra", [["--org-secrets", "--org", "acme"], ["--existing-app", "x", "--org", "acme"]])
def test_environment_only_refuses_org_flags(extra, capsys): ...  # SystemExit 2 (argparse)
def test_environment_only_private_free_plan_says_so(gh, monkeypatch, capsys): ...  # exit 0, gap text
def test_environment_only_refuses_without_the_workflow_line(gh, monkeypatch, capsys): ...  # exit 1
```

- [ ] **Step 2: Verify they fail:** `uv run pytest tests/template/test_setup_skills_update_app.py -k environment_only -q`. Expected: FAIL (unrecognized argument).

- [ ] **Step 3: Implement** the flag (help: "only create the skills-update environment and print how to set or move the secrets; no App"), the `_validate` refusals, and the flow above.

- [ ] **Step 4: Run the whole file:** `uv run pytest tests/template/test_setup_skills_update_app.py -q`. Expected: PASS.

- [ ] **Step 5: Commit and push** (`setup_skills_update_app: --environment-only for PATs and moving secrets (#97)`).

### Task 5: Docs

**Files:**
- Modify: `README.md` (init Q7 PAT path ~lines 100-125; the lane section ~315-345; "Staying up to date" secrets table and paragraph ~475-500; new subsection after it; "Adopting the kit" ~528-532)
- Modify: `.agents/skills/upgrade-deps/SKILL.md` (line 41)
- Test: `tests/template/test_release_workflows.py` (`test_readme_covers_install_pin_update_telemetry_release`)

- [ ] **Step 1: Write the failing test.** Add needles to the README test: `"environment: skills-update"`, `"--environment-only"`, `"gh secret set SKILLS_UPDATE_TOKEN --env skills-update"`, `"Moving repo-level secrets into the environment"`.

- [ ] **Step 2: Verify it fails:** `uv run pytest tests/template/test_release_workflows.py -k readme_covers -q`. Expected: FAIL.

- [ ] **Step 3: Write the README changes** per the spec's README section:
  - the secrets are environment secrets of `skills-update`, default branch only, with the one-sentence why;
  - the PAT row and init Q7 PAT path: `--environment-only`, then `gh secret set SKILLS_UPDATE_TOKEN --env skills-update --repo …`, with the older-script fallback sentence (no `--environment-only` → repo-level as before, rerun after the next skills update);
  - `--org-secrets` / `--existing-app` leave the branch gap open;
  - Free private repos fall back with the gap open;
  - the new subsection "Moving repo-level secrets into the environment": add `environment: skills-update` to the workflow's job and merge it, run `--environment-only`, follow its printed steps;
  - "Adopting the kit": the copied workflow already has the line;
  - the lane section gets the one sentence on minting only on the default branch.

  In SKILL.md line 41, mention the environment, and `--environment-only` for moving existing secrets.

- [ ] **Step 4: Verify:** `uv run pytest tests/template/test_release_workflows.py -q`. Expected: PASS.

- [ ] **Step 5: Commit and push** (`Document the skills-update environment and moving secrets (#97)`).
