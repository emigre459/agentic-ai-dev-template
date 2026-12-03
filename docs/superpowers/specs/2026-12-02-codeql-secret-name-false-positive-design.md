# setup_skills_update_app: CodeQL secret-name false positives (#136) — design

**Size:** a small change. Short design, approved at the read-back on 2026-12-02.

## Intent

CodeQL's `py/clear-text-logging-sensitive-data` decides what's sensitive from
identifier names. `setup_skills_update_app.py` keeps the skills-update secrets'
*names* in identifiers that contain "secret" (and "key"), and prints messages built
from them, so CodeQL reports clear-text logging of secrets. Open alerts on `main`:
#12–#17 (#17 is the `Done:` loop; #12–#16 are #135's `--environment-only` prints).
No value is ever printed. Consumers vendor this script read-only, so the fix has to
land here, and the alerts must close because of the fix, not by dismissal.

## Goals

- Rename every name-holding identifier on a print flow (approach chosen at the read-back):

  | Before | After |
  |--------|-------|
  | `APP_CLIENT_ID_SECRET_NAME` | `CLIENT_ID_VAR` |
  | `APP_KEY_SECRET_NAME` | `APP_PEM_VAR` |
  | `PAT_SECRET_NAME` | `PAT_VAR` |
  | `SECRET_NAMES` | `SKILLS_UPDATE_VARS` |
  | `environment_secrets()` | `names_in_environment()` |
  | `leftover_secrets()` | `leftover_copies()` |
  | locals `key`, `key_cmd`, `key_step_shown` | `pem_phrase`, `pem_cmd`, `pem_step_shown` |

  A comment at the constants says they hold names, never values, and why the
  identifiers avoid "secret"/"key".
- The printed output doesn't change: tests pin the exact `Done:` lines of an App run
  and the `--environment-only` text.
- A guard test fails if a `*SECRET_NAME*` identifier comes back.

## Non-goals

- Identifiers that handle real values keep honest names (`AppCredentials.pem`,
  `set_secrets`, `org_secret_exists`): they never reach a print.
- Behavior, and what the script creates or checks.
- Installing the CodeQL CLI locally (a tool install): CodeQL on the PR is the proof.

## Approaches

1. **Rename to `*_VAR` (chosen).** Short, and the comment explains it.
2. `*_ENV_VAR_NAME` (the card's example): longer, and "env" clashes with the
   `skills-update` deployment environment.
3. Inline the names as literals in each message: no renames, but ~10 repeated strings.

## Verification

CodeQL runs on the PR. Every alert from #12 to #17 must show as fixed on the PR's
merge ref, and no new `py/clear-text-logging-sensitive-data` alert may appear.
