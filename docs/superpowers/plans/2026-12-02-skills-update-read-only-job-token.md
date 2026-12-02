# Skills update: read-only job token — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The nightly `skills update` job's `GITHUB_TOKEN` gets `contents: read` and nothing else (#99).

**Architecture:** One permissions edit in the workflow, with comments, the template
test and the README brought in line. No step changes which token it uses.

**Tech Stack:** GitHub Actions YAML, pytest (`uv run`), Markdown.

**Spec:** `docs/superpowers/specs/2026-12-02-skills-update-read-only-job-token-design.md`

Stack: none - a single task (the don't-stack list), about 30 changed lines.

## Global Constraints

- The job's `permissions:` is exactly `contents: read`.
- No step's token changes: `inputs.token` still goes only to the push-credential and PR steps; the `npx skills` steps keep `github.token`.
- Out of scope: the drift job, `persist-credentials` on checkout.

## Review Focus

1. **A private consumer repo:** checkout and the rebuild step's `git fetch` must still work, so `contents` can't drop to none. Pinned by the exact-dict assertion in Task 1.
2. **A stray write scope creeping back** (`pull-requests`, `actions`): the exact-dict assertion fails on any extra key.
3. **A consumer who copied the workflow at an older tag** keeps the write scopes until they recopy: the README note (Task 1, Step 5) says so, pinned by `test_readme_adopting_says_recopy_the_workflow`.
4. **Comments that still say the job token can write**, or that it "needs" write: Step 4 rewrites them; no test pins comment prose, so the reviewer reads them against the spec's token table.
5. **The App token's own scopes** (`permission-contents: write`, `permission-pull-requests: write`) must stay: the existing `test_update_workflow_token_precedence` pins them and is not edited.

---

### Task 1: Read-only job token

**Files:**
- Modify: `.github/workflows/skills-update.yml` (job `permissions:`, header comment, the "Secrets are handed to exactly one step" comment)
- Modify: `.github/actions/skills-update/action.yml` (`token` input description; the comment above the bump step)
- Modify: `README.md` ("Adopting the kit in an existing repo": a recopy paragraph after the copy instructions)
- Test: `tests/template/test_skills_update.py::test_update_workflow_triggers_and_permissions`
- Test: `tests/template/test_readme_workflow.py::test_readme_adopting_says_recopy_the_workflow` (new)

**Interfaces:** none (no code consumes this).

- [ ] **Step 1: Write the failing tests**

In `test_update_workflow_triggers_and_permissions`, replace the permissions assertion with:

```python
    # The job token only reads (checkout, fetch, the npx steps); the App/PAT
    # token passed as the action's `token` input does every write (#99).
    assert job["permissions"] == {"contents": "read"}
```

New test in `test_readme_workflow.py`:

```python
def test_readme_adopting_says_recopy_the_workflow() -> None:
    """A skills update never rewrites skills-update.yml: consumers recopy it."""
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    start = readme.index("### Adopting the kit in an existing repo")
    end = readme.index("## The drift check")
    section = " ".join(readme[start:end].split())
    assert "recopy" in section
    assert "contents: read" in section
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/template/test_skills_update.py::test_update_workflow_triggers_and_permissions tests/template/test_readme_workflow.py::test_readme_adopting_says_recopy_the_workflow -v`
Expected: both FAIL (permissions dict has write scopes; README has no recopy note).

- [ ] **Step 3: Set the job's permissions to `contents: read`** in `.github/workflows/skills-update.yml`, with a two-line comment above it: the job token only reads; every write uses the `token` input.

- [ ] **Step 4: Fix the token comments**
  - Workflow, "Secrets are handed to exactly one step each" comment: the `npx skills` steps run with the job's own `github.token`, which is read-only.
  - `action.yml` `token` description: the `npx skills` steps run with the job's own `github.token`; the caller's job needs only `contents: read`.
  - `action.yml` comment above the bump step: the job token is read-only, enough to read public sources.

- [ ] **Step 5: README recopy note.** After the "Copy `.github/workflows/skills-update.yml`..." paragraph in "Adopting the kit", add a paragraph: a skills update never rewrites this workflow (true also of a repo made from the template), so moving to a newer tag means recopying it from that tag and redoing the `uses:` edit. Name the release after v0.4.1 as one to recopy at: it adds the `skills-update` environment (#97) and drops the job's token to `contents: read` (#99), and one recopy picks up both.

- [ ] **Step 6: Run the tests to verify they pass**

Run: `uv run pytest tests/template/test_skills_update.py tests/template/test_readme_workflow.py -q`
Expected: all pass.

- [ ] **Step 7: Commit and push**

```bash
git add .github/workflows/skills-update.yml .github/actions/skills-update/action.yml README.md tests/template/test_skills_update.py tests/template/test_readme_workflow.py
git commit -m "Skills update: run the job with a read-only GITHUB_TOKEN (#99)"
git push
```
