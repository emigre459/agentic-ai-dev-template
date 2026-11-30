# Plan Stacks Up Front Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `build-from-issue` plans a stack up front whenever the signals fire, every plan records a stack decision, and after-the-fact splitting and a silent one-PR fallback are red flags.

**Architecture:** Skill-text edits to `build-from-issue` (SKILL.md and `references/stacked-prs.md`) and one line in `resolve-pr-concerns`' `references/stacked-prs.md`, each rule pinned by a skill-text test in a new `tests/template/test_build_from_issue_stack_up_front.py`.

**Tech Stack:** Markdown skills; pytest via `make machinery_tests`, lint via `make machinery_lint`.

**Spec:** `docs/superpowers/specs/2026-11-30-plan-stacks-up-front-design.md`

Stack: none - below the stack signals (3 tasks in one area, ~250 changed lines of skill text and tests)

## Global Constraints

- Thresholds unchanged: ~5+ separately reviewable tasks across distinct parts of the code, or ~2k+ changed production lines.
- Hard limits unchanged: 2–4 layers, one card, fewer than 300 files. Don't-stack list unchanged: one task, docs/config only, hotfix, no green split.
- The none line is spelled `Stack: none - <reason>` (ASCII hyphen); the missing-extension form is exactly `Stack: none - gh stack not installed (user chose one PR)`.
- The agent never installs `gh stack`; it shows `gh extension install github/gh-stack` (and optionally `npx skills add github/gh-stack`).
- Skills stay harness-agnostic (`.agents/rules/shared/harness-agnostic-skills.md`).
- Tests read text flattened with `" ".join(text.split())` so line wrapping never breaks a phrase match.

## Review Focus

1. **Leftover contradictions.** "One PR is the default", "opt-in" or "offer a stack" left anywhere in the three files would let an agent pick the old rule. Test: none of those phrases appear in any of the three files (Task 1, 2, 3).
2. **Small work nudged into a stack.** The new default must not reach plans under the signals or on the don't-stack list. Test: Step 3 still names the guardrails and says a plan under the signals is one PR (Task 1).
3. **User override.** Overriding a proposed stack at plan review is a valid recorded reason. Test: Step 3 names the override as a `Stack: none` reason (Task 1).
4. **Mid-build re-plan without the extension.** The re-plan path also hits the `gh stack --help` check. Test: the Step 5 paragraph names `gh stack --help` (Task 1).
5. **"may" vs "must".** `stacked-prs.md`'s "A plan may still record the decision explicitly" contradicts "every plan records". Test: that sentence is gone (Task 2).

---

### Task 1: `build-from-issue` SKILL.md

**Files:**
- Modify: `.agents/skills/build-from-issue/SKILL.md` (line 22 Delegations, line 42 diagram node, line 306 Step 3 stack paragraph, Step 5 new paragraph before `### 5a`, red flags around line 488)
- Create: `tests/template/test_build_from_issue_stack_up_front.py`

**Interfaces:**
- Produces: test-module helpers `_flat(path: Path) -> str`, `_section(text: str, heading: str) -> str` (body under a `## ` heading up to the next `## `, flattened), path constants `_SKILL`, `_BUILD_REF`, `_RESOLVE_REF`; Tasks 2–3 add tests to the same module.

- [ ] **Step 1: Write the failing tests**

```python
def test_delegations_line_plans_stacks_up_front():
    line = next(l for l in _SKILL.read_text().splitlines() if "Stacked delivery" in l)
    assert "opt-in, rare" not in line
    assert "planned up front" in line

def test_diagram_step_3_records_a_stack_decision():
    diagram = _SKILL.read_text().split("```dot", 1)[1].split("```", 1)[0]
    assert "stack decision recorded" in diagram
    assert "stack offered only if warranted" not in diagram

def test_step_3_every_plan_records_a_stack_decision():
    s3 = _section(_SKILL.read_text(), "## Step 3:")
    for p in ("`## Stack` section", "`Stack: none - <reason>`", "isn't ready for plan review"):
        assert p in s3

def test_step_3_signals_make_the_plan_a_stack():
    s3 = _section(_SKILL.read_text(), "## Step 3:")
    for p in ("5 or more", "2k", "the plan is a stack", "approves or overrides"):
        assert p in s3

def test_step_3_keeps_the_guardrails_as_none_reasons():
    s3 = _section(_SKILL.read_text(), "## Step 3:")
    for p in ("at most 4 layers", "fewer than 300 files", "/plan-issues",
              "docs/config-only", "hotfix", "each green", "below the stack signals",
              "your override at plan review"):
        assert p in s3

def test_step_3_missing_gh_stack_stops_at_plan_review():
    s3 = _section(_SKILL.read_text(), "## Step 3:")
    for p in ("gh stack --help", "gh extension install github/gh-stack",
              "stop at plan review",
              "`Stack: none - gh stack not installed (user chose one PR)`"):
        assert p in s3

def test_step_5_replans_a_plan_that_outgrows_the_signals():
    s5 = _section(_SKILL.read_text(), "## Step 5:")
    for p in ("outgrows the signals", "re-plan the remaining tasks as layers",
              "go-ahead", "becomes L1", "gh stack --help"):
        assert p in s5

@pytest.mark.parametrize("phrase", [
    "A plan reaching plan review without a stack decision",
    "Splitting a branch into a stack after implementation",
    "Falling back to one PR because `gh stack` is missing",
    "Planning a stack for work on the don't-stack list",
])
def test_red_flags_cover_the_stack_failure_modes(phrase):
    assert phrase in _section(_SKILL.read_text(), "## Red Flags")

@pytest.mark.parametrize("phrase", ["One PR is the default", "opt-in, rare",
                                    "Offer a stack", "Offering a stack", "offer to deliver"])
def test_skill_drops_the_opt_in_wording(phrase):
    assert phrase not in _flat(_SKILL)
```

- [ ] **Step 2: Run to verify they fail**

Run: `uv run --group tooling pytest tests/template/test_build_from_issue_stack_up_front.py -q` (or whatever `make machinery_tests` invokes)
Expected: FAIL on every test above.

- [ ] **Step 3: Edit SKILL.md**

Delegations line: "Stacked delivery (planned up front when the plan warrants it)". Diagram node: `"3. superpowers:brainstorming\n→ spec + plan (stack decision recorded)"` (update both the node and the edge lines that name it). Step 3: replace the "Offer a stack…" paragraph with "**Every plan records a stack decision.**" covering signals → stack by default, the guardrails as the only valid none reasons (plus "below the stack signals" and "your override at plan review"), the `gh stack --help` check while writing the plan and the stop-at-plan-review path, and listing the stack decision among the plan-review judgment calls. Step 5: one paragraph before `### 5a`: a one-PR plan that outgrows the signals mid-build stops; with the user's go-ahead the remaining tasks are re-planned as layers above the committed work, whose branch becomes L1 (same `gh stack --help` check). Red flags: reword the offering flag to "Planning a stack for…" and add the three new flags.

- [ ] **Step 4: Run to verify they pass**

Same command. Expected: PASS.

- [ ] **Step 5: Commit and push**

```bash
git add .agents/skills/build-from-issue/SKILL.md tests/template/test_build_from_issue_stack_up_front.py
git commit -m "Plan a stack up front in build-from-issue when the signals fire (#107)"
git push
```

### Task 2: `build-from-issue` `references/stacked-prs.md`

**Files:**
- Modify: `.agents/skills/build-from-issue/references/stacked-prs.md` (title, intro, `gh stack` section, When to stack, Don't stack, How to split, Plan format)
- Modify: `tests/template/test_pr_reviewer_seam.py:578` (`"One PR is the default"` → `"planned up front"`)
- Test: `tests/template/test_build_from_issue_stack_up_front.py`

**Interfaces:**
- Consumes: `_flat`, `_section`, `_BUILD_REF` from Task 1.

- [ ] **Step 1: Write the failing tests**

```python
def test_reference_title_and_intro_plan_up_front():
    text = _BUILD_REF.read_text()
    assert text.splitlines()[0] == "# Stacked PRs: planned up front when one review would miss things"
    intro = _flat(_BUILD_REF).split("## Contents", 1)[0]
    assert "planned up front" in intro and "One PR is the default" not in intro

def test_reference_missing_extension_never_becomes_one_pr_quietly():
    sec = _section(_BUILD_REF.read_text(), "## The `gh stack` extension")
    assert "Without the extension, deliver the plan as one PR" not in sec
    assert "`Stack: none - gh stack not installed (user chose one PR)`" in sec

def test_reference_when_to_stack_is_a_default():
    sec = _section(_BUILD_REF.read_text(), "## When to stack")
    assert "the plan is a stack" in sec and "Offer a stack" not in sec

def test_reference_dont_stack_items_are_the_none_reasons():
    sec = _section(_BUILD_REF.read_text(), "## Don't stack")
    assert "A plan may still record" not in sec
    assert "`Stack: none - <reason>`" in sec

def test_reference_forbids_splitting_after_the_fact():
    assert "Never split after the fact" in _section(_BUILD_REF.read_text(), "## How to split into layers")

def test_reference_plan_format_requires_a_decision():
    sec = _section(_BUILD_REF.read_text(), "## Plan format")
    assert "Every plan carries either" in sec
    assert "When the user picks a stack" not in sec
```

- [ ] **Step 2: Run to verify they fail** — same command; Expected: FAIL.
- [ ] **Step 3: Edit the reference and flip the seam assertion** per the tests; keep every phrase `test_build_from_issue_stack_reference_keeps_the_policy` lists.
- [ ] **Step 4: Run** `tests/template/test_build_from_issue_stack_up_front.py tests/template/test_pr_reviewer_seam.py` — Expected: PASS.
- [ ] **Step 5: Commit and push.**

### Task 3: `resolve-pr-concerns` `references/stacked-prs.md`

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/references/stacked-prs.md:5-6`
- Test: `tests/template/test_build_from_issue_stack_up_front.py`

- [ ] **Step 1: Write the failing test**

```python
def test_resolve_reference_agrees_stacks_are_planned_up_front():
    intro = _flat(_RESOLVE_REF).split("## Contents", 1)[0]
    assert "One PR is the default" not in intro
    assert "plans a stack up front" in intro
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Edit** the intro: "`build-from-issue` plans a stack up front whenever the plan warrants one, within hard limits: …".
- [ ] **Step 4: Run** `make machinery_lint && make machinery_tests` — Expected: both exit 0.
- [ ] **Step 5: Commit and push.**
