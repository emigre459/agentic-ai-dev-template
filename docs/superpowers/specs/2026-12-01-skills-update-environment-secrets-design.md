# Skills-update secrets: limit the bot's token to the default branch (#97)

## Intent

Since #93, `review-gate`'s skills-update lane trusts whoever **pushed** the update
PR's head. The App and PAT secrets that mint the bot's token
(`SKILLS_UPDATE_APP_CLIENT_ID` + `SKILLS_UPDATE_APP_PRIVATE_KEY`, or
`SKILLS_UPDATE_TOKEN`) are repo secrets, so anyone with write access can run a
modified `skills-update.yml` from their own branch (`workflow_dispatch`), mint the
bot's token, and push as the bot. That puts an arbitrary PR back in the lane, which
merges with no review.

The fix: the secrets live in a deployment environment, `skills-update`, whose
deployment branch policy allows only the repo's default branch. A job on any other
branch either is refused by the environment, or drops the `environment:` line and
sees no secret. Either way it gets no token and fails loudly.

Parent epic #51 (Hardening). Follows #93. Release bump: **minor** (consumers move
their secrets).

## Goals

- `skills-update.yml`'s job runs in the `skills-update` environment.
- `setup_skills_update_app.py` creates that environment with a default-branch-only
  policy, and stores the App's secrets in it.
- The PAT path (README) stores `SKILLS_UPDATE_TOKEN` in the environment too.
- A repo that already has repo-level (or org-level) copies is told exactly how to
  move them, and that the gap stays open until it does.
- Tests cover the workflow's `environment:` and the script's secret scope.

## Non-goals

- A dedicated GitHub App for `review-gate` itself (the documented insider gap in
  `review-gate.yml`'s threat-model comment). Out of scope per the card.
- Deleting anyone's existing secrets automatically.
- Branch-limiting org secrets. GitHub can't do it (see Constraints).

## Anti-goals

- Breaking the nightly update for a repo that upgrades its workflow but hasn't
  migrated yet. It must keep working on its repo-level secrets until the owner
  moves them.
- A setup run that reports success while the gap is still open (leftover repo or
  org copies, org-secret mode, a plan without environments). Each says so plainly.
- Making the user click Create on GitHub before learning that the environment
  can't be made.

## Constraints (verified in GitHub's docs, 2026-11-18)

- **Secret precedence:** environment > repository > organization. A job that
  references the environment reads the environment's copy first. A job that
  doesn't reference it still reads any repo or org copy. So leftovers keep the gap
  open.
- **Org secrets can't be limited to a branch.** Any job, in any environment or
  none, can read an org secret visible to its repo.
- **Plans:** environments, environment secrets and deployment branch policies work
  in public repos on every plan. Private repos need Pro, Team or Enterprise. On
  GitHub Free, a private repo can't configure environments.
- **"Protected branches only"** lets every branch deploy when the repo has no
  classic branch-protection rule, so it isn't used. A **custom policy** names the
  default branch.
- Referencing an environment that doesn't exist makes GitHub create it with no
  protection. An un-migrated repo therefore keeps working, unprotected.
- By default a job with `environment:` creates a deployment record on each run.
  `deployment: false` skips that, but the docs don't say whether branch policies
  still apply in that mode (they say reviewers and wait timers do).
- Secret values can't be read back. "Moving" a secret means setting it again in
  the environment, then deleting the old copy. The setup script never keeps the
  App's private key, so moving an App means generating a new key on the App's
  settings page.

## Approaches

1. **The script owns the environment and gains `--environment-only` (chosen).** A
   normal run creates the environment and its policy before the App, then sets the
   App's secrets with `--env`. `--environment-only` does the environment part,
   reports leftover copies, and prints the exact `gh secret set --env …` /
   `gh secret delete …` lines. The README's PAT path and the migration section
   both become "run this, then set your secret". One tested code path.
2. **The script handles only the App; the README carries raw `gh api` calls** for
   the PAT and migration paths. Less code, but untested copy-paste JSON in the
   README, and only App users get the leftover check.
3. **`apply_repo_settings.py` also creates the environment** for template repos.
   Repos that adopt the kit without the template never run it, so the script still
   needs the logic. Two owners for one setting.

Chosen at the approaches step: **1**, so there's one tested place and every path
gets the leftover warning.

## Decisions made at read-back (the user's)

- Environment name `skills-update`. Custom deployment-branch policy naming the
  repo's default branch.
- `--org-secrets` / `--existing-app` stay as an opt-in. The script and README say
  plainly that org secrets leave the branch gap open. (`--existing-app` can't move
  to environment secrets anyway: there's no key on disk to copy into each repo.)
- GitHub Free private repos: the script detects that the environment can't be
  made, falls back to repo-level secrets as today, and warns that the gap stays
  open on that plan.
- The workflow keeps the **default** deployment mode, which the docs say enforces
  the branch policy. The live kit also tests `deployment: false` from a feature
  branch. Switch to it only if that run is refused.
- Migration: the script prints the move steps. The README gets a short "Moving
  repo-level secrets" section.

## Design

### Workflow (`.github/workflows/skills-update.yml`)

- Job `skills-update` gets `environment: skills-update` (the short string form,
  default deployment mode).
- The header comment says the secrets live in the `skills-update` environment,
  limited to the default branch, and why (a run from another branch mints no
  token).
- The "Choose the token" no-token error names the environment: no App or PAT
  secret in the `skills-update` environment (or at repo level). It keeps naming
  the setup command, and adds `--environment-only` for a PAT.
- No other step changes. The template repo still skips the work. Known cost: the
  template's own nightly run now creates a deployment record, and GitHub
  auto-creates an unprotected `skills-update` environment in the template on its
  first run (no secrets live there, so nothing is exposed).

### Setup script (`.agents/skills/upgrade-deps/scripts/setup_skills_update_app.py`)

New constant `ENVIRONMENT = "skills-update"`.

**Preflight** additionally reads the repo's `default_branch` and `private`
(same `gh api repos/<repo>` call, wider `--jq`).

**`ensure_environment(repo, default_branch, private) -> bool`.** Returns True when
the environment is in place with the right policy, and False when the plan can't
have one (the fallback).
1. `gh api -X PUT repos/<repo>/environments/skills-update --input -` with
   `{"deployment_branch_policy": {"protected_branches": false,
   "custom_branch_policies": true}}` on stdin.
   - Fails on a **private** repo **with the plan-limit error** → return False. The
     caller prints the fallback warning, which includes `gh`'s error text. The
     error is matched by one module constant, `_NO_ENVIRONMENTS_RE` (the user's
     call, after the builder check): the build starts from the best-known guess,
     and the required Free-private live check (below) sets it to the text GitHub
     actually returns, before merge.
   - Fails any other way, on a private repo too (a permission error, a 5xx) →
     `SetupError`. A paid repo never silently falls back.
   - Fails on a **public** repo → `SetupError` (a real failure, not a plan limit).
2. `gh api repos/<repo>/environments/skills-update/deployment-branch-policies`
   lists the policies.
   - No `{name: <default_branch>, type: "branch"}` → POST it.
   - **Any other policy present → `SetupError`** naming each one, with the
     `gh api -X DELETE …/deployment-branch-policies/<id>` command to remove it.
     Fails closed: an extra pattern would widen who can mint the token.
3. Idempotent: a rerun on a correct environment changes nothing.

**Workflow check `workflow_uses_environment(repo, default_branch) -> bool`
(builder's call, settled from the anti-goal).** A skills update never touches a
consumer's `skills-update.yml`: `make init` and "Adopting the kit" copy it once, and
`bump-pins.mjs` doesn't rewrite workflows. An existing repo therefore gets this
script while its workflow still has no `environment:` line, and secrets stored
only in the environment would break its nightly run. So before touching the
environment:
- read `.github/workflows/skills-update.yml` on the default branch
  (`gh api repos/<repo>/contents/.github/workflows/skills-update.yml?ref=<default>`,
  base64 content);
- look for the job's `environment: skills-update` (the string form, or a mapping
  whose `name` is `skills-update`; a regex on the text is enough, no YAML parser);
- if the line is missing (or the file 404s), **refuse** with the exact line to add
  under the `skills-update` job, and say to merge that first, then rerun. (Built as a
  small block-structure reader scoped to `jobs.skills-update`, not a whole-file
  regex: a match in another job or a `run:` block doesn't count.)
The check is skipped in org-secret mode (no environment) and in the Free-private
fallback (repo secrets work either way).

**Run order (normal App run, not org-secret mode):** preflight →
`ensure_environment` → workflow check → create App (clicks) → `set_secrets` →
install → lane file. Both come before the clicks, so a failure costs nothing on
GitHub. (Amended at build time: the environment comes first because the
Free-private fallback needs its result to skip the workflow check. A refusal can
therefore leave an empty, default-branch-only environment behind, which is
harmless.)

**`set_secrets` scope:** environment mode uses
`["--env", "skills-update", "--repo", repo]`. Fallback mode uses `["--repo", repo]`
(today's). Org-secret mode is unchanged. The key still goes on stdin only.

**Leftover check `leftover_secrets(repo, owner_type) -> list[str]`** (environment
mode only, after the secrets are set, and in `--environment-only`):
- Repo level: `gh api repos/<repo>/actions/secrets --paginate --jq
  '.secrets[].name'`, filtered to the three names.
- Org level (org-owned repos only):
  `gh api repos/<repo>/actions/organization-secrets --paginate --jq
  '.secrets[].name'`, filtered to the three names.
- Each hit becomes a **Next:** line. A repo hit gives
  `gh secret delete <NAME> --repo <repo>`. An org hit says to drop this repo from
  the org secret's selected repositories, or delete the org secret if no other repo
  uses it. Both say that until then a workflow on any branch can still read it.
  Nothing is deleted automatically.

**`--environment-only`:** preflight (no lane root) → `ensure_environment` →
leftover check → print:
- for a PAT: `gh secret set SKILLS_UPDATE_TOKEN --env skills-update --repo <repo>`
  (it prompts; never put the token in argv);
- for an App already created: copy the Client ID from the App's settings page,
  `gh secret set SKILLS_UPDATE_APP_CLIENT_ID --env skills-update --repo <repo>
  --body <client-id>`, generate a new private key there,
  `gh secret set SKILLS_UPDATE_APP_PRIVATE_KEY --env skills-update --repo <repo> <
  key.pem`, delete the downloaded key, and delete the old key on the App's page;
- then the leftover delete lines.

**Shared org App (builder's call).** When the leftover check finds the App secrets
at **org** level, the App is probably shared with other repos (`--existing-app`).
The App steps then change: generate an **additional** key (an App can hold several),
set it in this repo's environment, and take this repo off each org secret's selected
repositories (`gh api -X DELETE
orgs/<org>/actions/secrets/<NAME>/repositories/<repo_id>`). **Never** delete the old
key or the org secret: other repos still use them. Only a repo-level leftover gets
the "delete the old key" line.

`--environment-only` runs the same workflow check first (above).

On the Free-private fallback it says environments aren't available on this plan,
that repo-level secrets stay as they are, and that the gap stays open. It exits 0.
`--environment-only` is refused together with `--org-secrets` or `--existing-app`
(argparse error).

**Org-secret mode** (`--org-secrets`, `--existing-app`): no environment. The Done
summary gains a line: org secrets can't be limited to a branch, so a workflow on
any branch can mint the bot's token. For a per-repo App in the
`skills-update` environment, run without these flags.

**Fallback mode summary:** a line saying the secrets are repo-level because the
plan has no environments for private repos, so the gap stays open, and that Pro,
Team or Enterprise (or a public repo) closes it.

**Recovery message (`_recovery`):** uses the same scope the run used
(`--env skills-update --repo <repo>` in environment mode).

**Docstring:** step 5 becomes "create the `skills-update` environment (default
branch only) and store the client id and key in it". It mentions
`--environment-only` and the org-secret gap.

### README

- **"Staying up to date":** the secrets are **environment secrets** in
  `skills-update`, limited to the default branch, with one sentence on why. The PAT
  row says: run the script with `--environment-only`, then
  `gh secret set SKILLS_UPDATE_TOKEN --env skills-update --repo <owner/name>`. The
  org-secrets sentence notes the gap. A sentence covers Free private repos.
- **New subsection "Moving repo-level secrets into the environment":** run
  `--environment-only`, which prints the exact steps. Summarize them: re-set each
  secret with `--env`; for an App, generate a new key; then delete the repo-level
  copies. Until then the nightly run works, but the gap is open.
- **Init interview, question 7, PAT path:** the same two commands. If the installed
  script has no `--environment-only` (skills older than the release that ships
  this), set the secret at repo level as before, and run `--environment-only` after
  the next skills update. The same fallback applies to "Adopting the kit".
- **Lane section (`.github/skills-update-lane.json`):** one sentence. The bot's
  token can be minted only on the default branch (the `skills-update` environment),
  which is what makes "pushed by the bot" mean something.

### Other docs

- `upgrade-deps/SKILL.md` line on the no-token failure: mention the environment and
  `--environment-only` for moving existing secrets.

## Tests

- `tests/template/test_skills_update.py`: the job's `environment` is
  `skills-update`. The no-token error text names the environment. Existing secret
  wiring tests keep passing.
- `tests/template/test_setup_skills_update_app.py`. The fake `gh` learns the
  environment, policy, secret-list and organization-secrets endpoints, with config
  knobs for: env PUT fails, existing policies, repo-level and org-level secret names,
  `private`, `default_branch`. Cases:
  - the environment is PUT with the custom-policy body, and the default-branch
    policy is POSTed (and not re-POSTed when already present);
  - an extra policy → refused before any App creation call;
  - env PUT fails on a public repo → error, no App creation call;
  - env PUT fails on a private repo → repo-level `secret set`, and a warning that
    names the gap;
  - App secrets are set with `--env skills-update --repo <repo>`, the key on stdin
    only (the existing no-leak checks still pass);
  - leftover repo-level and org-level names → Next lines with the delete commands,
    and no delete call is made;
  - `--org-secrets` / `--existing-app` → no environment calls, and a gap warning
    in the summary;
  - `--environment-only` → no App creation, no lane file, prints the PAT and App
    steps; refused together with `--org-secrets` / `--existing-app`;
  - recovery text uses the environment scope.
- `tests/template/test_release_workflows.py`: README assertions on
  `gh secret set SKILLS_UPDATE_TOKEN` update to the `--env skills-update` form.

## Live verification (the kit, Step 7b)

Done in a scratch public repo by the user:
- `--environment-only` creates the environment with a `main`-only policy (check it
  in Settings → Environments);
- a dispatch from `main` mints the token and opens or refreshes the update PR;
- a dispatch from a feature branch with the workflow unchanged is refused by the
  environment before any step runs;
- a dispatch from a feature branch whose workflow drops `environment:` fails with
  the no-token error;
- a dispatch from a feature branch with `deployment: false` (the decision input for
  switching modes);
- **required before merge** (the user's call): on a **private repo of a GitHub
  Free account**, record what the environment PUT returns (sets
  `_NO_ENVIRONMENTS_RE`), and dispatch the new workflow with a repo-level secret
  to show that a job with `environment: skills-update` still runs there and reads
  the repo-level secret. If it doesn't run, stop and rethink the workflow's shape
  before merging. The unconditional `environment:` line would otherwise break
  every Free private consumer.

## Left to the builder

- Exact wording of messages and README prose (house style: plain, short).
- How the fake `gh` is extended, as long as existing tests keep their meaning.
- Whether `ensure_environment` sends one call or two for the PUT and the policy
  list.

## Amendment — 2026-12-01 (live kit Check E)

Check E dispatched from a non-default branch with `deployment: false`. GitHub refused it with the same annotation as Check C (`Branch "attacker" is not allowed to deploy to skills-update due to environment protection rules.`), and recorded no deployment for that run. Per the read-back decision ("switch to it only if that run is refused"), the workflow's job now uses:

```yaml
environment:
  name: skills-update
  deployment: false
```

The setup script's refusal suggests that block. Its workflow check still accepts the short form too, which works with deployment records. The kit's Check E now checks that the short form is refused the same way.

## Amendment — 2026-12-01 (live kit Check G: no Free-private fallback)

Check G ran on a private repo of a **GitHub Free** personal account (`emigre459`, confirmed under Settings → Billing). Contrary to GitHub's docs:
- the environment PUT succeeded;
- the default-branch rule was added;
- `gh secret set --env` worked;
- the job ran on `main`;
- an `attacker` branch was refused with the Check C annotation.

The Free-private fallback (repo-level secrets on a guessed plan-limit error) was therefore never triggered, and its error match was a guess. The user chose to **remove it and fail closed**: if GitHub refuses to create the environment, the script stops with GitHub's error and never puts the secrets at repo level. This replaces the read-back decision "GitHub Free private repos fall back to repo secrets with a warning". `Preflight.private`, `EnvironmentsUnavailable` and `_NO_ENVIRONMENTS_RE` are gone, and the README drops the Free-private claim. A Free *org* was not tested; if one refuses, the error says so.
