# Keep Dependabot's semver labels from picking the release bump (#126)

## Why

release-drafter picks the release version from `major` / `minor` / `patch` labels on
merged PRs. Dependabot labeled its own PR #104 (`@testing-library/jest-dom` 7→8)
`major`, which drafted v1.0.0 for what was a minor release. A dependency's major is
not a major for this template's users: our version describes the skills, Make
targets, `make init` and config contracts, not the size of a dependency's jump.

## Cause (recorded for the PR)

Dependabot applies the label itself. `dependabot-core`'s
`common/lib/dependabot/pull_request_creator/labeler.rb`:

```ruby
def label_update_type?
  # If a `skip-release` label exists then this repo is likely to be using
  # an auto-releasing service (like auto). We don't want to hijack that
  # service's labels.
  return false if labels.map(&:downcase).include?("skip-release")
  (%w(major minor patch) - labels.map(&:downcase)).empty?
end
```

When the repo has all three of `major`, `minor`, `patch`, every Dependabot PR gets the
label matching the dependency's own semver jump, whatever `labels:` lists
`dependabot.yml` sets. The three labels arrived with #61 (2026-11-16), so #72
(opened 2026-11-10) had none and #104 (2026-11-24) was the first to get one. Not only
majors: the skills-CLI entry, uv-build minors and security updates can draw `minor` or
`patch` too.

## Goals / non-goals

- Goal: no Dependabot PR changes the drafted version. Only a maintainer's label picks
  the bump.
- Goal: a test pins the rule; the release docs say so.
- Non-goal: changing how maintainers label PRs, or release-drafter's resolver.
- Anti-goal: anything that needs deleting or renaming the existing bump labels: our
  label sync (`scripts/apply_repo_settings.py`) only creates or updates labels, never
  deletes, so a rename would leave seeded repos with both sets.

## Approaches

1. **`skip-release` label (chosen).** Add it to `.github/repo-settings/labels.json`.
   Dependabot's built-in switch; additive, so the create-only sync and the README's
   existing-repo one-liner both pick it up. Cost: a label that exists only for its
   side effect, explained in its description.
2. Workflow that strips bump labels from `dependabot[bot]` PRs. Works regardless of
   labels, but adds a write-token workflow, races the drafter, and strips a label a
   maintainer added on purpose.
3. Rename the bump labels (e.g. `release:major`) so Dependabot's all-three check
   fails. Ruled out by the anti-goal above, and churns every doc and test that names
   them.

The user picked 1 at the read-back (2026-12-01).

## Design

- `labels.json`: add `skip-release` right after the three bump labels, a neutral grey,
  description stating it is never put on a PR and only exists to stop Dependabot's
  semver labels (GitHub caps descriptions at 100 characters).
- Test in `tests/template/test_dependabot_policy.py`: whenever `labels.json` has all
  three bump labels (case-insensitive, as Dependabot compares), it also has
  `skip-release`; and the description stays under GitHub's 100-character cap.
- Docs, one or two sentences each, naming the cause:
  - `.github/release-drafter.yml` header comment;
  - `.agents/skills/release/SKILL.md` intro (the bump paragraph);
  - README "Cutting a release", under the label table.
- Live: create the label on this repo with the README one-liner or
  `make apply_repo_settings_bootstrap` (outward-facing, on the user's OK), so the next
  draft is protected before the PR merges.

Left to the builder: exact colour and wording.

Stack: none - a docs/config change with one small test, well under the stack signals.
