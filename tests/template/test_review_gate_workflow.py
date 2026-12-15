"""Guard the ``review-gate`` workflow and the merge-queue CI trigger.

``review-gate`` is a required status, so its workflow must fire on every event that
can change the reviewer's state, must never run PR code (it holds
``statuses: write``), and no job may share its context name.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

_WF = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def _load(name: str) -> dict[Any, Any]:
    data = yaml.safe_load((_WF / name).read_text())
    assert isinstance(data, dict)
    data["on"] = data.pop(True, data.get("on"))  # YAML 1.1 reads a bare `on:` as True
    return data


def _gate_job() -> dict[str, Any]:
    (job,) = _load("review-gate.yml")["jobs"].values()
    assert isinstance(job, dict)
    return job


def test_ci_runs_on_merge_group_commits() -> None:
    assert _load("ci.yml")["on"]["merge_group"] == {"types": ["checks_requested"]}


def test_review_gate_triggers_and_permissions() -> None:
    wf = _load("review-gate.yml")
    assert set(wf["on"]) == {
        "pull_request",
        "issue_comment",
        "pull_request_review",
        "check_run",
        "merge_group",
        "workflow_dispatch",
        "schedule",
    }
    assert wf["on"]["issue_comment"] == {"types": ["created", "edited"]}
    assert wf["on"]["check_run"] == {"types": ["completed"]}
    assert wf["permissions"] == {
        "contents": "read",
        "pull-requests": "read",
        "issues": "read",
        "checks": "read",
        "statuses": "write",
    }


def test_check_runs_from_actions_do_not_recompute() -> None:
    """Check runs from this repo's own Actions would re-trigger the gate in a loop."""
    assert "github.event.check_run.app.slug != 'github-actions'" in _gate_job()["if"]


def test_check_runs_with_no_pr_are_skipped() -> None:
    """A check run with no PR (a branch push, a fork PR) must not sweep every open PR.

    Each sweep spends the gate token's GraphQL budget on every open PR; the */30
    schedule heals whatever such a run would have changed.
    """
    assert _gate_job()["if"] == (
        "(github.event_name != 'issue_comment' || github.event.issue.pull_request)"
        " && (github.event_name != 'check_run'"
        " || (github.event.check_run.app.slug != 'github-actions'"
        " && github.event.check_run.pull_requests[0]))"
        " && (!github.event.pull_request"
        " || github.event.pull_request.head.repo.full_name == github.repository)"
    )


def test_pull_request_trigger_not_pull_request_target() -> None:
    """GitHub blocks `pull_request_target` on public repos by default (2026-12-02).

    Every run on that event ended in startup_failure, so a new head got no status
    until another event came. `pull_request` keeps the same types.
    """
    on = _load("review-gate.yml")["on"]
    assert "pull_request_target" not in on
    assert on["pull_request"] == {
        "types": ["opened", "synchronize", "reopened", "ready_for_review"]
    }


def test_fork_prs_are_skipped_on_pr_events() -> None:
    """A fork PR's `pull_request` / `pull_request_review` token is read-only.

    Posting the status would fail and leave a red run; the schedule heals those
    PRs instead. Events without a PR payload (comments, check runs, the schedule)
    still run.
    """
    assert (
        "(!github.event.pull_request"
        " || github.event.pull_request.head.repo.full_name == github.repository)"
    ) in _gate_job()["if"]


def test_check_run_events_resolve_their_pr() -> None:
    """A check_run event that gets this far names its PR in `pull_requests[0]`.

    The check_run operand comes last before `inputs.pr`, which only a
    workflow_dispatch run sets.
    """
    (step,) = [s for s in _gate_job()["steps"] if "PR" in s.get("env", {})]
    assert step["env"]["PR"] == (
        "${{ github.event.pull_request.number || github.event.issue.number"
        " || github.event.check_run.pull_requests[0].number || inputs.pr }}"
    )


def test_review_gate_never_runs_pr_code() -> None:
    checkout = next(
        step
        for step in _gate_job()["steps"]
        if str(step.get("uses", "")).startswith("actions/checkout")
    )
    assert checkout["with"]["ref"] == "${{ github.event.repository.default_branch }}"
    assert checkout["with"]["persist-credentials"] is False


def test_no_job_shares_the_status_context() -> None:
    """No job may be named after the status context.

    A job named `review-gate` posts a check run with that name that passes whenever
    the job succeeds, which would satisfy the required context whatever the status says.
    """
    for name in ("review-gate.yml", "ci.yml"):
        for key, job in _load(name)["jobs"].items():
            assert "review-gate" not in (key, job.get("name")), (name, key)


def test_issue_comments_on_plain_issues_are_skipped() -> None:
    assert "github.event.issue.pull_request" in _gate_job()["if"]


def test_run_steps_take_event_data_only_through_env() -> None:
    for step in _gate_job()["steps"]:
        assert "${{" not in step.get("run", ""), step.get("name")


def test_the_wait_script_ignores_this_jobs_cancelled_runs_by_name() -> None:
    """wait_for_pr_checks.py names the job to skip its superseded (cancelled) runs."""
    wait_script = (
        _WF.parents[1]
        / ".agents"
        / "skills"
        / "resolve-pr-concerns"
        / "scripts"
        / "wait_for_pr_checks.py"
    ).read_text()
    assert f'REVIEW_GATE_JOB = "{_gate_job()["name"]}"' in wait_script


def test_a_default_branch_without_the_script_skips_instead_of_failing() -> None:
    """Before the gate's own PR merges, `main` has no review_gate.py.

    The run must skip with a notice and post nothing: a missing required status still
    blocks the merge, so skipping is safe, while a red run is noise on every PR event.
    """
    (step,) = [s for s in _gate_job()["steps"] if "run" in s]
    assert '[ ! -f "$script" ]' in step["run"]
    assert "exit 0" in step["run"]


def test_runs_are_never_cancelled() -> None:
    """No run of the gate is ever cancelled.

    Cancelled runs show as failed checks on every PR and on the default branch
    (where issue_comment runs attach), which trains people to ignore red. Ordering
    safety lives in review_gate.py instead (post only on change, repair until stable).
    """
    wf = _load("review-gate.yml")
    assert "concurrency" not in wf
    assert all("concurrency" not in job for job in wf["jobs"].values())


def test_a_periodic_sweep_heals_any_stale_status() -> None:
    (entry,) = _load("review-gate.yml")["on"]["schedule"]
    assert entry["cron"].split()[0].startswith("*/")
