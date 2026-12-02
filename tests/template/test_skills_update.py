"""Tests for the skills-update action: ``bump-pins.mjs`` and ``update-pr.sh``.

``bump-pins.mjs`` shells out to ``gh`` and ``npx`` found on ``PATH``; the tests
put fake executables first on ``PATH`` that record their argv and serve canned
JSON. ``update-pr.sh`` is run against a throwaway repo with a bare ``origin``;
its ``GH_CMD`` seam points at a fake ``gh`` that records calls and keeps the
open-PR state in a file.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import stat
import subprocess  # nosec B404 -- fixed argv, in-repo scripts, no shell
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from scripts.init_template import initialize

_REPO = Path(__file__).resolve().parents[2]
_ACTION = _REPO / ".github" / "actions" / "skills-update"
_BUMP = _ACTION / "bump-pins.mjs"
_UPDATE_PR = _ACTION / "update-pr.sh"
# The exact skills CLI version every skills-* action runs (see test_skills_lock.py).
_PINNED_CLI: str = json.loads(
    (_REPO / ".github" / "actions" / "skills-cli" / "package.json").read_text()
)["dependencies"]["skills"]

needs_node = pytest.mark.skipif(
    shutil.which("node") is None, reason="node is not on PATH"
)
needs_bash = pytest.mark.skipif(
    shutil.which("bash") is None, reason="bash is not on PATH"
)

_SOURCE = "acme/skills"


def _make_fake(bin_dir: Path, name: str, py_source: str) -> None:
    """Write executable ``bin_dir/name`` that runs ``py_source`` with this Python.

    A tiny ``sh`` wrapper execs the interpreter so the shebang stays short no
    matter how deep the virtualenv path is.
    """
    bin_dir.mkdir(parents=True, exist_ok=True)
    impl = bin_dir / f"{name}_impl.py"
    impl.write_text(py_source)
    wrapper = bin_dir / name
    wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{impl}" "$@"\n')
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


# --------------------------------------------------------------------------- #
# bump-pins.mjs
# --------------------------------------------------------------------------- #

_FAKE_GH_API = r"""
import json, os, sys

args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as fh:
    fh.write(json.dumps(["gh", *args]) + "\n")
cfg = json.load(open(os.environ["FAKE_CFG"]))
if cfg.get("fail_gh"):
    sys.stderr.write("gh: simulated failure\n")
    sys.exit(1)
if args[0] != "api":
    sys.exit(2)
path = args[1]
if path.endswith("/releases"):
    repo = path[len("repos/"):-len("/releases")]
    # `gh api --paginate` prints one JSON array per page, back to back.
    sys.stdout.write("".join(json.dumps(p) for p in cfg["releases"].get(repo, [[]])))
elif "/git/trees/" in path:
    repo, rest = path[len("repos/"):].split("/git/trees/")
    tag = rest.split("?")[0]
    paths = cfg["trees"][f"{repo}@{tag}"]
    tree = [{"path": p, "type": "blob"} for p in paths]
    tree.append({"path": "skills", "type": "tree"})
    sys.stdout.write(json.dumps({"tree": tree, "truncated": False}))
else:
    sys.exit(2)
"""

_FAKE_NPX = r"""
import json, os, sys

with open(os.environ["FAKE_LOG"], "a") as fh:
    fh.write(json.dumps(["npx", *sys.argv[1:]]) + "\n")
    fh.write(json.dumps(["env", os.environ.get("DISABLE_TELEMETRY", "")]) + "\n")
cfg = json.load(open(os.environ["FAKE_CFG"]))
sys.exit(cfg.get("npx_exit", 0))
"""


def _release(tag: str, *, draft: bool = False, prerelease: bool = False) -> dict:
    return {"tag_name": tag, "draft": draft, "prerelease": prerelease}


def _lock_entry(
    source: str = _SOURCE, ref: str | None = None, skill_path: str | None = None
) -> dict[str, str]:
    """Build a lock entry (write_lock defaults ``skillPath`` to skills/<name>)."""
    entry = {"source": source}
    if ref is not None:
        entry["ref"] = ref
    entry.update({"sourceType": "github", "computedHash": "0" * 8})
    if skill_path is not None:
        entry["skillPath"] = skill_path
    return entry


class _Bump:
    """A consumer repo plus fake ``gh``/``npx`` for one ``bump-pins.mjs`` run."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path / "repo"
        self.root.mkdir()
        self.bin = tmp_path / "bin"
        self.log = tmp_path / "calls.log"
        self.cfg_path = tmp_path / "cfg.json"
        self.cfg: dict[str, Any] = {"releases": {}, "trees": {}}
        _make_fake(self.bin, "gh", _FAKE_GH_API)
        _make_fake(self.bin, "npx", _FAKE_NPX)

    def install(self, name: str, skills_dir: str = ".agents/skills") -> None:
        folder = self.root / skills_dir / name
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(f"# {name}\n")

    def write_lock(self, skills: dict[str, dict[str, str]]) -> None:
        for name, entry in skills.items():
            entry.setdefault("skillPath", f"skills/{name}/SKILL.md")
        (self.root / "skills-lock.json").write_text(
            json.dumps({"version": 2, "skills": skills}, indent=2) + "\n"
        )

    def run(
        self, cli_version: str | None = _PINNED_CLI
    ) -> subprocess.CompletedProcess[str]:
        self.cfg_path.write_text(json.dumps(self.cfg))
        env = {
            **os.environ,
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "FAKE_CFG": str(self.cfg_path),
            "FAKE_LOG": str(self.log),
        }
        env.pop("DISABLE_TELEMETRY", None)
        env.pop("SKILLS_CLI_VERSION", None)
        if cli_version is not None:
            env["SKILLS_CLI_VERSION"] = cli_version
        return subprocess.run(  # nosec B603 B607
            ["node", str(_BUMP), "--root", str(self.root)],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )

    def calls(self, tool: str) -> list[list[str]]:
        if not self.log.exists():
            return []
        rows = [json.loads(line) for line in self.log.read_text().splitlines()]
        return [r[1:] for r in rows if r[0] == tool]


@pytest.fixture
def bump(tmp_path: Path) -> _Bump:
    return _Bump(tmp_path)


@needs_node
def test_bumps_to_newest_stable_semver(bump: _Bump) -> None:
    bump.install("alpha")
    bump.write_lock({"alpha": _lock_entry(ref="v0.1.0")})
    bump.cfg["releases"][_SOURCE] = [
        [
            _release("v0.1.0"),
            _release("v0.2.0"),
            _release("v0.3.0-rc.1", prerelease=True),
            _release("v0.9.0", draft=True),
            _release("nightly"),
        ]
    ]
    bump.cfg["trees"][f"{_SOURCE}@v0.2.0"] = ["skills/alpha/SKILL.md"]
    result = bump.run()
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "bumped": [
            {
                "name": "alpha",
                "source": _SOURCE,
                "from": "v0.1.0",
                "to": "v0.2.0",
                "notes_url": f"https://github.com/{_SOURCE}/releases/tag/v0.2.0",
            }
        ],
        "available": [],
        "removed": [],
        "no_releases": [],
    }
    assert bump.calls("npx") == [
        [
            "-y",
            f"skills@{_PINNED_CLI}",
            "add",
            f"{_SOURCE}#v0.2.0",
            "--skill",
            "alpha",
            "-a",
            "universal",
            "-y",
        ]
    ]
    assert bump.calls("env") == [["1"]]  # DISABLE_TELEMETRY=1 reaches the CLI


@needs_node
def test_releases_are_read_across_pages_and_compared_numerically(
    bump: _Bump,
) -> None:
    bump.install("alpha")
    bump.write_lock({"alpha": _lock_entry(ref="v0.9.0")})
    bump.cfg["releases"][_SOURCE] = [
        [_release("v0.9.0"), _release("v0.10.0")],
        [_release("v0.2.0")],
    ]
    bump.cfg["trees"][f"{_SOURCE}@v0.10.0"] = ["skills/alpha/SKILL.md"]
    result = bump.run()
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["bumped"][0]["to"] == "v0.10.0"
    assert bump.calls("gh")[0] == ["api", f"repos/{_SOURCE}/releases", "--paginate"]


@needs_node
def test_already_on_newest_release_does_nothing(bump: _Bump) -> None:
    bump.install("alpha")
    bump.write_lock({"alpha": _lock_entry(ref="v0.2.0")})
    bump.cfg["releases"][_SOURCE] = [[_release("v0.2.0"), _release("v0.1.0")]]
    result = bump.run()
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "bumped": [],
        "available": [],
        "removed": [],
        "no_releases": [],
    }
    assert bump.calls("npx") == []


@needs_node
def test_leaves_branch_tracking_entries_alone(bump: _Bump) -> None:
    bump.install("alpha")
    bump.install("beta")
    bump.write_lock(
        {"alpha": _lock_entry(), "beta": _lock_entry(source="acme/other", ref="main")}
    )
    result = bump.run()
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["bumped"] == []
    assert bump.calls("npx") == []
    assert bump.calls("gh") == []  # nothing tag-pinned, nothing to look up


@needs_node
def test_source_without_releases_is_reported(bump: _Bump) -> None:
    bump.install("alpha")
    bump.write_lock({"alpha": _lock_entry(ref="v0.1.0")})
    bump.cfg["releases"][_SOURCE] = [[_release("nightly"), _release("v1.0.0-rc.1")]]
    result = bump.run()
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["no_releases"] == [_SOURCE]
    assert summary["bumped"] == []
    assert bump.calls("npx") == []
    # Shown in the run even when no PR opens (stdout stays pure JSON).
    (warning,) = [ln for ln in result.stderr.splitlines() if "::warning::" in ln]
    assert warning.startswith("::warning::") and _SOURCE in warning


@needs_node
def test_new_upstream_skill_listed_as_available_not_installed(bump: _Bump) -> None:
    bump.install("alpha")
    bump.write_lock({"alpha": _lock_entry(ref="v0.1.0")})
    bump.cfg["releases"][_SOURCE] = [[_release("v0.1.0"), _release("v0.2.0")]]
    bump.cfg["trees"][f"{_SOURCE}@v0.2.0"] = [
        "skills/alpha/SKILL.md",
        "skills/alpha/references/notes.md",
        "skills/newcomer/SKILL.md",
    ]
    result = bump.run()
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["available"] == [{"source": _SOURCE, "name": "newcomer"}]
    (npx,) = bump.calls("npx")
    assert "newcomer" not in npx  # not installed on the user's behalf


@needs_node
def test_removed_upstream_skill_kept_and_flagged(bump: _Bump) -> None:
    bump.install("alpha")
    bump.install("gone")
    bump.write_lock(
        {"alpha": _lock_entry(ref="v0.1.0"), "gone": _lock_entry(ref="v0.1.0")}
    )
    bump.cfg["releases"][_SOURCE] = [[_release("v0.1.0"), _release("v0.2.0")]]
    bump.cfg["trees"][f"{_SOURCE}@v0.2.0"] = ["skills/alpha/SKILL.md"]
    result = bump.run()
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["removed"] == [{"name": "gone", "source": _SOURCE}]
    assert [b["name"] for b in summary["bumped"]] == ["alpha"]
    (npx,) = bump.calls("npx")
    assert npx.count("--skill") == 1 and "gone" not in npx
    assert (bump.root / ".agents/skills/gone/SKILL.md").exists()  # kept on disk
    # Shown in the run even when no PR opens (stdout stays pure JSON).
    (warning,) = [ln for ln in result.stderr.splitlines() if "::warning::" in ln]
    assert warning.startswith("::warning::")
    assert "gone" in warning and _SOURCE in warning and "v0.2.0" in warning


@needs_node
def test_nested_fixture_skill_md_is_not_listed_as_available(bump: _Bump) -> None:
    bump.install("alpha")
    bump.write_lock({"alpha": _lock_entry(ref="v0.1.0")})
    bump.cfg["releases"][_SOURCE] = [[_release("v0.2.0")]]
    bump.cfg["trees"][f"{_SOURCE}@v0.2.0"] = [
        "skills/alpha/SKILL.md",
        "skills/alpha/examples/inner/SKILL.md",  # nested below a skill
        "tests/fixtures/demo-skill/SKILL.md",  # a fixture elsewhere in the repo
        "SKILL.md",
        "skills/real-new/SKILL.md",
    ]
    result = bump.run()
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["available"] == [
        {"source": _SOURCE, "name": "real-new"}
    ]


@needs_node
def test_skill_roots_come_from_the_installed_skill_paths(bump: _Bump) -> None:
    bump.install("alpha")
    bump.write_lock(
        {"alpha": _lock_entry(ref="v0.1.0", skill_path=".agents/skills/alpha/SKILL.md")}
    )
    bump.cfg["releases"][_SOURCE] = [[_release("v0.2.0")]]
    bump.cfg["trees"][f"{_SOURCE}@v0.2.0"] = [
        ".agents/skills/alpha/SKILL.md",
        ".agents/skills/newcomer/SKILL.md",
        "skills/elsewhere/SKILL.md",  # not under the installed skills' root
    ]
    result = bump.run()
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["available"] == [{"source": _SOURCE, "name": "newcomer"}]
    assert [b["name"] for b in summary["bumped"]] == ["alpha"]


@needs_node
def test_same_named_skill_at_another_path_does_not_count_as_installed(
    bump: _Bump,
) -> None:
    bump.install("alpha")
    bump.write_lock({"alpha": _lock_entry(ref="v0.1.0")})
    bump.cfg["releases"][_SOURCE] = [[_release("v0.2.0")]]
    # Upstream moved alpha: only a same-named skill under a different root remains.
    bump.cfg["trees"][f"{_SOURCE}@v0.2.0"] = ["legacy/alpha/SKILL.md"]
    result = bump.run()
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["removed"] == [{"name": "alpha", "source": _SOURCE}]
    assert summary["available"] == []
    assert summary["bumped"] == []
    assert bump.calls("npx") == []


@needs_node
def test_pinned_entry_without_skill_path_is_an_error(bump: _Bump) -> None:
    bump.install("alpha")
    entry = _lock_entry(ref="v0.1.0")
    bump.write_lock({"alpha": entry})
    lock = json.loads((bump.root / "skills-lock.json").read_text())
    del lock["skills"]["alpha"]["skillPath"]
    (bump.root / "skills-lock.json").write_text(json.dumps(lock))
    result = bump.run()
    assert result.returncode != 0
    assert "skillPath" in result.stderr


@needs_node
def test_one_cli_call_per_source_with_every_installed_skill(bump: _Bump) -> None:
    for name in ("alpha", "beta"):
        bump.install(name)
    bump.write_lock(
        {"alpha": _lock_entry(ref="v0.1.0"), "beta": _lock_entry(ref="v0.1.0")}
    )
    bump.cfg["releases"][_SOURCE] = [[_release("v0.2.0")]]
    bump.cfg["trees"][f"{_SOURCE}@v0.2.0"] = [
        "skills/alpha/SKILL.md",
        "skills/beta/SKILL.md",
    ]
    result = bump.run()
    assert result.returncode == 0, result.stderr
    (npx,) = bump.calls("npx")
    assert npx == [
        "-y",
        f"skills@{_PINNED_CLI}",
        "add",
        f"{_SOURCE}#v0.2.0",
        "--skill",
        "alpha",
        "--skill",
        "beta",
        "-a",
        "universal",
        "-y",
    ]
    assert [b["name"] for b in json.loads(result.stdout)["bumped"]] == ["alpha", "beta"]


@needs_node
def test_claude_code_agent_when_skills_live_under_dot_claude(bump: _Bump) -> None:
    bump.install("alpha", skills_dir=".claude/skills")
    bump.write_lock({"alpha": _lock_entry(ref="v0.1.0")})
    bump.cfg["releases"][_SOURCE] = [[_release("v0.2.0")]]
    bump.cfg["trees"][f"{_SOURCE}@v0.2.0"] = ["skills/alpha/SKILL.md"]
    result = bump.run()
    assert result.returncode == 0, result.stderr
    (npx,) = bump.calls("npx")
    assert npx[npx.index("-a") + 1] == "claude-code"


@needs_node
def test_failed_gh_call_exits_non_zero_with_message(bump: _Bump) -> None:
    bump.install("alpha")
    bump.write_lock({"alpha": _lock_entry(ref="v0.1.0")})
    bump.cfg["fail_gh"] = True
    result = bump.run()
    assert result.returncode != 0
    assert "gh" in result.stderr and "simulated failure" in result.stderr
    assert result.stdout.strip() == ""


@needs_node
def test_failed_npx_call_exits_non_zero_with_message(bump: _Bump) -> None:
    bump.install("alpha")
    bump.write_lock({"alpha": _lock_entry(ref="v0.1.0")})
    bump.cfg["releases"][_SOURCE] = [[_release("v0.2.0")]]
    bump.cfg["trees"][f"{_SOURCE}@v0.2.0"] = ["skills/alpha/SKILL.md"]
    bump.cfg["npx_exit"] = 3
    result = bump.run()
    assert result.returncode != 0
    assert "npx" in result.stderr


# --------------------------------------------------------------------------- #
# update-pr.sh
# --------------------------------------------------------------------------- #

_FAKE_GH_PR = r"""
import json, os, sys

args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as fh:
    fh.write(json.dumps(args) + "\n")
state = os.environ["FAKE_PR_STATE"]  # exists <=> an open PR exists (holds its number)
body = state + ".body"


def flag(name):
    return args[args.index(name) + 1] if name in args else None


cross = state + ".cross"  # a fork's open PR from a same-named branch (number inside)

if args[:2] == ["pr", "list"]:
    if os.path.exists(state):
        sys.stdout.write(open(state).read().strip() + "\n")
    elif os.path.exists(cross) and "isCrossRepository" not in flag("--jq"):
        # Only a --jq that filters on isCrossRepository hides the fork's PR.
        sys.stdout.write(open(cross).read().strip() + "\n")
elif args[:2] == ["pr", "create"]:
    open(state, "w").write("7\n")
    open(body, "w").write(flag("--body") or "")
elif args[:2] == ["pr", "edit"]:
    if "--add-label" in args and os.environ.get("FAKE_GH_FAIL_LABEL"):
        sys.stderr.write("could not add label: not found\n")
        sys.exit(1)
    if "--body" in args:
        open(body, "w").write(flag("--body") or "")
elif args[:2] == ["pr", "close"]:
    if os.path.exists(state):
        os.remove(state)
elif args[:2] == ["pr", "merge"]:
    if os.environ.get("FAKE_GH_FAIL_MERGE"):
        sys.stderr.write("auto-merge is not allowed\n")
        sys.exit(1)
else:
    sys.stderr.write("unexpected gh call: %r\n" % (args,))
    sys.exit(2)
"""

_SUMMARY = {
    "bumped": [
        {
            "name": "alpha",
            "source": _SOURCE,
            "from": "v0.1.0",
            "to": "v0.2.0",
            "notes_url": f"https://github.com/{_SOURCE}/releases/tag/v0.2.0",
        }
    ],
    "available": [{"source": _SOURCE, "name": "newcomer"}],
    "removed": [{"name": "gone", "source": _SOURCE}],
    "no_releases": ["acme/quiet"],
}


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(  # nosec B603 B607
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
    ).stdout.strip()


class _Helper:
    """A work tree with a bare ``origin`` and a fake ``gh`` for ``update-pr.sh``."""

    branch = "skills-update"

    def __init__(self, tmp_path: Path) -> None:
        self.origin = tmp_path / "origin.git"
        self.work = tmp_path / "work"
        self.log = tmp_path / "gh.log"
        self.pushes = tmp_path / "pushes.log"
        self.state = tmp_path / "pr-state"
        self.gh = tmp_path / "bin" / "gh"
        _make_fake(tmp_path / "bin", "gh", _FAKE_GH_PR)
        subprocess.run(  # nosec B603 B607
            ["git", "init", "-q", "--bare", "-b", "main", str(self.origin)],
            check=True,
        )
        hook = self.origin / "hooks" / "pre-receive"
        hook.write_text(f'#!/bin/sh\necho push >> "{self.pushes}"\n')
        hook.chmod(0o755)
        subprocess.run(  # nosec B603 B607
            ["git", "clone", "-q", str(self.origin), str(self.work)],
            check=True,
            capture_output=True,
        )
        for key, value in (
            ("user.name", "Test"),
            ("user.email", "test@example.com"),
            ("commit.gpgsign", "false"),
        ):
            _git(self.work, "config", key, value)
        _git(self.work, "symbolic-ref", "HEAD", "refs/heads/main")
        (self.work / "skills-lock.json").write_text('{"version": 1, "skills": {}}\n')
        skill = self.work / ".agents" / "skills" / "alpha"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("# alpha v1\n")
        _git(self.work, "add", "-A")
        _git(self.work, "commit", "-q", "-m", "base")
        _git(self.work, "push", "-q", "origin", "main")
        self.pushes.unlink()  # count only the helper's pushes, not the seed push
        self.rebuild_branch()

    def rebuild_branch(self) -> None:
        """Do what the action does before the helper: branch off ``origin/main``."""
        _git(self.work, "fetch", "-q", "origin", "main")
        subprocess.run(  # nosec B603 B607 -- a missing remote branch is fine
            ["git", "fetch", "-q", "origin", self.branch],
            cwd=self.work,
            capture_output=True,
            check=False,
        )
        _git(self.work, "checkout", "-q", "-B", self.branch, "origin/main")

    def make_drift(self, text: str = "# alpha v2\n") -> None:
        (self.work / ".agents/skills/alpha/SKILL.md").write_text(text)

    def run(
        self,
        summary: dict[str, Any] | str | None = None,
        **env_overrides: str,
    ) -> subprocess.CompletedProcess[str]:
        if summary is None:
            summary = _SUMMARY
        env = {
            **os.environ,
            "BRANCH": self.branch,
            "BASE": "main",
            "GH_CMD": str(self.gh),
            "PR_LABELS": "dependencies",
            "SKILLS_UPDATE_SUMMARY": (
                summary if isinstance(summary, str) else json.dumps(summary)
            ),
            "FAKE_LOG": str(self.log),
            "FAKE_PR_STATE": str(self.state),
            **env_overrides,
        }
        return subprocess.run(  # nosec B603 B607
            ["bash", str(_UPDATE_PR)],
            cwd=self.work,
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )

    def gh_calls(self, *prefix: str) -> list[list[str]]:
        if not self.log.exists():
            return []
        rows = [json.loads(line) for line in self.log.read_text().splitlines()]
        return [r for r in rows if r[: len(prefix)] == list(prefix)]

    def origin_sha(self) -> str:
        return _git(self.origin, "rev-parse", f"refs/heads/{self.branch}")

    def push_count(self) -> int:
        if not self.pushes.exists():
            return 0
        return len(self.pushes.read_text().splitlines())

    def remote_branch_exists(self) -> bool:
        probe = subprocess.run(  # nosec B603 B607
            ["git", "rev-parse", "--verify", "-q", f"refs/heads/{self.branch}"],
            cwd=self.origin,
            capture_output=True,
            check=False,
        )
        return probe.returncode == 0

    def pr_body(self) -> str:
        return Path(str(self.state) + ".body").read_text()


@pytest.fixture
def helper(tmp_path: Path) -> _Helper:
    return _Helper(tmp_path)


@needs_bash
@needs_node
def test_no_drift_exits_0_without_push(helper: _Helper) -> None:
    result = helper.run()
    assert result.returncode == 0, result.stderr
    assert "No skill drift" in result.stdout + result.stderr
    assert helper.push_count() == 0
    assert not helper.remote_branch_exists()
    assert helper.gh_calls("pr", "create") == []
    assert helper.gh_calls("pr", "merge") == []


@needs_bash
@needs_node
def test_no_drift_closes_stale_update_pr(helper: _Helper) -> None:
    helper.state.write_text("7\n")
    result = helper.run()
    assert result.returncode == 0, result.stderr
    (close,) = helper.gh_calls("pr", "close")
    assert close[2] == "7"
    assert "--comment" in close and close[close.index("--comment") + 1].strip()
    assert helper.push_count() == 0
    assert helper.gh_calls("pr", "create") == []
    assert not helper.state.exists()


@needs_bash
@needs_node
def test_first_run_pushes_creates_pr_and_enables_auto_merge(helper: _Helper) -> None:
    helper.make_drift()
    result = helper.run()
    assert result.returncode == 0, result.stderr
    assert helper.push_count() == 1
    assert helper.remote_branch_exists()
    (create,) = helper.gh_calls("pr", "create")
    assert create[create.index("--title") + 1] == "Update agent skills"
    assert create[create.index("--head") + 1] == "skills-update"
    assert create[create.index("--base") + 1] == "main"
    assert helper.gh_calls("pr", "edit", "7", "--add-label", "dependencies")
    assert helper.gh_calls("pr", "merge") == [
        [
            "pr",
            "merge",
            "7",
            "--auto",
            "--squash",
            "--match-head-commit",
            helper.origin_sha(),
        ]
    ]
    # The commit holds exactly the drift, on top of origin/main.
    assert _git(helper.work, "rev-parse", "HEAD^") == _git(
        helper.work, "rev-parse", "origin/main"
    )
    assert _git(
        helper.origin, "show", f"{helper.branch}:.agents/skills/alpha/SKILL.md"
    ) == ("# alpha v2")


@needs_bash
@needs_node
def test_second_identical_run_reuses_pr_and_skips_push_and_auto_merge(
    helper: _Helper,
) -> None:
    helper.make_drift()
    assert helper.run().returncode == 0
    helper.log.unlink()
    # The next night: rebuild from origin/main, redo the same update.
    helper.rebuild_branch()
    helper.make_drift()
    result = helper.run()
    assert result.returncode == 0, result.stderr
    assert helper.push_count() == 1  # still just the first run's push
    assert helper.gh_calls("pr", "create") == []
    assert helper.gh_calls("pr", "merge") == []
    edits = helper.gh_calls("pr", "edit", "7", "--body")
    assert len(edits) == 1  # the body is refreshed on the existing PR


@needs_bash
@needs_node
def test_changed_drift_force_pushes_and_re_enables_auto_merge(helper: _Helper) -> None:
    helper.make_drift()
    assert helper.run().returncode == 0
    helper.log.unlink()
    helper.rebuild_branch()
    helper.make_drift("# alpha v3\n")
    result = helper.run()
    assert result.returncode == 0, result.stderr
    assert helper.push_count() == 2
    assert helper.gh_calls("pr", "create") == []
    assert helper.gh_calls("pr", "merge") == [
        [
            "pr",
            "merge",
            "7",
            "--auto",
            "--squash",
            "--match-head-commit",
            helper.origin_sha(),
        ]
    ]


@needs_bash
@needs_node
def test_create_on_an_already_current_branch_matches_the_remote_sha(
    helper: _Helper,
) -> None:
    helper.make_drift()
    assert helper.run().returncode == 0
    helper.state.unlink()  # the PR was closed by hand; the branch is still current
    helper.log.unlink()
    helper.rebuild_branch()
    helper.make_drift()
    # A different commit date makes the re-made commit's SHA differ from the remote's.
    old = "2001-01-01T00:00:00Z"
    result = helper.run(GIT_AUTHOR_DATE=old, GIT_COMMITTER_DATE=old)
    local_head = _git(helper.work, "rev-parse", "HEAD")
    assert result.returncode == 0, result.stderr
    assert helper.push_count() == 1  # not pushed again
    assert len(helper.gh_calls("pr", "create")) == 1
    (merge,) = helper.gh_calls("pr", "merge")
    assert merge[merge.index("--match-head-commit") + 1] == helper.origin_sha()
    assert helper.origin_sha() != local_head


@needs_bash
@needs_node
def test_auto_merge_failure_fails_the_run(helper: _Helper) -> None:
    helper.make_drift()
    result = helper.run(FAKE_GH_FAIL_MERGE="1")
    assert result.returncode == 1
    out = result.stdout + result.stderr
    assert "::error::" in out and "Allow auto-merge" in out
    assert "then run: gh pr merge 7 --auto --squash" in out


@needs_bash
@needs_node
def test_missing_label_does_not_block_pr(helper: _Helper) -> None:
    helper.make_drift()
    result = helper.run(FAKE_GH_FAIL_LABEL="1")
    assert result.returncode == 0, result.stderr
    assert "::warning::" in result.stdout + result.stderr
    assert len(helper.gh_calls("pr", "create")) == 1
    assert helper.gh_calls("pr", "merge")  # auto-merge still enabled


@needs_bash
@needs_node
def test_labels_are_not_passed_to_pr_create(helper: _Helper) -> None:
    helper.make_drift()
    helper.run(PR_LABELS="dependencies skills")
    (create,) = helper.gh_calls("pr", "create")
    assert "--label" not in create
    assert helper.gh_calls("pr", "edit", "7", "--add-label", "skills")


@needs_bash
@needs_node
def test_body_says_auto_merge_is_on(helper: _Helper) -> None:
    helper.make_drift()
    result = helper.run()
    assert result.returncode == 0, result.stderr
    body = helper.pr_body()
    assert "auto-merge" in body.lower()
    assert "never merges itself" not in body


@needs_bash
@needs_node
def test_body_lists_bumps_available_and_removed(helper: _Helper) -> None:
    helper.make_drift()
    result = helper.run()
    assert result.returncode == 0, result.stderr
    body = helper.pr_body()
    assert "Bumped" in body
    assert "`alpha`" in body and "v0.1.0 → v0.2.0" in body
    assert f"https://github.com/{_SOURCE}/releases/tag/v0.2.0" in body
    assert "Available, not installed" in body and "`newcomer`" in body
    assert "Removed upstream (kept)" in body and "`gone`" in body
    assert "No releases found" in body and "acme/quiet" in body
    assert "Auto-merge is on" in body
    assert "latest `main`" in body


@needs_bash
@needs_node
@pytest.mark.parametrize("summary", ["", "{}"])
def test_body_without_summary_has_only_the_fixed_text(
    helper: _Helper, summary: str
) -> None:
    helper.make_drift()
    result = helper.run(summary=summary)
    assert result.returncode == 0, result.stderr
    body = helper.pr_body()
    assert "Auto-merge is on" in body
    for heading in ("Bumped", "Available", "Removed", "No releases"):
        assert heading not in body


@needs_bash
@needs_node
def test_existing_pr_body_is_refreshed(helper: _Helper) -> None:
    helper.state.write_text("7\n")
    helper.make_drift()
    result = helper.run()
    assert result.returncode == 0, result.stderr
    assert helper.gh_calls("pr", "create") == []
    assert "`alpha`" in helper.pr_body()


@needs_bash
@needs_node
def test_a_forks_pr_is_not_mistaken_for_the_update_pr(helper: _Helper) -> None:
    Path(str(helper.state) + ".cross").write_text("9\n")
    helper.make_drift()
    result = helper.run()
    assert result.returncode == 0, result.stderr
    (create,) = helper.gh_calls("pr", "create")  # its own PR is created
    assert create[create.index("--head") + 1] == "skills-update"
    for call in helper.gh_calls("pr"):
        assert "9" not in call  # the fork's PR is never edited or closed
    listing, *_ = helper.gh_calls("pr", "list")
    assert "number,isCrossRepository" in listing


@needs_bash
@needs_node
def test_a_forks_pr_is_not_closed_when_there_is_no_drift(helper: _Helper) -> None:
    Path(str(helper.state) + ".cross").write_text("9\n")
    result = helper.run()
    assert result.returncode == 0, result.stderr
    assert helper.gh_calls("pr", "close") == []
    assert helper.gh_calls("pr", "edit") == []


@needs_bash
@needs_node
def test_precondition_head_must_be_the_update_branch(helper: _Helper) -> None:
    _git(helper.work, "checkout", "-q", "main")
    result = helper.run()
    assert result.returncode == 1
    assert "skills-update" in result.stderr


@needs_bash
@needs_node
def test_precondition_base_must_be_fetched(helper: _Helper) -> None:
    result = helper.run(BASE="nope")
    assert result.returncode == 1
    assert "origin/nope" in result.stderr


@needs_bash
@needs_node
def test_invalid_summary_json_is_an_error(helper: _Helper) -> None:
    helper.make_drift()
    result = helper.run(summary="not json")
    assert result.returncode == 1
    assert "SKILLS_UPDATE_SUMMARY" in result.stderr


# --------------------------------------------------------------------------- #
# action.yml wiring
# --------------------------------------------------------------------------- #


def test_action_is_a_composite_with_the_documented_inputs() -> None:
    text = (_ACTION / "action.yml").read_text()
    assert "using: composite" in text
    inputs = yaml.safe_load(text)["inputs"]
    assert set(inputs) == {"token", "branch", "base", "labels"}
    assert 'npx -y "skills@${SKILLS_CLI_VERSION}" update -p -y' in text
    assert "skills@latest" not in text
    assert 'DISABLE_TELEMETRY: "1"' in text
    assert "uses: actions/checkout" not in text  # the caller checks the repo out


@needs_node
@pytest.mark.parametrize("version", [None, "latest", "1.8", "^1.8.1"])
def test_bump_refuses_to_run_without_an_exact_cli_version(
    tmp_path: Path, version: str | None
) -> None:
    bump = _Bump(tmp_path)
    bump.install("alpha")
    bump.write_lock({"alpha": {"source": _SOURCE, "ref": "v0.1.0"}})
    result = bump.run(cli_version=version)
    assert result.returncode != 0
    assert "SKILLS_CLI_VERSION" in result.stderr
    assert bump.calls("npx") == [] and bump.calls("gh") == []


def test_action_stages_the_cli_pin_before_the_checkout() -> None:
    steps = _steps()
    stage = steps[0]
    assert "skills-cli/package.json" in stage["run"]
    assert "SKILLS_CLI_VERSION=" in stage["run"] and "$GITHUB_ENV" in stage["run"]
    # Read from the action's own files, before the work tree is replaced.
    assert stage is steps[_step_index('cp "$GITHUB_ACTION_PATH/bump-pins.mjs"')]
    assert _step_index("checkout -B") > 0


@needs_bash
def test_action_stage_step_exports_the_pinned_version(tmp_path: Path) -> None:
    """Run the staging step's script against a copy of the action folders."""
    actions = tmp_path / "actions"
    shutil.copytree(_ACTION, actions / "skills-update")
    shutil.copytree(_ACTION.parent / "skills-cli", actions / "skills-cli")
    runner_temp, env_file = tmp_path / "temp", tmp_path / "env"
    runner_temp.mkdir()
    env_file.touch()
    result = subprocess.run(  # nosec B603 B607
        ["bash", "-c", _steps()[0]["run"]],
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "GITHUB_ACTION_PATH": str(actions / "skills-update"),
            "RUNNER_TEMP": str(runner_temp),
            "GITHUB_ENV": str(env_file),
        },
    )
    assert result.returncode == 0, result.stderr
    assert env_file.read_text() == f"SKILLS_CLI_VERSION={_PINNED_CLI}\n"
    assert (runner_temp / "skills_bump_pins.mjs").is_file()


def _steps() -> list[dict[str, Any]]:
    action = yaml.safe_load((_ACTION / "action.yml").read_text())
    steps: list[dict[str, Any]] = action["runs"]["steps"]
    return steps


_BUMP_RUN = 'node "$RUNNER_TEMP/skills_bump_pins.mjs"'
_HELPER_RUN = 'bash "$RUNNER_TEMP/skills_update_pr.sh"'


def _step_index(fragment: str) -> int:
    (index,) = [i for i, s in enumerate(_steps()) if fragment in s["run"]]
    return index


def test_both_scripts_are_staged_before_the_checkout_and_run_from_there() -> None:
    steps = _steps()
    staging = _step_index('cp "$GITHUB_ACTION_PATH/bump-pins.mjs"')
    staged = steps[staging]["run"]
    assert 'cp "$GITHUB_ACTION_PATH/update-pr.sh" "$RUNNER_TEMP/' in staged
    assert 'cp "$GITHUB_ACTION_PATH/bump-pins.mjs" "$RUNNER_TEMP/' in staged
    checkout = _step_index("git checkout -B")
    assert staging < checkout
    bump = steps[_step_index("--root .")]["run"]
    assert 'node "$RUNNER_TEMP/skills_bump_pins.mjs"' in bump
    helper = steps[_step_index('bash "$RUNNER_TEMP/skills_update_pr.sh"')]["run"]
    assert helper.strip() == 'bash "$RUNNER_TEMP/skills_update_pr.sh"'
    # Nothing runs a script straight from the action dir (it may not survive the checkout).
    for step in steps[checkout:]:
        assert "$GITHUB_ACTION_PATH" not in step["run"]


def test_the_push_credential_comes_from_the_token_input() -> None:
    steps = _steps()
    index = _step_index("extraheader")
    step = steps[index]
    assert step["env"]["PUSH_TOKEN"] == "${{ inputs.token }}"
    assert "inputs.token" not in step["run"]  # reaches the script only via env
    assert "::add-mask::" in step["run"]
    assert "set -x" not in step["run"]
    helper = _step_index('bash "$RUNNER_TEMP/skills_update_pr.sh"')
    # Written to .git/config only after both npx steps, right before the helper.
    assert index == helper - 1
    assert _step_index("skills@${SKILLS_CLI_VERSION}") < index
    assert _step_index(_BUMP_RUN) < index
    assert steps[-1]["env"]["GH_TOKEN"] == "${{ inputs.token }}"  # gh uses it too


def test_the_token_input_never_reaches_the_npx_steps() -> None:
    steps = _steps()
    credential = _step_index("extraheader")
    holders = [i for i, s in enumerate(steps) if "inputs.token" in yaml.safe_dump(s)]
    # Only the push-credential step and the PR helper see the chosen token; the
    # third-party `npx skills` steps get the job's own token (public reads).
    assert holders == [credential, _step_index(_HELPER_RUN)]
    for step in steps[:credential]:
        assert "inputs.token" not in yaml.safe_dump(step), step["name"]
    for fragment in (_BUMP_RUN, "skills@${SKILLS_CLI_VERSION}"):
        env = steps[_step_index(fragment)]["env"]
        assert env["GITHUB_TOKEN"] == "${{ github.token }}", fragment
        assert env.get("GH_TOKEN", "${{ github.token }}") == "${{ github.token }}"
    assert steps[_step_index(_BUMP_RUN)]["env"]["GH_TOKEN"] == ("${{ github.token }}")


@needs_bash
def test_the_push_credential_step_replaces_the_checkouts_auth_header(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    key = "http.https://github.com/.extraheader"
    _git(repo, "config", "--local", key, "AUTHORIZATION: basic CHECKOUT-CREDENTIAL")
    script = _steps()[_step_index("extraheader")]["run"]
    token = "tok-SECRET-123"
    env = {**os.environ, "PUSH_TOKEN": token}
    env.pop("GITHUB_SERVER_URL", None)
    result = subprocess.run(  # nosec B603 B607
        ["bash", "-euo", "pipefail", "-c", script],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    raw = subprocess.run(  # nosec B603 B607 -- not stripped: the first value is ""
        ["git", "config", "--local", "--get-all", key],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    headers = raw.removesuffix("\n").split("\n")
    expected = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    assert headers == ["", f"AUTHORIZATION: basic {expected}"]
    assert "CHECKOUT-CREDENTIAL" not in " ".join(headers)
    # The token is only ever printed inside ::add-mask:: commands.
    shown = [ln for ln in result.stdout.splitlines() if token in ln]
    assert shown and all(ln.startswith("::add-mask::") for ln in shown)
    assert token not in result.stderr


# --------------------------------------------------------------------------- #
# skills-update.yml: the nightly caller workflow and its token path
# --------------------------------------------------------------------------- #

_WORKFLOWS = _REPO / ".github" / "workflows"
_NOT_TEMPLATE = "steps.template.outputs.is_template != 'true'"


def _workflow_at(path: Path) -> dict[Any, Any]:
    data = yaml.safe_load(path.read_text())
    assert isinstance(data, dict)
    data["on"] = data.pop(True, data.get("on"))  # YAML 1.1 reads a bare `on:` as True
    return data


def _workflow(name: str) -> dict[Any, Any]:
    return _workflow_at(_WORKFLOWS / name)


def _caller_steps() -> list[dict[str, Any]]:
    (job,) = _workflow("skills-update.yml")["jobs"].values()
    steps: list[dict[str, Any]] = job["steps"]
    return steps


def _caller_step(step_id: str) -> dict[str, Any]:
    return next(s for s in _caller_steps() if s.get("id") == step_id)


def test_update_workflow_triggers_and_permissions() -> None:
    wf = _workflow("skills-update.yml")
    assert set(wf["on"]) == {"schedule", "workflow_dispatch", "push"}
    (entry,) = wf["on"]["schedule"]
    assert len(str(entry["cron"]).split()) == 5
    (job,) = wf["jobs"].values()
    # The job token only reads (checkout, fetch, the npx steps); the App/PAT
    # token passed as the action's `token` input does every write (#99).
    assert job["permissions"] == {"contents": "read"}
    assert wf["env"]["DISABLE_TELEMETRY"] == "1"
    assert wf["concurrency"] == {"group": "skills-update", "cancel-in-progress": False}


def test_update_workflow_reruns_when_main_changes_the_skills() -> None:
    """Re-run on a merge to main that changes the skills.

    A merge that already lands the updates then closes the stale PR within
    minutes, not at the next nightly run (the no-drift path closes it).
    """
    push = _workflow("skills-update.yml")["on"]["push"]
    assert push["branches"] == ["main"]
    # Only the lock: every vendored-skill update rewrites it, while a consumer's
    # own in-repo skills share `.agents/skills/` and must not wake this job.
    assert push["paths"] == ["skills-lock.json"]


def test_update_workflow_skips_template() -> None:
    (job,) = _workflow("skills-update.yml")["jobs"].values()
    # A job-level `if:` is evaluated before checkout, on an empty workspace, so the
    # template test is a step output after checkout and gates every later step.
    assert "if" not in job
    steps = _caller_steps()
    assert steps[0]["uses"].startswith("actions/checkout@")
    assert steps[0]["with"]["fetch-depth"] == 0
    probe = _caller_step("template")
    assert steps.index(probe) == 1
    assert "scripts/init_template.py" in probe["run"]
    assert "is_template=" in probe["run"] and "GITHUB_OUTPUT" in probe["run"]
    for step in steps[2:]:
        assert step["if"].startswith(_NOT_TEMPLATE), step


def _secret_uses(node: Any, found: list[str] | None = None) -> list[str]:
    """Every ``secrets.<NAME>`` reference in ``node`` (any nesting)."""
    found = [] if found is None else found
    if isinstance(node, dict):
        for value in node.values():
            _secret_uses(value, found)
    elif isinstance(node, list):
        for value in node:
            _secret_uses(value, found)
    elif isinstance(node, str):
        found.extend(re.findall(r"secrets\.([A-Z_]+)", node))
    return found


def test_update_workflow_token_precedence() -> None:
    wf = _workflow("skills-update.yml")
    (job,) = wf["jobs"].values()
    # No secret in workflow or job env: the third-party `npx skills` in the
    # action would otherwise run with the App key / PAT in its environment.
    assert not _secret_uses(wf["env"]) and not _secret_uses(job.get("env", {}))

    steps = _caller_steps()
    probe = _caller_step("secrets")
    app = _caller_step("app")
    pick = _caller_step("token")
    assert steps.index(probe) < steps.index(app) < steps.index(pick)

    assert probe["env"] == {
        "APP_CLIENT_ID": "${{ secrets.SKILLS_UPDATE_APP_CLIENT_ID }}",
        "APP_KEY": "${{ secrets.SKILLS_UPDATE_APP_PRIVATE_KEY }}",
        "PAT": "${{ secrets.SKILLS_UPDATE_TOKEN }}",
    }
    assert "create-github-app-token" in app["uses"]
    assert "steps.secrets.outputs.has_app == 'true'" in app["if"]
    assert app["with"] == {
        "client-id": "${{ secrets.SKILLS_UPDATE_APP_CLIENT_ID }}",
        "private-key": "${{ secrets.SKILLS_UPDATE_APP_PRIVATE_KEY }}",
        "permission-contents": "write",
        "permission-pull-requests": "write",
    }
    assert "app-id" not in app["with"]
    assert pick["env"]["APP_TOKEN"] == "${{ steps.app.outputs.token }}"
    assert pick["env"]["SKILLS_UPDATE_TOKEN"] == "${{ secrets.SKILLS_UPDATE_TOKEN }}"
    assert "GITHUB_TOKEN" not in pick["env"]

    # Each secret appears only in the step(s) that need it.
    holders = {
        s.get("id", s.get("uses")): sorted(set(_secret_uses(s)))
        for s in steps
        if _secret_uses(s)
    }
    assert holders == {
        "secrets": [
            "SKILLS_UPDATE_APP_CLIENT_ID",
            "SKILLS_UPDATE_APP_PRIVATE_KEY",
            "SKILLS_UPDATE_TOKEN",
        ],
        "app": ["SKILLS_UPDATE_APP_CLIENT_ID", "SKILLS_UPDATE_APP_PRIVATE_KEY"],
        "token": ["SKILLS_UPDATE_TOKEN"],
    }

    final = steps[-1]
    assert final["uses"] == "./.github/actions/skills-update"
    assert final["with"] == {"token": "${{ steps.token.outputs.value }}"}


def test_update_workflow_runs_in_the_skills_update_environment() -> None:
    # The secrets live in this environment, which only the default branch may use:
    # a run from any other branch gets no token.
    (job,) = _workflow("skills-update.yml")["jobs"].values()
    # deployment: false skips a nightly deployment record; the live test (#97,
    # kit Check E) showed GitHub still enforces the branch rule in that mode.
    assert job["environment"] == {"name": "skills-update", "deployment": False}
    assert "default branch" in (_WORKFLOWS / "skills-update.yml").read_text()


def test_update_workflow_grants_no_actions_write() -> None:
    (job,) = _workflow("skills-update.yml")["jobs"].values()
    assert "actions" not in job["permissions"]
    assert "permission-actions" not in _caller_step("app")["with"]
    assert "actions: write" not in (_WORKFLOWS / "skills-update.yml").read_text()


@needs_bash
@pytest.mark.parametrize(
    ("env", "has_app", "has_pat"),
    [
        ({}, "false", "false"),
        ({"APP_CLIENT_ID": "id-4242", "APP_KEY": "key-SECRET"}, "true", "false"),
        (
            {"APP_CLIENT_ID": "id-4242", "APP_KEY": "key-SECRET", "PAT": "pat-SECRET"},
            "true",
            "true",
        ),
        ({"PAT": "pat-SECRET"}, "false", "true"),
    ],
)
def test_secrets_probe_writes_only_booleans(
    tmp_path: Path, env: dict[str, str], has_app: str, has_pat: str
) -> None:
    out = tmp_path / "github_output"
    out.write_text("")
    result = subprocess.run(  # nosec B603 B607 -- the workflow's own step script
        ["bash", "-euo", "pipefail", "-c", _caller_step("secrets")["run"]],
        capture_output=True,
        text=True,
        check=True,
        env={"PATH": os.environ["PATH"], "GITHUB_OUTPUT": str(out), **env},
    )
    written = dict(ln.split("=", 1) for ln in out.read_text().splitlines())
    assert written == {"has_app": has_app, "has_pat": has_pat}
    assert "::warning::" not in result.stdout + result.stderr
    assert all(v not in result.stdout + result.stderr for v in env.values() if v)


@needs_bash
@pytest.mark.parametrize(
    "env",
    [
        {"APP_CLIENT_ID": "id-4242", "APP_KEY": ""},
        {"APP_CLIENT_ID": "", "APP_KEY": "key-SECRET", "PAT": "pat-SECRET"},
    ],
    ids=["id-only", "key-only-with-pat"],
)
def test_secrets_probe_fails_on_a_half_configured_app(
    tmp_path: Path, env: dict[str, str]
) -> None:
    out = tmp_path / "github_output"
    out.write_text("")
    result = subprocess.run(  # nosec B603 B607 -- the workflow's own step script
        ["bash", "-euo", "pipefail", "-c", _caller_step("secrets")["run"]],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ["PATH"], "GITHUB_OUTPUT": str(out), **env},
    )
    # A misconfiguration fails the run; it never falls back to another token.
    assert result.returncode == 1
    assert "::error::" in result.stdout
    assert "SKILLS_UPDATE_APP_CLIENT_ID" in result.stdout
    assert "SKILLS_UPDATE_APP_PRIVATE_KEY" in result.stdout
    assert out.read_text() == ""
    assert all(v not in result.stdout + result.stderr for v in env.values() if v)


def _run_token_step(
    tmp_path: Path, env: dict[str, str]
) -> tuple[subprocess.CompletedProcess[str], Path]:
    out = tmp_path / "github_output"
    out.write_text("")
    result = subprocess.run(  # nosec B603 B607 -- the workflow's own step script
        ["bash", "-euo", "pipefail", "-c", _caller_step("token")["run"]],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ["PATH"], "GITHUB_OUTPUT": str(out), **env},
    )
    return result, out


@needs_bash
@pytest.mark.parametrize(
    ("env", "value"),
    [
        ({"APP_TOKEN": "app-tok", "SKILLS_UPDATE_TOKEN": "pat"}, "app-tok"),
        ({"APP_TOKEN": "", "SKILLS_UPDATE_TOKEN": "pat"}, "pat"),
        ({"SKILLS_UPDATE_TOKEN": "pat"}, "pat"),
    ],
)
def test_token_step_picks_app_then_pat(
    tmp_path: Path, env: dict[str, str], value: str
) -> None:
    result, out = _run_token_step(tmp_path, env)
    assert result.returncode == 0, result.stderr
    written = dict(ln.split("=", 1) for ln in out.read_text().splitlines())
    assert written == {"value": value}
    # Only ::add-mask:: lines may carry the token to the log.
    shown = [ln for ln in result.stdout.splitlines() if value in ln]
    assert all(ln.startswith("::add-mask::") for ln in shown)
    assert value not in result.stderr


@needs_bash
@pytest.mark.parametrize(
    "env",
    [{}, {"APP_TOKEN": "", "SKILLS_UPDATE_TOKEN": ""}],
    ids=["unset", "empty"],
)
def test_token_step_fails_with_neither_app_nor_pat(
    tmp_path: Path, env: dict[str, str]
) -> None:
    # Even with the workflow's own token around, there is no fallback to it.
    result, out = _run_token_step(
        tmp_path,
        {**env, "GITHUB_TOKEN": "ghs-default", "GITHUB_REPOSITORY": "acme/widgets"},
    )
    assert result.returncode == 1
    shown = result.stdout + result.stderr
    assert "::error::" in shown
    assert "SKILLS_UPDATE_APP_CLIENT_ID" in shown and "SKILLS_UPDATE_TOKEN" in shown
    # The setup command names the real repo, not a literal "$GITHUB_REPOSITORY".
    assert "setup_skills_update_app.py --repo acme/widgets" in shown
    assert "$GITHUB_REPOSITORY" not in shown
    assert "--org <org>" in shown
    assert "skills-update environment" in shown
    assert "--environment-only" in shown
    assert out.read_text() == ""
    assert "ghs-default" not in shown


def test_ci_accepts_workflow_dispatch() -> None:
    on = _workflow("ci.yml")["on"]
    assert "workflow_dispatch" in on
    assert {"push", "pull_request", "merge_group"} <= set(on)


def test_update_workflow_survives_init_and_points_at_release(
    template_tree: Path, tmp_path: Path
) -> None:
    from test_initialize import (  # type: ignore[import-not-found]
        _REF,
        _SOURCE,
        _FakeGit,
        _make_source,
        _released,
        _write_lock,
    )

    source = _make_source(tmp_path, {"run-tests": "x\n"})
    _write_lock(template_tree, _released(source, "run-tests"))
    initialize(template_tree, "python", "acme-svc", "svc", runner=_FakeGit(source))

    path = template_tree / ".github" / "workflows" / "skills-update.yml"
    assert f"uses: {_SOURCE}/.github/actions/skills-update@{_REF}\n" in path.read_text()
    assert "./.github/actions" not in path.read_text()
    assert set(_workflow_at(path)["on"]) == {"schedule", "workflow_dispatch", "push"}
    assert not (template_tree / ".github" / "actions" / "skills-update").exists()
