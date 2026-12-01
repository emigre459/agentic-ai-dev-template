# Dependabot semver labels Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop Dependabot's own `major` / `minor` / `patch` labels from picking the drafted release version (#126).

**Architecture:** Add a `skip-release` label to the repo-settings label list: dependabot-core skips semver labeling when it exists. A policy test pins the pairing; the release docs explain it.

**Tech Stack:** JSON label list, pytest (`uv run pytest`), Markdown/YAML docs.

**Spec:** `docs/superpowers/specs/2026-12-01-dependabot-semver-labels-design.md`

Stack: none - a docs/config change with one small test (2 tasks, well under 100 lines), below every stack signal.

## Global Constraints

- Label name exactly `skip-release` (dependabot-core compares lowercase names).
- GitHub label descriptions are at most 100 characters.
- `scripts/apply_repo_settings.py` only creates/updates labels; nothing may rely on deleting one.
- Tests live in `tests/template/` (template-only machinery; removed at `make init`).

## Review Focus

1. A bump label added with different case (`Major`): the pairing check must still demand `skip-release` (Task 1 test uses casefold).
2. A label list without the bump labels: as built, the test is a tripwire instead. It fails if the bump labels leave `labels.json` ("revisit this rule"), since the template always ships them.
3. Someone applies `skip-release` to a PR thinking it skips a release: description says it's never put on a PR (Task 1 test asserts "never" in the description).
4. Existing seeded repos: the README one-liner already creates every label in `labels.json`; no new path needed (Task 2 doc names it).
5. release-drafter giving `skip-release` a meaning later (e.g. `exclude-labels`): out of scope; noted, not tested.

---

### Task 1: `skip-release` label + policy test

**Files:**
- Modify: `.github/repo-settings/labels.json` (insert after `major`)
- Test: `tests/template/test_dependabot_policy.py`

**Interfaces:**
- Produces: `labels.json` entry `{"name": "skip-release", "color": "cfd3d7", "description": <≤100 chars, contains "never">}`.

- [ ] **Step 1: Write the failing tests** in `test_dependabot_policy.py` (module docstring gains a paragraph on the cause, citing `labeler.rb` `label_update_type?`):

```python
LABELS = REPO_ROOT / ".github" / "repo-settings" / "labels.json"
BUMP_LABELS = {"major", "minor", "patch"}

def test_bump_labels_come_with_skip_release() -> None:
    names = {label["name"].casefold() for label in json.loads(LABELS.read_text())}
    assert BUMP_LABELS <= names, "the release bump labels moved; revisit this rule"
    assert "skip-release" in names

def test_skip_release_says_it_is_never_put_on_a_pr() -> None:
    (label,) = [l for l in json.loads(LABELS.read_text()) if l["name"] == "skip-release"]
    assert len(label["description"]) <= 100
    assert "never" in label["description"].lower()
    assert "Dependabot" in label["description"]
```

- [ ] **Step 2:** `uv run pytest tests/template/test_dependabot_policy.py -q` → 2 FAIL (`skip-release` missing / `ValueError` unpacking).
- [ ] **Step 3:** Add the label to `labels.json`. Description: `Never put on a PR. Its existence stops Dependabot adding major/minor/patch labels.`
- [ ] **Step 4:** Re-run → all PASS; also `uv run pytest tests/template/test_apply_repo_settings.py tests/template/test_skill_labels.py -q` → PASS.
- [ ] **Step 5:** Commit + push.

### Task 2: Release docs say Dependabot never picks the bump

**Files:**
- Modify: `.github/release-drafter.yml` (header comment), `.agents/skills/release/SKILL.md` (intro paragraph, after "no label means patch"), `README.md` ("Cutting a release", after the label table paragraph)
- Test: `tests/template/test_release_workflows.py`

- [ ] **Step 1: Failing test** `test_release_docs_say_dependabot_never_picks_the_bump`: each of the three files' text contains `skip-release` and `Dependabot`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Add one or two sentences per file: Dependabot labels its own PRs with the dependency's semver jump whenever all three bump labels exist; the `skip-release` label (in `labels.json`) turns that off, so only a maintainer's label picks the bump. README also says existing repos get it from the label one-liner.
- [ ] **Step 4:** Run `test_release_workflows.py` → PASS.
- [ ] **Step 5:** Commit + push.

### Added after the pre-PR review: release Step 2 guard

`labels.json` travels with the template, not with the skills, so a repo made before
this change keeps getting Dependabot bump labels while its vendored release skill says
it's protected. The release skill's Step 2 now checks for `skip-release` (offering to
create it on the user's OK) and flags `app/dependabot` PRs in the draft that carry a
bump label (offering `--remove-label`). Pinned by
`test_release_skill_catches_dependabot_picking_the_bump`.
