# Skills update: a read-only job token (#99) — design

**Size:** a small change. Short design.

## Intent

The nightly `skills update` job grants its `GITHUB_TOKEN` `contents: write` and
`pull-requests: write`, but since v0.2.0 nothing writes with that token: the push,
the PR and auto-merge all use the App or PAT token passed as the action's `token`
input. `actions/checkout` still stores the job token as a git credential, and the
third-party `npx skills` steps run before the action swaps it out, so that code
could write to the repo with more access than the job needs. Found by a consumer
repo's review (Gridium/gridium-agent#3174).

## What uses the job token today

Checked in `.github/actions/skills-update/` (`action.yml`, `update-pr.sh`) and the
workflow:

| Use | Token | Needs |
|-----|-------|-------|
| `actions/checkout` (full history) | job token | `contents: read` |
| `git fetch origin <base>` / `<branch>` (rebuild step) | job token (stored credential) | `contents: read` |
| `bump-pins.mjs`, `npx skills update` (read public sources) | job token (`GH_TOKEN`/`GITHUB_TOKEN`) | nothing in this repo beyond read |
| `git push` of the update branch | `inputs.token` (the action replaces the stored header first) | n/a |
| `gh pr list/create/edit/close/merge --auto` | `inputs.token` (`GH_TOKEN`) | n/a |
| `create-github-app-token` | the App's key | n/a |

Nothing needs the job token to write.

## Goals

- The job's `permissions:` becomes `contents: read` alone (unlisted scopes default
  to none). The App/PAT token keeps its own write access.
- The template's workflow test pins exactly `{contents: read}`.
- Comments that describe the job token (the workflow's secrets comment, the
  action's `token` input description and its `npx skills` comment) say it is
  read-only.
- The README tells consumers they get this by recopying `skills-update.yml` at
  the next tag. That is the same recopy #97 (environment secrets) already asks
  for, so the note sits with it and consumers recopy once for both.

## Non-goals

- The drift job (read-only already).
- `persist-credentials: false` on checkout: the rebuild step's `git fetch` uses
  the stored credential, which a private repo needs. With a read-only token, what
  the stored credential exposes is read access only.
- Changing which token any step gets (the existing token-split tests stay as they are).

## Approaches

1. **`contents: read` only (chosen).** Every job-token use is a read; the
   evidence table above shows it.
2. `permissions: {}` (no scopes). Breaks checkout and fetch on a private repo.
   Rejected.
3. Keep `pull-requests: write` "just in case". No step uses it; it is exactly the
   excess access the card removes. Rejected.

## Release

Patch-level on its own (no label). It ships in the next release with #97
(labeled `minor`), as epic #51 asks, so consumers recopy the workflow once.

## Left to the builder

Exact comment and README wording.
