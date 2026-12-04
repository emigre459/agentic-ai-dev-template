"""Every workflow limits its GITHUB_TOKEN (#153).

Without a ``permissions:`` block a job's token gets the repo's default scopes, and
CodeQL raises ``actions/missing-workflow-permissions``. Repos made from the template
inherit ``ci.yml``, and adopters copy the README's ``skills drift`` job, so both
carry an explicit read-only block.
"""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from scripts.init_template import initialize

_REPO_ROOT = Path(__file__).resolve().parents[2]
_WORKFLOWS = sorted((_REPO_ROOT / ".github" / "workflows").glob("*.yml"))
_READ_ONLY = {"contents": "read"}


def _load(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data


@pytest.mark.parametrize("path", _WORKFLOWS, ids=lambda p: p.name)
def test_every_workflow_limits_its_token(path: Path) -> None:
    data = _load(path)
    if "permissions" in data:
        return
    unscoped = [job for job, spec in data["jobs"].items() if "permissions" not in spec]
    assert not unscoped, (
        f"{path.name}: jobs {unscoped} run with the repo's default token scopes; "
        "add a workflow-level `permissions:` block (or one per job)"
    )


def test_ci_workflow_is_read_only() -> None:
    assert _load(_REPO_ROOT / ".github" / "workflows" / "ci.yml")["permissions"] == (
        _READ_ONLY
    )


@pytest.mark.parametrize("stack", ["python", "react"])
def test_ci_permissions_survive_init(template_tree: Path, stack: str) -> None:
    initialize(template_tree, stack, "acme-app", "app", apply_settings=False)
    ci = _load(template_tree / ".github" / "workflows" / "ci.yml")
    assert ci["permissions"] == _READ_ONLY


def test_readme_drift_job_snippet_is_read_only() -> None:
    """The adopter's copy-paste job scopes its own token, whatever their workflow has."""
    readme = (_REPO_ROOT / "README.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```yaml\n(.*?)```", readme, flags=re.DOTALL)
    [snippet] = [b for b in blocks if "/.github/actions/skills-drift@" in b]
    job = yaml.safe_load(snippet)["skills-drift"]
    assert job["permissions"] == _READ_ONLY
