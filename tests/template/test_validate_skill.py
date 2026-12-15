"""The review-skill validator: cross-skill script calls and pointers, ``+x``, JSON.

``.agents/skills/review-skill/scripts/validate.py`` is stdlib-only and run as a
script, so these tests drive its real command line (``--json <path>``) and read
the report back. ``test_every_shipped_skill_passes`` is the mechanical guard for
the rule that a skill stands alone (it neither runs another skill's scripts nor
points into another skill's folder): it runs the validator over every directory
under ``.agents/skills/``.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess  # nosec B404 -- runs the validator with a fixed argv
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = REPO_ROOT / ".agents" / "skills"
VALIDATOR = SKILLS_DIR / "review-skill" / "scripts" / "validate.py"

EXTERNAL_CHECK = "No cross-skill script invocations"
POINTER_CHECK = "No pointers into another skill's folder"

SHIPPED_SKILLS = sorted(
    p.name for p in SKILLS_DIR.iterdir() if p.is_dir() and not p.name.startswith(".")
)


def make_skill(
    root: Path,
    name: str,
    body: str,
    files: dict[str, str] | None = None,
    frontmatter_extra: str = "",
) -> Path:
    """Create ``root/name`` with a minimal valid ``SKILL.md`` and extra files.

    Parameters
    ----------
    root : Path
        Directory to create the skill under.
    name : str
        Skill folder name (also its frontmatter ``name``).
    body : str
        Markdown body for ``SKILL.md``.
    files : dict[str, str] | None
        Extra files, keyed by path relative to the skill directory.
    frontmatter_extra : str
        Extra frontmatter lines (each ending in a newline), such as an
        ``allowed-tools:`` entry.

    Returns
    -------
    Path
        The new skill directory.
    """
    skill = root / name
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: A fixture skill used by the validator "
        f"tests. Use when testing.\n{frontmatter_extra}---\n\n{body}\n",
        encoding="utf-8",
    )
    for rel, content in (files or {}).items():
        target = skill / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return skill


def run_validator(skill: Path, tmp_path: Path) -> tuple[int, list[dict[str, str]]]:
    """Run the validator on ``skill`` and return its exit code and JSON results.

    Parameters
    ----------
    skill : Path
        Skill directory to validate.
    tmp_path : Path
        Directory for the JSON report (never inside the skill).

    Returns
    -------
    tuple[int, list[dict[str, str]]]
        The process exit code and the ``results`` list from the report.
    """
    report = tmp_path / "report.json"
    proc = subprocess.run(  # nosec B603 -- fixed argv, no shell
        [sys.executable, str(VALIDATOR), str(skill), "--json", str(report)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert report.exists(), proc.stdout + proc.stderr
    results: list[dict[str, str]] = json.loads(report.read_text())["results"]
    return proc.returncode, results


def levels(results: list[dict[str, str]], check: str) -> list[str]:
    """Return the levels of every result whose check name is ``check``."""
    return [r["level"] for r in results if r["check"] == check]


def test_a_cross_skill_script_invocation_fails(tmp_path: Path) -> None:
    other = make_skill(tmp_path, "other-skill", "Body.", {"scripts/tool.py": "x = 1\n"})
    assert other.is_dir()
    skill = make_skill(
        tmp_path,
        "my-skill",
        "Run it:\n\n```\npython3 ../other-skill/scripts/tool.py --flag\n```\n",
    )
    code, results = run_validator(skill, tmp_path)
    assert code == 1
    assert levels(results, EXTERNAL_CHECK) == ["FAIL"]
    message = next(r["message"] for r in results if r["check"] == EXTERNAL_CHECK)
    assert "../other-skill/scripts/tool.py" in message


@pytest.mark.parametrize(
    "command",
    [
        "bash ../other-skill/scripts/tool.sh",
        "sh ../other-skill/scripts/tool.sh",
        "python ../other-skill/scripts/tool.py",
        "uv run python ../other-skill/scripts/tool.py",
        "uv run ../other-skill/scripts/tool.py",
        "python3 /opt/elsewhere/tool.py",
        "python3 -I ../other-skill/scripts/tool.py",
        "../other-skill/scripts/tool.py --flag",
        "cat in.json | python3 ../other-skill/scripts/tool.py",
        "scripts/not_bundled_here.py --flag",
        "bash .agents/skills/other-skill/scripts/tool.sh",
        "python3 .agents/skills/other-skill/scripts/tool.py",
        "python3 .claude/skills/other-skill/scripts/tool.py",
        "python3 skills/other-skill/scripts/tool.py",
        "python3 /repo/.agents/skills/other-skill/scripts/tool.py",
        ".agents/skills/other-skill/scripts/tool.sh --flag",
        "python3 tool_not_shipped.py",
        "python3 .agents/skills/my-skill/scripts/not_shipped.py",
        "source ../other-skill/scripts/env.sh",
        ". ../other-skill/scripts/env.sh",
        "cd x && . ../other-skill/scripts/env.sh",
    ],
)
def test_every_run_form_that_leaves_the_skill_fails(
    tmp_path: Path, command: str
) -> None:
    skill = make_skill(tmp_path, "my-skill", f"```\n{command}\n```\n")
    code, results = run_validator(skill, tmp_path)
    assert code == 1, command
    assert levels(results, EXTERNAL_CHECK) == ["FAIL"], command


def test_the_skills_own_repo_relative_path_passes(tmp_path: Path) -> None:
    skill = make_skill(
        tmp_path,
        "my-skill",
        "```\npython3 .agents/skills/my-skill/scripts/tool.py --flag\n"
        "python3 .claude/skills/my-skill/scripts/tool.py\n"
        "source scripts/env.sh\n. scripts/env.sh\n```\n",
        {
            "scripts/tool.py": "#!/usr/bin/env python3\n",
            "scripts/env.sh": "export X=1\n",
        },
    )
    (skill / "scripts" / "tool.py").chmod(0o755)
    code, results = run_validator(skill, tmp_path)
    assert code == 0, results
    assert levels(results, EXTERNAL_CHECK) == ["PASS"]


@pytest.mark.parametrize(
    ("sentence", "exit_code"),
    [
        ("Open source / closed source tools differ.", 0),
        ("This is the source docs/notes.md for it.", 0),
        # Not a command, but a pointer into another skill: the pointer check fails it.
        ("Use the source ../other-skill/SKILL.md as background.", 1),
    ],
)
def test_source_in_prose_is_not_a_command(
    tmp_path: Path, sentence: str, exit_code: int
) -> None:
    skill = make_skill(tmp_path, "my-skill", sentence)
    code, results = run_validator(skill, tmp_path)
    assert code == exit_code, results
    assert levels(results, EXTERNAL_CHECK) == ["PASS"]


def test_an_end_of_sentence_dot_is_not_a_source_command(tmp_path: Path) -> None:
    skill = make_skill(
        tmp_path,
        "my-skill",
        "Read `notes`. ../other-skill/SKILL.md is the pointer, as in `x`. ../a/b.md",
    )
    _, results = run_validator(skill, tmp_path)
    assert levels(results, EXTERNAL_CHECK) == ["PASS"]


def test_an_inline_instruction_in_prose_fails(tmp_path: Path) -> None:
    skill = make_skill(
        tmp_path,
        "my-skill",
        "Then run `python3 ../other-skill/scripts/tool.py` to finish.",
    )
    _, results = run_validator(skill, tmp_path)
    assert levels(results, EXTERNAL_CHECK) == ["FAIL"]


def test_a_reference_file_is_scanned_too(tmp_path: Path) -> None:
    skill = make_skill(
        tmp_path,
        "my-skill",
        "See `references/notes.md` for details.",
        {"references/notes.md": "```\nbash ../other-skill/scripts/tool.sh\n```\n"},
    )
    _, results = run_validator(skill, tmp_path)
    assert levels(results, EXTERNAL_CHECK) == ["FAIL"]
    message = next(r["message"] for r in results if r["check"] == EXTERNAL_CHECK)
    assert "references/notes.md" in message


def test_an_in_skill_script_passes(tmp_path: Path) -> None:
    skill = make_skill(
        tmp_path,
        "my-skill",
        "```\npython3 scripts/tool.py --flag\nuv run python scripts/tool.py\n"
        "bash scripts/tool.sh\ncat x | python3 ./scripts/tool.py\n```\n"
        "Pass `scripts/tool.py` the issue number.",
        {
            "scripts/tool.py": "#!/usr/bin/env python3\n",
            "scripts/tool.sh": "#!/bin/sh\n",
        },
    )
    for script in ("tool.py", "tool.sh"):
        (skill / "scripts" / script).chmod(0o755)
    code, results = run_validator(skill, tmp_path)
    assert code == 0, results
    assert levels(results, EXTERNAL_CHECK) == ["PASS"]


def test_a_sibling_skill_md_pointer_fails(tmp_path: Path) -> None:
    skill = make_skill(
        tmp_path,
        "my-skill",
        "For the merge-readiness report, follow `../resolve-pr-concerns/SKILL.md`.",
    )
    code, results = run_validator(skill, tmp_path)
    assert code == 1
    assert levels(results, POINTER_CHECK) == ["FAIL"]
    assert levels(results, EXTERNAL_CHECK) == ["PASS"]
    message = next(r["message"] for r in results if r["check"] == POINTER_CHECK)
    assert "../resolve-pr-concerns" in message


@pytest.mark.parametrize("spelling", ["skill dir", "skill-dir"])
def test_another_skills_dir_placeholder_fails(tmp_path: Path, spelling: str) -> None:
    other = make_skill(
        tmp_path / "a",
        "my-skill",
        f"```\npython3 <resolve-pr-concerns {spelling}>/scripts/x.py\n```\n",
    )
    _, results = run_validator(other, tmp_path)
    assert levels(results, POINTER_CHECK) == ["FAIL"]

    own = make_skill(
        tmp_path / "b",
        "my-skill",
        f"```\npython3 <my-skill {spelling}>/scripts/x.py\n```\n",
    )
    code, results = run_validator(own, tmp_path)
    assert code == 0, results
    assert levels(results, POINTER_CHECK) == ["PASS"]


@pytest.mark.parametrize(
    "pointer",
    [
        "${CLAUDE_SKILL_DIR}/../other/scripts/x.py",
        "<skill-dir>/../other/SKILL.md",
        "$SKILL_DIR/../other/SKILL.md",
        "./../other/SKILL.md",
        ".agents/skills/my-skill/../other/SKILL.md",
    ],
)
def test_a_parent_path_after_the_skill_root_fails(tmp_path: Path, pointer: str) -> None:
    skill = make_skill(tmp_path, "my-skill", f"Background: `{pointer}`.")
    code, results = run_validator(skill, tmp_path)
    assert code == 1, pointer
    assert levels(results, POINTER_CHECK) == ["FAIL"], pointer
    message = next(r["message"] for r in results if r["check"] == POINTER_CHECK)
    assert "leaves the skill folder" in message


def test_a_skills_folder_without_a_trailing_slash_fails(tmp_path: Path) -> None:
    skill = make_skill(
        tmp_path,
        "my-skill",
        "Read `.agents/skills/other` for background, or .claude/skills/other).",
    )
    code, results = run_validator(skill, tmp_path)
    assert code == 1
    assert levels(results, POINTER_CHECK) == ["FAIL"]


@pytest.mark.parametrize(
    "text",
    [
        "Read skills/clean-up-kanban/SKILL.md first.",
        "Read `skills/clean-up-kanban/SKILL.md` first.",
        "Read (skills/clean-up-kanban/SKILL.md) first.",
        "Read [skills/clean-up-kanban/SKILL.md] first.",
        "Intro line.\nskills/clean-up-kanban/SKILL.md holds it.",
        "Run `skills/clean-up-kanban/scripts/x.py`.",
        'First `cat "skills/clean-up-kanban/SKILL.md"`.',
        "Read 'skills/clean-up-kanban/references/x.md' first.",
        "Read `kit/skills/clean-up-kanban/references/x.md`.",
        "Read `~/.claude/skills/clean-up-kanban`.",
        "Read `.cursor/skills/clean-up-kanban/`.",
    ],
)
def test_a_bare_skills_folder_at_a_word_start_fails(tmp_path: Path, text: str) -> None:
    skill = make_skill(tmp_path, "my-skill", text)
    code, results = run_validator(skill, tmp_path)
    assert code == 1, text
    assert levels(results, POINTER_CHECK) == ["FAIL"], text


@pytest.mark.parametrize(
    "text", ["See [x](../explain-diff).", "See `../explain-diff`."]
)
def test_a_sibling_folder_without_a_trailing_slash_fails(
    tmp_path: Path, text: str
) -> None:
    skill = make_skill(tmp_path, "my-skill", text)
    code, results = run_validator(skill, tmp_path)
    assert code == 1, text
    assert levels(results, POINTER_CHECK) == ["FAIL"], text
    message = next(r["message"] for r in results if r["check"] == POINTER_CHECK)
    assert "../explain-diff" in message


def test_allowed_tools_is_scanned(tmp_path: Path) -> None:
    skill = make_skill(
        tmp_path,
        "my-skill",
        "Body.",
        frontmatter_extra=(
            "allowed-tools: Bash(python3 .agents/skills/other/scripts/x.py)\n"
        ),
    )
    code, results = run_validator(skill, tmp_path)
    assert code == 1
    assert levels(results, POINTER_CHECK) == ["FAIL"]
    message = next(r["message"] for r in results if r["check"] == POINTER_CHECK)
    assert "allowed-tools" in message


@pytest.mark.parametrize(
    "pointer", [".agents/skills/other/SKILL.md", ".claude/skills/other/"]
)
def test_a_skills_segment_naming_another_skill_fails(
    tmp_path: Path, pointer: str
) -> None:
    skill = make_skill(
        tmp_path,
        "my-skill",
        "See `references/notes.md`.",
        {"references/notes.md": f"Background lives in `{pointer}`.\n"},
    )
    code, results = run_validator(skill, tmp_path)
    assert code == 1, pointer
    assert levels(results, POINTER_CHECK) == ["FAIL"], pointer
    message = next(r["message"] for r in results if r["check"] == POINTER_CHECK)
    assert "references/notes.md" in message


def test_a_reference_file_may_point_at_its_own_skill_root(tmp_path: Path) -> None:
    skill = make_skill(
        tmp_path,
        "my-skill",
        "See `references/x.md`.",
        {
            "references/x.md": (
                "The steps are in ../SKILL.md; the helper is ../scripts/tool.py.\n"
            ),
        },
    )
    code, results = run_validator(skill, tmp_path)
    assert code == 0, results
    assert levels(results, POINTER_CHECK) == ["PASS"]


@pytest.mark.parametrize(
    ("rel", "pointer"),
    [
        ("references/notes.md", "`../other/SKILL.md`"),
        ("references/notes.md", "[x](../other)"),
        ("references/notes.md", "`./../other/SKILL.md`"),
        ("references/deep/notes.md", "`../other/SKILL.md`"),
        ("references/deep/notes.md", "`../../other/SKILL.md`"),
    ],
)
def test_a_reference_file_pointing_at_a_sibling_skill_fails(
    tmp_path: Path, rel: str, pointer: str
) -> None:
    """Written as if from the skill root, it only looks inside when read from the file."""
    skill = make_skill(
        tmp_path, "my-skill", f"See `{rel}`.", {rel: f"The steps are in {pointer}.\n"}
    )
    code, results = run_validator(skill, tmp_path)
    assert code == 1, pointer
    assert levels(results, POINTER_CHECK) == ["FAIL"], pointer
    message = next(r["message"] for r in results if r["check"] == POINTER_CHECK)
    assert f"{rel}: " in message and "other" in message


def test_a_reference_file_may_point_at_a_folder_its_skill_has(tmp_path: Path) -> None:
    skill = make_skill(
        tmp_path,
        "my-skill",
        "See `references/notes.md` and `references/deep/more.md`.",
        {
            "references/notes.md": "The sample is `../examples/a.md`.\n",
            "references/deep/more.md": "Back to `../notes.md`, `../../examples/`.\n",
            "examples/a.md": "A sample.\n",
        },
    )
    code, results = run_validator(skill, tmp_path)
    assert code == 0, results
    assert levels(results, POINTER_CHECK) == ["PASS"]


@pytest.mark.parametrize(
    "text",
    [
        "Run `gh api repos/o/r/issues/{old}/sub_issue` and `gh api .../issues/{old}/sub_issue`.",
        "List them with `gh api repos/<owner>/<repo>/issues`.",
        "Skills live in `.agents/skills/<name>/`.",
        "Register it in `src/skills/registry.py`.",
        "Call `GET /v1/skills/versions`, or skills/versions.",
        "Normalised URLs: https://example.com/a/../b/ resolves to /b/.",
        "Make a sibling worktree with `git worktree add ../wt main`.",
        "Make a sibling worktree with git worktree add ../wt",
        "Make one with `git worktree add ../wt`.",
        "Make one with `git worktree add -b x ../repo-wt`.",
        "Put worktrees at `<repo-root>/../worktrees/`.",
        "Run `<this skill dir>/scripts/x.py` from `<the skill-dir>/`.",
        "Share it at `$HOME/../shared/` or `${XDG_DATA_HOME}/../x/`.",
        "Repo config lives in `.agents/skill-config/my-skill.md` (skill-config/x).",
        "This skill is `.agents/skills/my-skill`; `<my-skill skill-dir>/../my-skill/x`.",
        (
            "Skills live in the canonical `.agents/skills/` dir, read via the "
            "`.claude/skills` symlink (`.claude/skills/`), and the project."
        ),
        (
            "Adapted from [upstream `dependency-refresh`]"
            "(https://github.com/o/r/blob/main/.claude/skills/dependency-refresh/SKILL.md)."
        ),
    ],
)
def test_api_paths_and_placeholders_are_not_pointers(tmp_path: Path, text: str) -> None:
    skill = make_skill(tmp_path, "my-skill", text)
    code, results = run_validator(skill, tmp_path)
    assert code == 0, results
    assert levels(results, POINTER_CHECK) == ["PASS"], text


def test_a_plain_skill_name_mention_passes(tmp_path: Path) -> None:
    skill = make_skill(
        tmp_path,
        "my-skill",
        "For a cold read of the diff, see the `explain-diff` skill.\n"
        "Ordinary repo commands are fine: `make pr_check`, `gh pr view 1`,\n"
        "`git status`, `uv run pytest tests/ -k thing`, `python3 -m pytest tests/`.",
    )
    code, results = run_validator(skill, tmp_path)
    assert code == 0, results
    assert levels(results, POINTER_CHECK) == ["PASS"]
    assert levels(results, EXTERNAL_CHECK) == ["PASS"]


def test_placeholder_paths_are_exempt(tmp_path: Path) -> None:
    skill = make_skill(
        tmp_path,
        "my-skill",
        "```\npython3 <skill-dir>/scripts/tool.py --repo <owner>/<repo>\n"
        "bash ${CLAUDE_SKILL_DIR}/scripts/tool.sh\n"
        "uv run python $SKILL_DIR/scripts/tool.py\n```\n",
    )
    code, results = run_validator(skill, tmp_path)
    assert code == 0, results
    assert levels(results, EXTERNAL_CHECK) == ["PASS"]


def test_importable_modules_need_no_exec_bit(tmp_path: Path) -> None:
    skill = make_skill(
        tmp_path,
        "my-skill",
        "Run `python3 scripts/tool.py`; it imports `scripts/helper.py`.",
        {
            "scripts/tool.py": "#!/usr/bin/env python3\nimport helper\n",
            "scripts/helper.py": "VALUE = 1\n",
        },
    )
    (skill / "scripts" / "tool.py").chmod(0o755)
    (skill / "scripts" / "helper.py").chmod(0o644)
    code, results = run_validator(skill, tmp_path)
    assert code == 0, results
    assert [r for r in results if r["level"] == "WARN"] == []
    assert levels(results, "'helper.py' is executable") == []
    assert levels(results, "'tool.py' is executable") == ["PASS"]


@pytest.mark.skipif(os.name == "nt", reason="no exec bit on Windows")
def test_a_shebang_script_without_exec_bit_warns(tmp_path: Path) -> None:
    skill = make_skill(
        tmp_path,
        "my-skill",
        "Run `python3 scripts/tool.py`.",
        {"scripts/tool.py": "#!/usr/bin/env python3\n"},
    )
    (skill / "scripts" / "tool.py").chmod(0o644)
    mode = (skill / "scripts" / "tool.py").stat().st_mode
    assert not mode & stat.S_IXUSR
    code, results = run_validator(skill, tmp_path)
    assert code == 0
    assert levels(results, "'tool.py' is executable") == ["WARN"]


def test_json_report_is_written(tmp_path: Path) -> None:
    skill = make_skill(tmp_path, "my-skill", "Hello.")
    code, results = run_validator(skill, tmp_path)
    assert code == 0
    assert results
    for entry in results:
        assert set(entry) == {"level", "check", "message"}
        assert entry["level"] in {"PASS", "FAIL", "WARN", "SKIP"}
    # No report is left inside the skill unless the caller asked for one.
    assert not (skill / ".validation-result.json").exists()


def test_no_json_flag_writes_nothing(tmp_path: Path) -> None:
    skill = make_skill(tmp_path, "my-skill", "Hello.")
    proc = subprocess.run(  # nosec B603 -- fixed argv, no shell
        [sys.executable, str(VALIDATOR), str(skill)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout
    assert sorted(p.name for p in skill.iterdir()) == ["SKILL.md"]


def test_a_missing_target_exits_2(tmp_path: Path) -> None:
    proc = subprocess.run(  # nosec B603 -- fixed argv, no shell
        [sys.executable, str(VALIDATOR), str(tmp_path / "nope")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2


@pytest.mark.parametrize("skill_name", SHIPPED_SKILLS)
def test_every_shipped_skill_passes(skill_name: str, tmp_path: Path) -> None:
    code, results = run_validator(SKILLS_DIR / skill_name, tmp_path)
    failures = [r for r in results if r["level"] == "FAIL"]
    assert failures == [], failures
    assert code == 0
    assert levels(results, POINTER_CHECK) == ["PASS"]
