"""Guard the release tooling and the retirement of ``CHANGELOG.md``.

Covers the release-drafter config and its two workflows.

Releases are drafted from merged PRs on every push to ``main`` and published by
hand through ``release.yml``. The semver bump is read from a PR label
(``major`` / ``minor`` / ``patch``); no label means patch.
"""

from __future__ import annotations

import re
import shutil
import subprocess  # nosec B404 -- fixed argv, in-repo git, no shell
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

_REPO = Path(__file__).resolve().parents[2]
_GITHUB = _REPO / ".github"
_DRAFTER_ACTION = "release-drafter/release-drafter@v7"
_SELF = "tests/template/test_release_workflows.py"


def _load_workflow(name: str) -> dict[Any, Any]:
    data = yaml.safe_load((_GITHUB / "workflows" / name).read_text())
    assert isinstance(data, dict)
    data["on"] = data.pop(True, data.get("on"))  # YAML 1.1 reads a bare `on:` as True
    return data


def _drafter_step(
    workflow: dict[Any, Any], step_id: str | None = None
) -> dict[str, Any]:
    """Return the one release-drafter step, or the one with ``step_id``."""
    jobs = workflow["jobs"]
    # release.yml has a second job (re-pin); release-drafter.yml has only one.
    job = jobs["release"] if "release" in jobs else next(iter(jobs.values()))
    (step,) = [
        s
        for s in job["steps"]
        if s.get("uses") == _DRAFTER_ACTION and (step_id is None or s["id"] == step_id)
    ]
    return step


def test_release_drafter_defaults_to_patch_with_label_overrides() -> None:
    config = yaml.safe_load((_GITHUB / "release-drafter.yml").read_text())
    assert config["name-template"] == "v$RESOLVED_VERSION"
    assert config["tag-template"] == "v$RESOLVED_VERSION"
    # The publish workflow's `header` is glued to the template with no separator,
    # so the template itself must open with a blank line.
    assert config["template"].startswith("\n\n")
    assert "$CHANGES" in config["template"]
    resolver = config["version-resolver"]
    assert resolver["major"] == {"labels": ["major"]}
    assert resolver["minor"] == {"labels": ["minor"]}
    assert resolver["patch"] == {"labels": ["patch"]}
    assert resolver["default"] == "patch"


def test_summary_header_leaves_first_change_on_its_own_line() -> None:
    """release-drafter renders header + template + footer with no separator."""
    config = yaml.safe_load((_GITHUB / "release-drafter.yml").read_text())
    summary = "A one-paragraph summary."  # no trailing newline, like the input
    body = summary + config["template"].replace("$CHANGES", "* Fix foo (#12)")
    lines = body.split("\n")
    assert lines[0] == summary
    assert lines[1] == ""
    assert lines[2] == "* Fix foo (#12)"


def test_drafter_runs_on_push_to_main_and_by_hand() -> None:
    workflow = _load_workflow("release-drafter.yml")
    # workflow_dispatch lets the release skill re-draft after relabeling a merged
    # PR (a label change is not a push, so nothing else would re-run it).
    assert workflow["on"] == {"push": {"branches": ["main"]}, "workflow_dispatch": None}
    # A dispatch from another branch would draft from that branch: main only.
    (job,) = workflow["jobs"].values()
    assert job["if"] == "github.ref == 'refs/heads/main'"
    assert workflow["permissions"] == {"contents": "write", "pull-requests": "read"}
    assert workflow["concurrency"]["group"]
    assert workflow["concurrency"]["cancel-in-progress"] is False
    _drafter_step(workflow)


def test_release_requires_summary_and_publishes() -> None:
    workflow = _load_workflow("release.yml")
    assert set(workflow["on"]) == {"workflow_dispatch"}
    summary = workflow["on"]["workflow_dispatch"]["inputs"]["summary"]
    assert summary["required"] is True
    assert summary["type"] == "string"
    assert "one paragraph" in summary["description"]
    assert workflow["permissions"] == {"contents": "write", "pull-requests": "read"}

    # Publishing tags the release target: only ever from main, never from a
    # branch run that would pin consumers to unmerged code.
    job = workflow["jobs"]["release"]
    assert job["if"] == "github.ref == 'refs/heads/main'"

    step = _drafter_step(workflow, "drafter")
    assert step["with"]["commitish"] == "main"
    assert step["with"]["publish"] is True
    assert step["with"]["header"] == "${{ inputs.summary }}"
    assert step["id"]

    # The release is reported in the job summary, and the free-text summary input
    # is never interpolated into a shell script (script injection).
    runs = [s for s in job["steps"] if "run" in s]
    assert runs, "expected a run step that writes the job summary"
    report = "\n".join(s["run"] for s in runs)
    env = "\n".join(str(s.get("env", "")) for s in runs)
    assert "$GITHUB_STEP_SUMMARY" in report
    assert f"steps.{step['id']}.outputs.tag_name" in env
    assert f"steps.{step['id']}.outputs.html_url" in env
    assert "${{" not in report


def _tracked_files() -> list[str]:
    out = subprocess.run(  # nosec B603 B607 -- fixed argv, in-repo git, no shell
        ["git", "ls-files", "-z"],
        cwd=_REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [p for p in out.split("\0") if p]


def test_no_changelog_remains() -> None:
    """No tracked file keeps CHANGELOG.md alive.

    The file itself must be gone, and no tracked file may mention the filename
    ``CHANGELOG.md`` or list the bare word ``CHANGELOG`` as an entry (a line that
    is just ``CHANGELOG`` or a comma-separated list item such as
    ``README, CHANGELOG, lockfiles``). Exempt: everything under
    ``docs/superpowers/`` (dated historical specs, plans and test kits) and this
    test file. Prose that merely says "changelog" is allowed.
    """
    assert not (_REPO / "CHANGELOG.md").exists()
    bare_entry = re.compile(r"(^|[\s,(])CHANGELOG([\s,).]|$)")
    offenders = []
    for rel in _tracked_files():
        if rel.startswith("docs/superpowers/") or rel == _SELF:
            continue
        path = _REPO / rel
        if not path.is_file():
            continue
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            continue
        if "CHANGELOG.md" in text or bare_entry.search(text):
            offenders.append(rel)
    assert not offenders, f"still mention CHANGELOG: {offenders}"


# --- release.yml publishes only the version the user approved -------------------


def _release_steps() -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = _load_workflow("release.yml")["jobs"]["release"][
        "steps"
    ]
    return steps


def _version_check() -> dict[str, Any]:
    (step,) = [s for s in _release_steps() if "WOULD_PUBLISH" in s.get("env", {})]
    return step


def test_release_requires_the_approved_version() -> None:
    inputs = _load_workflow("release.yml")["on"]["workflow_dispatch"]["inputs"]
    version = inputs["version"]
    assert version["required"] is True
    assert version["type"] == "string"
    assert "v0.2.0" in version["description"]


def test_release_checks_the_version_before_publishing() -> None:
    steps = _release_steps()
    workflow = _load_workflow("release.yml")
    preview = _drafter_step(workflow, "preview")
    publish = _drafter_step(workflow, "drafter")
    check = _version_check()
    # A dry run resolves the version, the check compares it, then the publish.
    assert steps.index(preview) < steps.index(check) < steps.index(publish)
    assert preview["with"]["dry-run"] is True
    assert "publish" not in preview["with"]
    assert preview["with"]["commitish"] == publish["with"]["commitish"] == "main"
    assert check["env"]["WOULD_PUBLISH"] == "${{ steps.preview.outputs.tag_name }}"


def test_the_version_input_reaches_run_steps_only_through_env() -> None:
    check = _version_check()
    assert check["env"]["APPROVED_VERSION"] == "${{ inputs.version }}"
    for step in _release_steps():
        assert "inputs.version" not in step.get("run", "")
        assert "${{" not in step.get("run", "")
        if "uses" in step:
            assert "inputs.version" not in str(step.get("with", {}))


def _run_check(
    tmp_path: Path, approved: str, would: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # nosec B603 B607 -- the workflow's own step script
        ["bash", "-euo", "pipefail", "-c", _version_check()["run"]],
        capture_output=True,
        text=True,
        check=False,
        env={
            "PATH": "/usr/bin:/bin",
            "APPROVED_VERSION": approved,
            "WOULD_PUBLISH": would,
        },
    )


def test_version_check_passes_on_a_match(tmp_path: Path) -> None:
    result = _run_check(tmp_path, "v0.2.0", "v0.2.0")
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("approved", "would"),
    [("v0.2.0", "v0.3.0"), ("0.2.0", "v0.2.0"), ("v0.2.0", "")],
    ids=["other-version", "missing-v", "nothing-resolved"],
)
def test_version_check_fails_without_publishing_on_a_mismatch(
    tmp_path: Path, approved: str, would: str
) -> None:
    result = _run_check(tmp_path, approved, would)
    assert result.returncode == 1
    assert "::error::" in result.stdout
    assert approved in result.stdout


# --- release.yml publishes onto a tag pushed by a person, never creates it -----
#
# A repo can let only its admins create release tags (a tag ruleset). GitHub
# Actions cannot be put on a ruleset's bypass list in a personally owned repo, so
# the workflow must not need to create the tag: the release skill pushes it under
# the user's own login, and the workflow only publishes onto it.


def _tag_check() -> dict[str, Any]:
    (step,) = [s for s in _release_steps() if "GH_TOKEN" in s.get("env", {})]
    return step


def test_release_checks_the_tag_after_the_version_and_before_publishing() -> None:
    steps = _release_steps()
    publish = _drafter_step(_load_workflow("release.yml"), "drafter")
    assert (
        steps.index(_version_check()) < steps.index(_tag_check()) < steps.index(publish)
    )


def test_the_tag_check_reads_its_inputs_only_through_env() -> None:
    check = _tag_check()
    assert check["env"]["APPROVED_VERSION"] == "${{ inputs.version }}"
    assert check["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert check["env"]["REPO"] == "${{ github.repository }}"
    assert "${{" not in check["run"]


_FAKE_GH = """#!/bin/bash
# Stands in for `gh api <path> --jq <expr>`: answers with the raw API JSON and
# runs the step's own jq expression on it, as gh does.
answer() { printf '%s' "$1" | jq -r "$5"; }  # $2..$5: api <path> --jq <expr>
not_found() { echo '{"message":"Not Found","status":"404"}'; echo "gh: Not Found (HTTP 404)" >&2; exit 1; }
case "$2" in
  */git/ref/heads/main)
    [ -n "${FAKE_MAIN:-}" ] || not_found
    answer "{\\"object\\":{\\"type\\":\\"commit\\",\\"sha\\":\\"$FAKE_MAIN\\"}}" "$@" ;;
  */git/ref/tags/*)
    [ -n "${FAKE_TAG:-}" ] || not_found
    answer "{\\"object\\":{\\"type\\":\\"${FAKE_TAG% *}\\",\\"sha\\":\\"${FAKE_TAG#* }\\"}}" "$@" ;;
  */git/tags/*)
    [ -n "${FAKE_TAG_TARGET:-}" ] || not_found
    answer "{\\"object\\":{\\"type\\":\\"commit\\",\\"sha\\":\\"$FAKE_TAG_TARGET\\"}}" "$@" ;;
  *) echo "unexpected gh call: $*" >&2; exit 2 ;;
esac
"""

_MAIN = "a" * 40
_OTHER = "b" * 40


def _run_tag_check(
    tmp_path: Path, tag: str, tag_target: str = "", main: str = _MAIN
) -> subprocess.CompletedProcess[str]:
    jq = shutil.which("jq")
    if jq is None:
        pytest.skip("the fake gh runs the step's own jq expressions")
    fake = tmp_path / "gh"
    fake.write_text(_FAKE_GH)
    fake.chmod(0o755)
    return subprocess.run(  # nosec B603 B607 -- the workflow's own step script
        ["bash", "-euo", "pipefail", "-c", _tag_check()["run"]],
        capture_output=True,
        text=True,
        check=False,
        env={
            "PATH": f"{tmp_path}:{Path(jq).parent}:/usr/bin:/bin",
            "APPROVED_VERSION": "v0.2.0",
            "REPO": "owner/repo",
            "GH_TOKEN": "x",
            "FAKE_MAIN": main,
            "FAKE_TAG": tag,
            "FAKE_TAG_TARGET": tag_target,
        },
    )


@pytest.mark.parametrize(
    ("tag", "tag_target"),
    [(f"commit {_MAIN}", ""), (f"tag {'c' * 40}", _MAIN)],
    ids=["lightweight", "annotated"],
)
def test_tag_check_passes_when_the_tag_is_at_main(
    tmp_path: Path, tag: str, tag_target: str
) -> None:
    result = _run_tag_check(tmp_path, tag, tag_target)
    assert result.returncode == 0, result.stdout + result.stderr


def test_tag_check_fails_without_publishing_when_the_tag_is_missing(
    tmp_path: Path,
) -> None:
    result = _run_tag_check(tmp_path, "")
    assert result.returncode == 1
    assert "::error::" in result.stdout
    assert "v0.2.0" in result.stdout
    assert "missing, or the API call failed" in result.stdout
    assert "release skill" in result.stdout
    assert "Nothing was published" in result.stdout


def test_tag_check_fails_without_publishing_when_main_cannot_be_read(
    tmp_path: Path,
) -> None:
    result = _run_tag_check(tmp_path, f"commit {_MAIN}", main="")
    assert result.returncode == 1
    assert "::error::" in result.stdout
    assert "Nothing was published" in result.stdout


def test_tag_check_fails_without_publishing_when_an_annotated_tag_cannot_be_read(
    tmp_path: Path,
) -> None:
    result = _run_tag_check(tmp_path, f"tag {'c' * 40}", tag_target="")
    assert result.returncode == 1
    assert "::error::" in result.stdout
    assert "Nothing was published" in result.stdout


@pytest.mark.parametrize(
    ("tag", "tag_target"),
    [(f"commit {_OTHER}", ""), (f"tag {'c' * 40}", _OTHER)],
    ids=["lightweight", "annotated"],
)
def test_tag_check_fails_without_publishing_when_the_tag_is_not_at_main(
    tmp_path: Path, tag: str, tag_target: str
) -> None:
    result = _run_tag_check(tmp_path, tag, tag_target)
    assert result.returncode == 1
    assert "::error::" in result.stdout
    assert _OTHER in result.stdout and _MAIN in result.stdout
    assert "Nothing was published" in result.stdout
    # A tag left at an old commit blocks every retry: the message says how out.
    assert "git push origin :refs/tags/v0.2.0" in result.stdout


def _skill_text(name: str) -> str:
    return (_REPO / ".agents" / "skills" / name / "SKILL.md").read_text()


def test_release_skill_pushes_the_tag_before_publishing() -> None:
    text = _skill_text("release")
    step5 = text.split("## Step 5")[1].split("## Step 6")[0]
    push = 'git push origin "$(git rev-parse origin/main):refs/tags/'
    assert push in step5
    assert step5.index(push) < step5.index("gh workflow run release.yml")
    assert "git fetch origin" in step5
    # A rejected push is a rule saying this user may not release: stop, never force.
    assert "--force" not in step5 and " -f " not in step5
    # main must not have moved between the push and the dispatch.
    ls_remote = "git ls-remote origin refs/heads/main"
    assert step5.index(push) < step5.index(ls_remote)
    assert step5.index(ls_remote) < step5.index("gh workflow run release.yml")
    # A tag stuck at an old commit has a way out, on the user's explicit OK, and
    # the draft has changed since, so the release goes back for a fresh OK.
    assert "git push origin :refs/tags/" in step5
    assert "fresh OK" in step5
    red_flags = text.split("## Red flags", 1)[1]
    assert "Force-pushing a tag, or deleting one without the user's" in red_flags
    assert "before the user's explicit OK" in red_flags
    description = text.split("---", 2)[1]
    assert "pushes the tag" in description


def test_build_from_issue_mentions_release_check() -> None:
    text = _skill_text("build-from-issue")
    assert "gh release list" in text
    assert "--add-label" in text
    for bump in ("patch", "minor", "major"):
        assert bump in text
    # With no published release the first one is suggested; the user can correct it.
    assert "v0.1.0" in text


def test_release_skill_gates_publish_on_user_ok() -> None:
    text = _skill_text("release")
    assert "AskUserQuestion" in text
    assert "release.yml" in text
    assert "at most one paragraph" in text
    # The skill never merges and never publishes without the user's OK.
    assert "never publish without the user's explicit OK for that release" in text
    assert "never merges anything" in text
    # The summary travels as JSON on stdin through a single-quoted heredoc, never
    # inside double quotes where the shell would expand it.
    assert "--json <<'JSON'" in text
    assert 'summary="' not in text
    # The new run is found by creation time; Step 6 verifies the published tag.
    assert "--event workflow_dispatch --json databaseId,createdAt" in text
    assert "gh release list --exclude-drafts --limit 1 --json tagName" in text
    assert "gh run watch" in text
    assert "gh release view" in text


def _readme() -> str:
    return (_REPO / "README.md").read_text()


def test_readme_covers_install_pin_update_telemetry_release() -> None:
    readme = _readme()
    for needle in (
        "DISABLE_TELEMETRY=1",
        "#v",
        "SKILLS_UPDATE_TOKEN",
        "SKILLS_UPDATE_APP_CLIENT_ID",
        # #97: the secrets live in a default-branch-only environment.
        "name: skills-update",
        "--environment-only",
        "gh secret set SKILLS_UPDATE_TOKEN --env skills-update",
        "Moving repo-level secrets into the environment",
        "skills drift",
        "release.yml",
        "skills-update",
        "release-pin-v",
        "60 days",
        "__pycache__",
    ):
        assert needle in readme, f"README does not mention {needle!r}"
    for heading in (
        "## Installing the skills",
        "## Staying up to date",
        "## The drift check",
        "## Cutting a release",
    ):
        assert heading in readme, f"README lacks {heading!r}"


def test_readme_release_sections_follow_customizing_and_keep_it() -> None:
    readme = _readme()
    customizing = readme.index("## Customizing the skills in your repo")
    assert readme.index(
        "### `.agents/skill-config/<skill>.md`: notes for one skill"
    ) > (customizing)
    order = [
        readme.index(h)
        for h in (
            "## Installing the skills",
            "## Staying up to date",
            "## The drift check",
            "## Cutting a release",
            "## Prerequisites",
        )
    ]
    assert customizing < order[0]
    assert order == sorted(order)


def test_readme_new_code_blocks_are_plain_ascii() -> None:
    readme = _readme()
    new = readme[
        readme.index("## Installing the skills") : readme.index("## Prerequisites")
    ]
    blocks = re.findall(r"```[^\n]*\n(.*?)```", new, flags=re.DOTALL)
    assert blocks, "expected code blocks in the new sections"
    for block in blocks:
        assert block.isascii(), f"non-ASCII code block: {block[:60]!r}"


def test_agents_md_mentions_release_skill_and_labels() -> None:
    text = (_REPO / "AGENTS.md").read_text()
    skills = text.split("## Skills")[1].split("## Hooks")[0]
    assert "`release` skill" in skills
    assert "`minor`" in skills
    assert "`major`" in skills


def test_build_from_issue_has_no_no_release_bump_option() -> None:
    text = _skill_text("build-from-issue")
    assert "no release" not in text
    assert "still counts as a patch" in text


def test_readme_states_the_adoption_and_schedule_caveats() -> None:
    readme = " ".join(_readme().split())
    assert "On public repositories, GitHub disables scheduled workflows" in readme
    assert "not necessarily the newest release" in readme
    assert "`workflow_dispatch:` trigger" not in readme
    assert "`ci-workflow:`" not in readme
    assert "`merge_group`" in readme


# --- the approved version, the re-draft, and the existing-repo labels ----------


def test_release_skill_redrafts_after_relabeling() -> None:
    text = _skill_text("release")
    step2 = text.split("## Step 2")[1].split("## Step 3")[0]
    # A label change is not a push: the skill re-runs the drafter itself, waits
    # for that new run, then reads the draft again.
    assert "gh workflow run release-drafter.yml --ref main" in step2
    assert "--workflow release-drafter.yml" in step2
    assert "createdAt" in step2
    assert "gh run watch" in step2
    assert "read the draft again" in step2


def test_release_skill_sends_the_approved_version() -> None:
    text = _skill_text("release")
    step5 = text.split("## Step 5")[1].split("## Step 6")[0]
    assert '{"summary": "' in step5 and '"version": "' in step5
    assert "exact version the user approved" in step5
    # release-drafter substitutes $VARIABLES in the header, so the published text
    # is not guaranteed byte-for-byte: the skill avoids `$` instead of promising it.
    assert "exactly what the user approved" not in text
    assert "$RESOLVED_VERSION" in text
    assert "no `$`" in text.split("## Step 3")[1].split("## Step 4")[0]


def test_readme_release_mentions_version_input_and_redraft() -> None:
    readme = " ".join(_readme().split())
    release = readme[readme.index("## Cutting a release") :]
    release = release[: release.index("## Prerequisites")]
    assert "`version`" in release
    assert "without publishing" in release
    # The tag is pushed by a person before the workflow runs; the workflow never
    # creates it, so a tag ruleset can keep releases to admins.
    assert (
        'git fetch origin && git push origin "$(git rev-parse origin/main):refs/tags/vX.Y.Z"'
        in release
    )
    assert "and creates the tag" not in release
    assert "refs/tags/v*" in release
    # Only state what is true of every repo: no claim about this repo's live rules.
    assert "This template's own repo has one" not in release
    assert "gh workflow run release-drafter.yml --ref main" in release


def test_readme_gives_the_label_one_liner_for_existing_repos() -> None:
    readme = _readme()
    release = readme[readme.index("## Cutting a release") :]
    release = release[: release.index("## Prerequisites")]
    (line,) = [ln for ln in release.splitlines() if "gh label create" in ln]
    assert "labels.json" in release
    assert "jq -c '.[]'" in line and "while read -r" in line
    assert "--force" in line


def test_readme_says_a_half_configured_app_fails_the_run() -> None:
    readme = " ".join(_readme().split())
    assert "ignored with a warning" not in readme
    assert "only one of them set, the nightly run fails" in readme


_KIT = _REPO / "docs/superpowers/test-kits/2026-10-31-consumer-kit-live-e2e-kit.md"


def test_runbook_release_dispatches_pass_the_version() -> None:
    kit = _KIT.read_text()
    section5 = kit[kit.index("## 5. A test release") : kit.index("## 6.")]
    dispatches = [
        ln for ln in section5.splitlines() if "gh workflow run release.yml" in ln
    ]
    assert len(dispatches) >= 3  # branch guard, wrong version, publish
    for line in dispatches:
        assert '"version": "' in line, line
    assert "v9.9.9" in section5  # the wrong-version check
    assert "Check the version matches the approved one" in section5
    # The publish needs the tag pushed first: the workflow never creates it.
    section5e = section5[section5.index("### 5e.") :]
    assert section5e.index(":refs/tags/v0.1.0") < section5e.index(
        "gh workflow run release.yml"
    )


def test_runbook_has_the_optional_pat_path_and_init_caveat() -> None:
    kit = _KIT.read_text()
    section4 = kit[kit.index("## 4. The nightly") : kit.index("## 5. A test release")]
    assert "SKILLS_UPDATE_TOKEN" in section4
    assert "gh secret set SKILLS_UPDATE_TOKEN" in section4
    assert '"pull_request"' in section4
    assert "## CI on this PR" in section4
    assert "with a real `ref`" in kit
    assert "make skills_lock TAG=" in kit


# --- the first release: release-drafter needs a published baseline -----------


def test_release_skill_offers_a_baseline_before_reading_the_draft() -> None:
    text = _skill_text("release")
    step0 = text.split("## Step 0:", 1)[1].split("\n## ", 1)[0]
    assert text.index("## Step 0:") < text.index("## Step 1:")
    assert (
        "gh release list --exclude-drafts --exclude-pre-releases --limit 1 --json tagName"
        in step0
    )
    assert "AskUserQuestion" in step0
    assert "gh release create v0.0.0 --target" in step0
    assert "--latest=false" in step0
    assert "git rev-list --max-parents=0" in step0  # the default: the first commit
    assert "gh workflow run release-drafter.yml --ref main" in step0
    red_flags = text.split("## Red flags", 1)[1]
    assert "baseline" in red_flags


def test_readme_explains_the_pinned_cli_and_the_baseline() -> None:
    readme = _readme()
    drift = readme.split("## The drift check", 1)[1].split("\n## ", 1)[0]
    assert "npx skills check" in drift
    assert "UPDATE" in drift
    assert "MISSING" in drift
    release = readme.split("## Cutting a release", 1)[1].split("\n## ", 1)[0]
    assert "v0.0.0" in release
    assert "make apply_repo_settings_bootstrap" in release
    assert "skills@latest" not in readme


def _runbook_section(start: str, end: str) -> str:
    kit = _KIT.read_text()
    return kit[kit.index(start) : kit.index(end)]


def test_runbook_uses_the_pinned_cli_and_copies_its_pin() -> None:
    kit = _KIT.read_text()
    assert "skills@latest" not in kit
    assert '"skills@$CLI"' in kit
    section4c = _runbook_section("### 4c.", "### 4d.")
    assert (
        'cp -R "$REVIEW_DIR/.github/actions/skills-cli" .github/actions/' in section4c
    )
    section4a = _runbook_section("### 4a.", "### 4b.")
    assert 'SKILLS_CLI_VERSION="$CLI"' in section4a


def test_runbook_expects_the_v2_hash_and_covers_a_v1_lock() -> None:
    section2 = _runbook_section("## 2. Hash parity", "## 3.")
    assert (
        "3df848720149e1d94a26a3779b3ec8e7d0ff79aa92947ed55970cc5c56522e20" in section2
    )
    assert '"version": 2' in section2
    section3 = _runbook_section("## 3. The drift check", "## 4.")
    assert "skills@1.7.6" in section3  # an older CLI's version-1 lock still checks


def test_runbook_names_the_actions_budget_trap() -> None:
    section0 = _runbook_section("## 0. Prerequisites", "## 1.")
    assert "startup_failure" in section0
    assert "Budgets and alerts" in section0


def test_runbook_seeds_the_baseline_before_the_first_release() -> None:
    section5 = _runbook_section("## 5. A test release", "## 6.")
    assert section5.index("gh release create v0.0.0") < section5.index("### 5b.")
    section5b = _runbook_section("### 5b.", "### 5c.")
    assert '["v0.1.0",true]' in section5b
    # Two releases exist from here on: pick the draft, not the newest entry.
    assert "select(.draft)" in section5b


def test_runbook_covers_the_whole_stack_from_its_top_layer() -> None:
    kit = _KIT.read_text()
    assert "| L5 | `49-l5-branch-name-gate` | `67` |" in kit
    assert "gh pr checkout 67" in kit
    assert "gh pr checkout 62" not in kit


def test_runbook_calls_the_actions_remotely_as_consumers_do() -> None:
    """Consumers call the actions as owner/repo/.github/actions/x@ref, not local copies.

    Both actions read the CLI pin from the sibling ../skills-cli folder, which only a
    remote call (a whole-repo download at the ref) can prove is there.
    """
    section4h = _runbook_section("### 4h.", "## 5. A test release")
    remote = "emigre459/agentic-ai-dev-template/.github/actions"
    assert f"uses: {remote}/skills-drift@$REF" in section4h
    assert f"uses: {remote}/skills-update@$REF" in section4h
    assert "git rm -r -q .github/actions" in section4h  # no local copy to fall back on
    assert "skills-cli/package.json" in section4h  # the failure this step exists for
    results = _KIT.read_text().split("## 7. Results", 1)[1]
    assert "| 4h |" in results


# --- a template release must change a skill consumers install ------------------
#
# Consumer repos' nightly skills update moves every pinned skill to the template's
# newest release and auto-merges it, whether or not a skill changed. So the
# template repo's release config lists the skills changed since the last
# published release, and recommends not releasing when none did. That is this
# repo's concern, not a consumer's: it lives in .agents/skill-config/release.md,
# which `make init` deletes and `npx skills` never copies, never in the skill.

_RELEASE_CONFIG = _REPO / ".agents" / "skill-config" / "release.md"


def test_the_shipped_release_skill_has_no_template_release_check() -> None:
    text = _skill_text("release")
    assert "-- .agents/skills/" not in text
    assert "recommend not releasing" not in text
    assert "changes no skill" not in text


def test_the_shipped_release_skill_has_no_re_pin_step() -> None:
    text = _skill_text("release")
    assert "## Step 7" not in text
    assert "re-pin" not in text
    assert "make skills_lock" not in text
    assert "release-pin-v" not in text
    # The shared "Repo config first" preamble names it; the steps must not.
    assert "scripts/init_template.py" not in text.split("## Overview", 1)[1]


def test_release_skill_judges_the_release_by_its_publish_job() -> None:
    step5 = _skill_text("release").split("## Step 5")[1].split("## Step 6")[0]
    assert 'select(.name == "publish release")' in step5
    assert "go on to Step 6" in step5
    assert "report the failure and stop" in step5  # publish job failed: unchanged


def test_the_template_release_config_follows_the_re_pin_pr() -> None:
    config = _RELEASE_CONFIG.read_text()
    section = config.split("## After Step 6: follow the re-pin PR", 1)[1]
    for needle in [
        "re-pin skills",
        "gh run view",
        "gh pr list --head release-pin-vX.Y.Z",
        "gh pr checks",
        "gh pr view",
        "auto-merge",
        "already pinned",
        "setup_skills_update_app.py",
        "gh run rerun",
        "make skills_lock TAG=vX.Y.Z",
        "resolve-pr-concerns",
    ]:
        assert needle in section, needle
    # A newer release: the job passes with no PR; an empty PR list has a branch.
    assert "newer release exists" in section
    # A failed auto-merge leaves the PR in place: follow it, never open a second.
    failed = section.split("**It failed to turn on auto-merge**", 1)[1]
    failed = failed.split("6. **Any other", 1)[0]
    assert "already exists" in failed and "gh pr merge <n> --auto --squash" in failed
    assert "git switch" not in failed
    # After a re-run, wait for it and re-read the job before looking for the PR.
    assert "gh run watch <run-id> --exit-status" in section
    assert "only\n   then continue at step 2" in section
    # Any other job failure is reported, the job re-run once fixed.
    other = section.split("6. **Any other `re-pin skills` failure**", 1)[1]
    other = other.split("7. **It can't run**", 1)[0]
    assert "report the job's error" in other and "re-run the job" in other
    # The merge may land a moment after green: wait on state, then report.
    assert "mergeStateStatus" in section and "reviewDecision" in section
    assert "no-hardcoded-waits" in section
    # The by-hand PR follows the repo's normal PR rules.
    by_hand = section.split("7. **It can't run**", 1)[1]
    assert "pr-check-scope" in by_hand and "green CI" in by_hand
    assert "AskUserQuestion" not in section  # no separate OK to open the fallback PR
    assert "one-off OK" in section  # the fallback PR: the user merges it
    assert (
        "Merging the re-pin PR or turning on its auto-merge without the user's "
        "one-off OK." in config
    )


def test_the_template_release_config_shows_the_changed_skills() -> None:
    config = _RELEASE_CONFIG.read_text()
    assert "git fetch origin --tags" in config
    assert "git diff --stat <last published tag> origin/main -- .agents/skills/" in (
        config
    )
    # No changed skill: recommend not releasing; go on only by the user's choice.
    assert "recommend not releasing" in config
    assert "chooses to release anyway" in config
    assert "Step 4" in config and "changed skills" in config
    assert "make init" in config  # says why consumers never see it


def test_readme_says_a_template_release_should_change_a_skill() -> None:
    readme = " ".join(_readme().split())
    release = readme.split("## Cutting a release", 1)[1].split("## Prerequisites")[0]
    assert "changes no skill" in release
    assert "`.agents/skill-config/release.md`" in release
    assert "`make init` deletes that file" in release


def test_release_docs_say_dependabot_never_picks_the_bump() -> None:
    # Dependabot labels its own PRs major/minor/patch whenever all three labels
    # exist; the skip-release label in labels.json turns that off (#126).
    docs = {
        "release-drafter.yml": _GITHUB / "release-drafter.yml",
        "release skill": _REPO / ".agents/skills/release/SKILL.md",
        "README": _REPO / "README.md",
    }
    for name, path in docs.items():
        text = " ".join(path.read_text().split())
        assert "skip-release" in text, f"{name}: say what stops Dependabot's labels"
        assert "Dependabot" in text, name


def test_release_skill_catches_dependabot_picking_the_bump() -> None:
    # labels.json travels with the template, not with the skills: a repo made
    # before skip-release existed lacks it, and Dependabot's bump labels drive
    # its draft. Step 2 checks both the label and the draft's PRs (#126).
    step2 = _skill_text("release").split("## Step 2")[1].split("## Step 3")[0]
    assert "gh label list" in step2
    assert "skip-release" in step2
    assert "gh label create skip-release" in step2
    assert "app/dependabot" in step2
    assert "--remove-label" in step2


# --- the re-pin job: skeleton, template gate and token --------------------------

_HAS_LOCK = "steps.template.outputs.has_lock == 'true'"


def _re_pin_job() -> dict[str, Any]:
    job: dict[str, Any] = _load_workflow("release.yml")["jobs"]["re-pin"]
    return job


def _re_pin_step(step_id: str) -> dict[str, Any]:
    (step,) = [s for s in _re_pin_job()["steps"] if s.get("id") == step_id]
    return step


def _run_step(
    step_id: str, tmp_path: Path, env: dict[str, str], cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # nosec B603 B607 -- the workflow's own step script
        ["bash", "-euo", "pipefail", "-c", _re_pin_step(step_id)["run"]],
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd or tmp_path,
        env={"PATH": "/usr/bin:/bin", "GITHUB_OUTPUT": str(tmp_path / "out"), **env},
    )


def _outputs(tmp_path: Path) -> dict[str, str]:
    out = tmp_path / "out"
    lines = out.read_text().splitlines() if out.exists() else []
    return dict(line.split("=", 1) for line in lines)


def test_release_job_exposes_the_published_tag() -> None:
    job = _load_workflow("release.yml")["jobs"]["release"]
    assert job["outputs"]["tag"] == "${{ steps.drafter.outputs.tag_name }}"


def test_re_pin_job_wiring() -> None:
    job = _re_pin_job()
    assert job["name"] == "re-pin skills"
    assert job["needs"] in ("release", ["release"])
    assert job["if"] == "github.ref == 'refs/heads/main'"
    assert job["environment"] == {"name": "skills-update", "deployment": False}
    assert job["permissions"] == {"contents": "read"}
    steps = job["steps"]
    assert steps[0]["uses"] == "actions/checkout@v7"
    assert steps[0]["with"] == {"ref": "main", "fetch-depth": 0, "fetch-tags": True}
    (template_at,) = [i for i, s in enumerate(steps) if s.get("id") == "template"]
    for step in steps[template_at + 1 :]:
        assert _HAS_LOCK in step["if"], step
    app = _re_pin_step("app")
    assert app["uses"] == "actions/create-github-app-token@v3"
    assert app["with"]["permission-contents"] == "write"
    assert app["with"]["permission-pull-requests"] == "write"
    assert "steps.secrets.outputs.has_app == 'true'" in app["if"]
    runs = "\n".join(s["run"] for s in steps if "run" in s)
    assert "${{" not in runs
    assert "github.repository" not in runs


def test_re_pin_secrets_reach_only_their_steps() -> None:
    workflow = _load_workflow("release.yml")
    assert "secrets." not in str(workflow.get("env", {}))
    job = _re_pin_job()
    assert "secrets." not in str(job.get("env", {}))
    assert "secrets." not in str(workflow["jobs"]["release"])
    holders = {
        s["id"]
        for s in job["steps"]
        if "secrets." in str(s.get("env", {})) + str(s.get("with", {}))
    }
    assert holders == {"secrets", "app", "token"}
    for step in job["steps"]:
        assert "secrets." not in str(step.get("run", ""))


@pytest.mark.parametrize("has_lock", [True, False])
def test_re_pin_template_gate(tmp_path: Path, has_lock: bool) -> None:
    if has_lock:
        (tmp_path / ".github").mkdir()
        (tmp_path / ".github" / "template-skills-lock.json").write_text("{}")
    result = _run_step("template", tmp_path, {})
    assert result.returncode == 0, result.stdout + result.stderr
    assert _outputs(tmp_path) == {"has_lock": "true" if has_lock else "false"}
    if has_lock:
        assert "::notice" not in result.stdout
    else:
        assert "::notice::" in result.stdout
        assert ".github/template-skills-lock.json" in result.stdout


@pytest.mark.parametrize(
    ("app_id", "key", "pat", "app", "expected"),
    [
        ("id", "key", "", "tok", ("app", "tok")),
        ("id", "key", "pat", "tok", ("app", "tok")),
        ("", "", "pat", "", ("pat", "pat")),
    ],
    ids=["app", "app-beats-pat", "pat-alone"],
)
def test_re_pin_secret_probe_and_token_choice(
    tmp_path: Path,
    app_id: str,
    key: str,
    pat: str,
    app: str,
    expected: tuple[str, str],
) -> None:
    probe = _run_step(
        "secrets", tmp_path, {"APP_CLIENT_ID": app_id, "APP_KEY": key, "PAT": pat}
    )
    assert probe.returncode == 0, probe.stdout + probe.stderr
    assert _outputs(tmp_path) == {
        "has_app": "true" if app_id else "false",
        "has_pat": "true" if pat else "false",
    }
    (tmp_path / "out").unlink()
    chosen = _run_step(
        "token", tmp_path, {"APP_TOKEN": app, "SKILLS_UPDATE_TOKEN": pat}
    )
    assert chosen.returncode == 0, chosen.stdout + chosen.stderr
    assert _outputs(tmp_path) == {"value": expected[1]}
    assert f"::add-mask::{expected[1]}" in chosen.stdout


@pytest.mark.parametrize(
    ("app_id", "key"), [("id", ""), ("", "key")], ids=["only-id", "only-key"]
)
def test_re_pin_half_an_app_fails_the_probe(
    tmp_path: Path, app_id: str, key: str
) -> None:
    result = _run_step(
        "secrets", tmp_path, {"APP_CLIENT_ID": app_id, "APP_KEY": key, "PAT": "pat"}
    )
    assert result.returncode == 1
    assert "::error::" in result.stdout


def test_re_pin_without_any_secret_fails_and_says_how_to_recover(
    tmp_path: Path,
) -> None:
    result = _run_step("token", tmp_path, {"APP_TOKEN": "", "SKILLS_UPDATE_TOKEN": ""})
    assert result.returncode == 1
    assert "setup_skills_update_app.py" in result.stdout
    assert "already published" in result.stdout
    assert "re-run" in result.stdout
    assert "--no-lane" in result.stdout
    assert "--environment-only" in result.stdout
    assert "gh secret set SKILLS_UPDATE_TOKEN --env skills-update" in result.stdout
    assert '"Cutting a release"' in result.stdout
    assert "Staying up to date" not in result.stdout
    assert "repo level" not in result.stdout
    assert not (tmp_path / "out").exists()


# --- the re-pin job: open the PR, auto-merge, close superseded PRs ----------------

_FAKE_MAKE = r"""#!/bin/bash
# Stands in for `make skills_lock TAG=vX`: records the tag in the lock, or not.
tag="${2#TAG=}"
if [ "${FAKE_MAKE_CHANGES:-1}" = 1 ]; then
  sed "s/\"ref\": \"[^\"]*\"/\"ref\": \"$tag\"/" .github/template-skills-lock.json > lock.tmp
  mv lock.tmp .github/template-skills-lock.json
fi
"""

_FAKE_RE_PIN_GH = """#!/bin/bash
# Logs every call; answers the re-pin step's gh calls, running its own --jq on
# canned JSON as gh does.
printf '%s\\n' "$*" >> "$GH_LOG"
jqexpr() { while [ $# -gt 0 ]; do [ "$1" = --jq ] && { printf '%s' "$2"; return; }; shift; done; }
case "$1 $2" in
  "release view") printf '%s\\n' "$FAKE_LATEST" ;;
  "pr list")
    case "$*" in
      *--head*)
        if [ -n "${FAKE_OPEN_PR:-}" ]; then
          json="[{\\"number\\":$FAKE_OPEN_PR,\\"isCrossRepository\\":false}]"
        else
          json="[]"
        fi ;;
      *) json="${FAKE_OTHER_PINS:-[]}" ;;
    esac
    printf '%s' "$json" | jq -r "$(jqexpr "$@")" ;;
  "pr create") echo https://github.com/o/r/pull/42 ;;
  "pr merge") exit "${FAKE_MERGE_RC:-0}" ;;
  "pr close") ;;
  *) echo "unexpected gh call: $*" >&2; exit 2 ;;
esac
"""

_NO_OTHER_PINS = "[]"


def _git(cwd: Path, *args: str) -> str:
    git = shutil.which("git")
    assert git is not None
    return subprocess.run(  # nosec B603 -- fixed argv, local temp repos
        [git, *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
        env={
            "PATH": "/usr/bin:/bin",
            "HOME": str(cwd),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_SYSTEM": "/dev/null",
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        },
    ).stdout


_LOCK = '{"skills": {"a": {"ref": "v0.5.0"}}}\n'


def _run_open_pr(
    tmp_path: Path,
    tag: str = "v0.6.0",
    before: Callable[[Path], None] | None = None,
    **fake: str,
) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    """Run the open-pr step in a clone of a bare origin; return (result, origin, gh log)."""
    jq = shutil.which("jq")
    if jq is None:
        pytest.skip("the fake gh runs the step's own jq expressions")
    home = tmp_path / "home"
    home.mkdir()
    origin = tmp_path / "origin.git"
    origin.mkdir()
    _git(origin, "init", "-q", "--bare", "-b", "main")
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "-q", str(origin), str(clone))
    _git(clone, "switch", "-q", "-C", "main")
    (clone / ".github").mkdir()
    (clone / ".github" / "template-skills-lock.json").write_text(_LOCK)
    _git(clone, "add", ".")
    _git(clone, "commit", "-q", "-m", "init")
    _git(clone, "push", "-q", "origin", "main")
    if before is not None:
        before(origin)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, text in (("make", _FAKE_MAKE), ("gh", _FAKE_RE_PIN_GH)):
        (bindir / name).write_text(text)
        (bindir / name).chmod(0o755)
    gh_log = tmp_path / "gh.log"
    gh_log.touch()
    env = {
        "PATH": f"{bindir}:{Path(jq).parent}:/usr/bin:/bin",
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
        "GH_LOG": str(gh_log),
        "TAG": tag,
        "GH_TOKEN": "x",
        "BASE": "main",
        "FAKE_LATEST": tag,
        **fake,
    }
    result = subprocess.run(  # nosec B603 B607 -- the workflow's own step script
        ["bash", "-euo", "pipefail", "-c", _re_pin_step("open-pr")["run"]],
        capture_output=True,
        text=True,
        check=False,
        cwd=clone,
        env=env,
    )
    return result, origin, gh_log


def _lock_on(origin: Path, branch: str) -> str:
    return _git(origin, "show", f"{branch}:.github/template-skills-lock.json")


def test_re_pin_opens_the_pr_and_turns_on_auto_merge(tmp_path: Path) -> None:
    result, origin, gh_log = _run_open_pr(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert '"ref": "v0.6.0"' in _lock_on(origin, "release-pin-v0.6.0")
    log = gh_log.read_text()
    assert "pr create" in log
    assert "--base main" in log
    assert "--head release-pin-v0.6.0" in log
    assert "Pin the template's skills to v0.6.0" in log
    assert log.index("pr create") < log.index("pr merge 42 --auto --squash")
    author = _git(origin, "log", "-1", "--format=%an", "release-pin-v0.6.0")
    assert author.strip() == "github-actions[bot]"
    assert "pull/42" in (tmp_path / "summary").read_text()


def test_re_pin_is_a_no_op_when_already_pinned(tmp_path: Path) -> None:
    result, _, gh_log = _run_open_pr(tmp_path, FAKE_MAKE_CHANGES="0")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "already pinned to v0.6.0" in result.stdout
    assert "pr create" not in gh_log.read_text()


def test_re_pin_converges_on_an_existing_pr(tmp_path: Path) -> None:
    result, _, gh_log = _run_open_pr(tmp_path, FAKE_OPEN_PR="7")
    assert result.returncode == 0, result.stdout + result.stderr
    log = gh_log.read_text()
    assert "pr create" not in log
    assert "pr merge 7 --auto --squash" in log


def _plant_unrelated_branch(origin: Path, tmp_path: Path) -> None:
    stray = tmp_path / "stray"
    _git(tmp_path, "clone", "-q", str(origin), str(stray))
    _git(stray, "switch", "-q", "--orphan", "x")
    (stray / "junk.txt").write_text("junk")
    _git(stray, "add", ".")
    _git(stray, "commit", "-q", "-m", "unrelated")
    _git(stray, "push", "-q", "origin", "x:release-pin-v0.6.0")


def test_re_pin_overwrites_a_leftover_branch(tmp_path: Path) -> None:
    result, origin, gh_log = _run_open_pr(
        tmp_path, before=lambda o: _plant_unrelated_branch(o, tmp_path)
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "pr create" in gh_log.read_text()
    assert '"ref": "v0.6.0"' in _lock_on(origin, "release-pin-v0.6.0")
    assert "junk.txt" not in _git(origin, "ls-tree", "-r", "release-pin-v0.6.0")


def test_re_pin_fails_loudly_when_auto_merge_cannot_be_turned_on(
    tmp_path: Path,
) -> None:
    result, _, _ = _run_open_pr(tmp_path, FAKE_MERGE_RC="1")
    assert result.returncode == 1
    assert "::error::" in result.stdout
    assert "gh pr merge 42 --auto --squash" in result.stdout


def test_re_pin_closes_superseded_re_pin_prs(tmp_path: Path) -> None:
    others = (
        '[{"number":5,"headRefName":"release-pin-v0.5.1","isCrossRepository":false},'
        '{"number":9,"headRefName":"release-pin-v0.5.1","isCrossRepository":true},'
        '{"number":11,"headRefName":"skills-update","isCrossRepository":false},'
        '{"number":42,"headRefName":"release-pin-v0.6.0","isCrossRepository":false}]'
    )
    result, _, gh_log = _run_open_pr(tmp_path, FAKE_OTHER_PINS=others)
    assert result.returncode == 0, result.stdout + result.stderr
    closes = [line for line in gh_log.read_text().splitlines() if "pr close" in line]
    assert len(closes) == 1
    assert closes[0].startswith("pr close 5 ")
    assert "--delete-branch" in closes[0]
    assert "#42" in closes[0]
    assert "v0.6.0" in closes[0]


def test_re_pin_closes_superseded_prs_on_the_existing_pr_path(tmp_path: Path) -> None:
    others = (
        '[{"number":5,"headRefName":"release-pin-v0.5.1","isCrossRepository":false},'
        '{"number":7,"headRefName":"release-pin-v0.6.0","isCrossRepository":false}]'
    )
    result, _, gh_log = _run_open_pr(tmp_path, FAKE_OPEN_PR="7", FAKE_OTHER_PINS=others)
    assert result.returncode == 0, result.stdout + result.stderr
    closes = [line for line in gh_log.read_text().splitlines() if "pr close" in line]
    assert len(closes) == 1
    assert closes[0].startswith("pr close 5 ")
    assert "#7" in closes[0]


def test_re_pin_push_auth_is_the_skills_update_actions_push_step() -> None:
    action = yaml.safe_load(
        (_GITHUB / "actions" / "skills-update" / "action.yml").read_text()
    )
    (twin,) = [
        s
        for s in action["runs"]["steps"]
        if s.get("name") == "Push with the token input"
    ]
    assert _re_pin_step("push-auth")["run"] == twin["run"]


def test_re_pin_push_auth_runs_last_before_open_pr() -> None:
    ids = [s.get("id") for s in _re_pin_job()["steps"]]
    assert ids.index("setup-node") < ids.index("push-auth")
    assert ids.index("push-auth") + 1 == ids.index("open-pr")


def test_re_pin_never_moves_the_pin_backwards(tmp_path: Path) -> None:
    result, origin, gh_log = _run_open_pr(tmp_path, tag="v0.5.0", FAKE_LATEST="v0.6.0")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "::notice::" in result.stdout
    assert "v0.5.0" in result.stdout
    assert "v0.6.0" in result.stdout
    assert "pr create" not in gh_log.read_text()
    assert "release-pin-v0.5.0" not in _git(origin, "branch", "--list")


def test_re_pin_proceeds_when_the_latest_release_is_older(tmp_path: Path) -> None:
    result, _, gh_log = _run_open_pr(tmp_path, FAKE_LATEST="v0.5.1")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "pr create" in gh_log.read_text()


def test_re_pin_compares_versions_numerically(tmp_path: Path) -> None:
    result, _, gh_log = _run_open_pr(tmp_path, tag="v0.9.0", FAKE_LATEST="v0.10.0")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "::notice::" in result.stdout
    assert "pr create" not in gh_log.read_text()


def test_re_pin_steps_read_the_tag_only_through_env() -> None:
    step = _re_pin_step("open-pr")
    assert step["env"]["TAG"] == "${{ needs.release.outputs.tag }}"
    assert step["env"]["GH_TOKEN"] == "${{ steps.token.outputs.value }}"
    assert step["env"]["BASE"] == "main"
    assert _re_pin_step("push-auth")["env"]["PUSH_TOKEN"] == (
        "${{ steps.token.outputs.value }}"
    )
    setup = _re_pin_step("setup-node")
    assert setup["uses"] == "actions/setup-node@v7"
    assert setup["with"] == {"node-version": "22"}


def test_readme_covers_the_automatic_re_pin_and_its_secrets() -> None:
    readme = " ".join(_readme().split())
    release = readme.split("## Cutting a release", 1)[1].split("## Prerequisites")[0]
    for needle in [
        "re-pin skills",
        "release-pin-vX.Y.Z",
        "auto-merge",
        "setup_skills_update_app.py --repo",
        "--no-lane",
        "gh secret list --env skills-update",
        ".deployment_branch_policy",
        "24 hours",
    ]:
        assert needle in release, needle
    assert "There is no re-pin step" not in readme
    own_repo = release.split("**In your own repo**", 1)[1]
    assert "does nothing in your repo" in " ".join(own_repo.split())
    assert "environment: skills-update" in own_repo
    drift = readme.split("## The drift check", 1)[1].split("## Cutting a release")[0]
    for needle in ["LAG (warning):", "LAG:", "IN SYNC:", "24 hours"]:
        assert needle in drift, needle
