"""Every required check must also run on merge-queue commits.

A merge queue tests each PR on a temporary ``gh-readonly-queue/main/*`` commit and
merges only when every required status reports there. A required check whose
workflow doesn't trigger on ``merge_group`` never reports, so the queue waits until
its timeout and drops the PR. Guarded for the template as shipped and for each stack
after ``make init`` rewrites the required contexts.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from scripts.init_template import initialize

_REPO = Path(__file__).resolve().parents[2]


def _workflows(root: Path) -> list[dict[Any, Any]]:
    flows = []
    for path in sorted((root / ".github" / "workflows").glob("*.yml")):
        data = yaml.safe_load(path.read_text())
        assert isinstance(data, dict), path
        data["on"] = data.pop(True, data.get("on"))  # YAML 1.1 reads `on:` as True
        flows.append(data)
    return flows


def _triggers(flow: dict[Any, Any]) -> set[str]:
    on = flow["on"]
    if isinstance(on, str):
        return {on}
    return set(on)


# Commit statuses a workflow's script posts, which no job name shows. Keyed by the
# workflow's `name:`; the review gate posts review_gate.py's STATUS_CONTEXT, and
# passes a merge-group commit (post_for_merge_group).
_POSTED_STATUSES = {"review gate": {"review-gate"}}
_REVIEW_GATE_SCRIPT = (
    _REPO / ".agents/skills/resolve-pr-concerns/scripts/review_gate.py"
)


def merge_group_contexts(root: Path) -> set[str]:
    """Contexts reported on merge-group commits.

    Each job's name (else its id), plus any status the workflow's script posts.
    """
    contexts: set[str] = set()
    for flow in _workflows(root):
        if "merge_group" not in _triggers(flow):
            continue
        for job_id, job in flow.get("jobs", {}).items():
            contexts.add(job.get("name") or job_id)
        contexts |= _POSTED_STATUSES.get(flow.get("name", ""), set())
    return contexts


def required_contexts(root: Path) -> set[str]:
    ruleset = json.loads(
        (root / ".github" / "repo-settings" / "ruleset.json").read_text()
    )
    return {
        check["context"]
        for rule in ruleset["rules"]
        if rule["type"] == "required_status_checks"
        for check in rule["parameters"]["required_status_checks"]
    }


def _has_merge_queue(root: Path) -> bool:
    ruleset = json.loads(
        (root / ".github" / "repo-settings" / "ruleset.json").read_text()
    )
    return any(rule["type"] == "merge_queue" for rule in ruleset["rules"])


def test_every_required_check_runs_on_merge_group() -> None:
    required = required_contexts(_REPO)
    assert required, "the ruleset requires no checks; the queue would merge untested"
    missing = required - merge_group_contexts(_REPO)
    assert not missing, f"required but never reported on merge_group: {missing}"


def test_the_guard_catches_a_check_that_skips_merge_group(tmp_path: Path) -> None:
    """Mutation check: drop ci.yml's merge_group trigger and the guard must fail."""
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    ci = (_REPO / ".github" / "workflows" / "ci.yml").read_text()
    stripped = ci.replace("  merge_group:\n    types: [checks_requested]\n", "")
    assert stripped != ci, "ci.yml's merge_group trigger moved; update this test"
    (workflows / "ci.yml").write_text(stripped)
    assert required_contexts(_REPO) - merge_group_contexts(tmp_path)


def test_the_review_gate_status_is_required_and_mapped_honestly() -> None:
    """The template's own ruleset requires review-gate (downstream init rewrites it).

    The mapping above must name the context the script really posts.
    """
    assert "review-gate" in required_contexts(_REPO)
    assert 'STATUS_CONTEXT = "review-gate"' in _REVIEW_GATE_SCRIPT.read_text()


def test_the_guard_catches_a_review_gate_that_skips_merge_group(
    tmp_path: Path,
) -> None:
    """Mutation check: drop review-gate.yml's merge_group trigger and the guard fails."""
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    for path in (_REPO / ".github" / "workflows").glob("*.yml"):
        (workflows / path.name).write_text(path.read_text())
    gate = (_REPO / ".github" / "workflows" / "review-gate.yml").read_text()
    stripped = gate.replace("  merge_group:\n    types: [checks_requested]\n", "")
    assert stripped != gate, "review-gate.yml's merge_group trigger moved"
    (workflows / "review-gate.yml").write_text(stripped)
    assert "review-gate" in required_contexts(_REPO) - merge_group_contexts(tmp_path)


@pytest.mark.parametrize("stack", ["python", "react"])
def test_after_init_the_queue_and_its_checks_still_line_up(
    template_tree: Path, stack: str
) -> None:
    initialize(template_tree, stack, "acme-app", "app", apply_settings=False)
    assert _has_merge_queue(template_tree)
    required = required_contexts(template_tree)
    assert required == {"lint", "tests", "security", "skills drift"}
    assert not required - merge_group_contexts(template_tree)
