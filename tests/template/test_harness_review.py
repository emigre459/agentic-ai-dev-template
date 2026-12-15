"""The harness reviewer's engines: the request each one gets, and its output (#165).

A round can run through a review skill, the fallback prompt or (per developer)
another vendor's CLI. They share one output contract and one parser, and output that
isn't a findings array is a failed round, never a clean one.
"""

from __future__ import annotations

import importlib.util
import json
import os
import select
import signal
import subprocess  # nosec B404 -- its exception types, and git in a scratch repo
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_SCRIPTS = _ROOT / ".agents" / "skills" / "resolve-pr-concerns" / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


reviewer_state = _load("reviewer_state")
harness_review = _load("harness_review")

FINDING = {
    "severity": "should-fix",
    "path": "src/a.py",
    "line": 12,
    "title": "Off-by-one in the page loop",
    "body": "Failure scenario",
}
OTHER = dict(FINDING, title="A second problem", line=None)
SKILL = {"name": "s:review", "install_url": "https://x.example/s"}
RANGE = "1a2b3c4..5d6e7f8"


def _config(tmp_path: Path, **entry: Any) -> Path:
    """Write a repo whose active reviewer is a local adapter; return its config."""
    path = tmp_path / ".github" / "pr-reviewer.json"
    path.parent.mkdir(exist_ok=True)
    adapter = {"kind": "local", "display_name": "H", **entry}
    path.write_text(json.dumps({"active": "h", "reviewers": {"h": adapter}}))
    return path


def _requests(tmp_path: Path, issue: str = "Add paging", **entry: Any) -> Any:
    config = _config(tmp_path, **entry)
    return harness_review.build_requests(
        reviewer_state.load_reviewer(config),
        range_=RANGE,
        issue=issue,
        config_path=config,
    )


def _blocks() -> dict[str, str]:
    blocks: dict[str, str] = harness_review.prompt_blocks(
        harness_review.HARNESS_MD.read_text()
    )
    return blocks


# --- The requests ---------------------------------------------------------------


def test_a_missing_prompt_block_is_named() -> None:
    with pytest.raises(ValueError, match="Output contract"):
        harness_review.prompt_blocks(
            "\n".join(
                f"\n### {name}\n\n```text\nx\n```"
                for name in ("Review instructions", "Skill brief", "Ground rules")
            )
        )


def test_the_prompt_request_carries_the_range_the_issue_and_the_contract(
    tmp_path: Path,
) -> None:
    request = _requests(tmp_path)["prompt"]
    assert f"git diff {RANGE}" in request and "Add paging" in request
    assert "{range}" not in request and "{issue}" not in request
    assert request.endswith(_blocks()["Output contract"])


def test_the_skill_request_names_the_skill_and_overrides_its_format(
    tmp_path: Path,
) -> None:
    request = _requests(tmp_path, review_skill=SKILL)["skill"]
    flat = " ".join(request.split())
    assert "Use the s:review skill" in flat
    assert f"git diff {RANGE}" in flat and "Add paging" in flat
    assert "do that review yourself" in flat
    assert "If the skill tells you how to format your report, ignore that" in flat
    assert "{skill}" not in request
    assert request.endswith(_blocks()["Output contract"])


def test_no_review_skill_means_no_skill_request(tmp_path: Path) -> None:
    assert _requests(tmp_path)["skill"] is None


def test_a_repo_prompt_keeps_the_ground_rules_and_the_contract(tmp_path: Path) -> None:
    (tmp_path / "p.md").write_text("Ours: {range} / {issue}")
    request = _requests(tmp_path, fallback_prompt="p.md")["prompt"]
    assert request.startswith(f"Ours: {RANGE} / Add paging")
    assert _blocks()["Ground rules"] in request
    assert request.endswith(_blocks()["Output contract"])
    assert "fresh eyes" not in request


def test_placeholders_inside_the_issue_text_are_left_alone(tmp_path: Path) -> None:
    request = _requests(tmp_path, issue="Support {range} in URLs")["prompt"]
    assert "Support {range} in URLs" in request


# --- The one conversion ---------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        json.dumps([FINDING]),
        f"```json\n{json.dumps([FINDING], indent=2)}\n```",
        f"Here is my review.\n\n{json.dumps([FINDING])}\n\nLet me know [1].",
        f"{json.dumps([FINDING])}\n\nFinal answer:\n{json.dumps([FINDING])}",
    ],
    ids=["bare", "fenced", "prose around it", "the same array twice"],
)
def test_findings_are_read_from(text: str) -> None:
    assert harness_review.read_reply(text)["findings"] == [FINDING]


@pytest.mark.parametrize(
    ("text", "outside"),
    [
        (json.dumps([FINDING]), ""),
        (f"```json\n{json.dumps([FINDING], indent=2)}\n```", ""),
        (f"{json.dumps([FINDING])}\n{json.dumps([FINDING])}", ""),
        (f"Critical: drops rows.\n{json.dumps([FINDING])}", "Critical: drops rows."),
        (f"{json.dumps(OTHER)}\n{json.dumps([FINDING])}", json.dumps(OTHER)),
    ],
    ids=["bare", "fenced", "the same array twice", "prose", "a finding on its own"],
)
def test_text_outside_the_array_is_returned(text: str, outside: str) -> None:
    """It may state a finding the array leaves out, so it is never just dropped."""
    reply = harness_review.read_reply(text)
    assert reply == {"findings": [FINDING], "outside_text": outside}


def test_brackets_inside_a_string_do_not_end_the_array() -> None:
    finding = dict(FINDING, title="x[0] then ] and [", body='says "[]"')
    assert harness_review.read_reply(f"ok {json.dumps([finding])}")["findings"] == [
        finding
    ]


@pytest.mark.parametrize(
    "text", ["[]", " \n[]\n", "[ ]", "[\n]", "```json\n[]\n```", "```\n[\n]\n```"]
)
def test_an_empty_array_alone_is_a_clean_round(text: str) -> None:
    assert harness_review.read_reply(text)["findings"] == []


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("", "no findings array"),
        ("  \n", "no findings array"),
        ("The change looks good to me.", "no findings array"),
        ('{"a": 1}', "no findings array"),
        ("[1, 2]", "no findings array"),
        (json.dumps([FINDING])[:-5], "malformed"),
        (json.dumps([{"severity": "nit"}]), "exactly the fields"),
        (json.dumps([dict(FINDING, severity="Critical")]), "severity"),
        (f"{json.dumps([FINDING])}\nOtherwise: []", "ambiguous"),
        (f"{json.dumps([FINDING])}\n{json.dumps([OTHER])}", "ambiguous"),
        ("Critical: it drops rows.\n\n[]", "whole reply"),
        ('[{"severity": "nit",}]\n[]', "malformed"),
        (f'[{{"severity": "blocking",}}]\n{json.dumps([FINDING])}', "malformed"),
        (f'{json.dumps([FINDING])}\n[\n  {{"severity": "blocking"', "malformed"),
        (f'{json.dumps([OTHER, "see above"])}\n{json.dumps([FINDING])}', "malformed"),
        ('{"error": "quota", "items": []}', "whole reply"),
    ],
)
def test_anything_else_is_not_a_round(text: str, why: str) -> None:
    with pytest.raises(ValueError, match=why):
        harness_review.read_reply(text)


# --- The commands ---------------------------------------------------------------


def _gh(args: Any) -> Any:
    assert list(args[:3]) == ["issue", "view", "165"] and "o/r" in args
    return {"title": "Add paging", "body": "Page size 50"}


def _range_git(args: Any) -> str:
    """Fake git: both ends of the range resolve, and it changes one file."""
    return "src/a.py" if args[0] == "diff" else "5d6e7f8"


def _main(capsys: Any, argv: list[str], **deps: Any) -> tuple[dict[str, Any], int]:
    if argv[0] != "parse":
        deps = {"git": _range_git} | deps
    code = harness_review.main(argv, **deps)
    return json.loads(capsys.readouterr().out), code


def _plan_args(config: Path, issue: str = "165") -> list[str]:
    args = ["plan", "--repo", "o/r", "--range", RANGE, "--issue", issue]
    return [*args, "--config", str(config)]


def test_plan_gives_the_skill_and_the_prompt(tmp_path: Path, capsys: Any) -> None:
    config = _config(tmp_path, review_skill=SKILL)
    result, code = _main(capsys, _plan_args(config), gh=_gh)
    assert code == 0 and result["status"] == "planned"
    assert result["skill"] == SKILL
    assert "Add paging\n\nPage size 50" in result["requests"]["skill"]
    assert "Add paging\n\nPage size 50" in result["requests"]["prompt"]


def test_plan_with_no_issue_asks_github_nothing(tmp_path: Path, capsys: Any) -> None:
    def gh(_args: Any) -> Any:
        raise AssertionError("no issue to read")

    result, code = _main(capsys, _plan_args(_config(tmp_path), "none"), gh=gh)
    assert code == 0 and result["skill"] is None
    assert result["requests"]["skill"] is None


def test_a_failed_issue_read_fails_the_plan(tmp_path: Path, capsys: Any) -> None:
    """Never a review that silently doesn't know what the change is for."""

    def gh(_args: Any) -> Any:
        raise subprocess.CalledProcessError(1, ["gh"], stderr="not logged in")

    result, code = _main(capsys, _plan_args(_config(tmp_path)), gh=gh)
    assert code == 1 and result["status"] == "failed"
    assert "not logged in" in result["detail"]


@pytest.mark.parametrize(
    "error",
    [FileNotFoundError(2, "No such file", "gh"), json.JSONDecodeError("bad", "x", 0)],
    ids=["no gh", "not JSON"],
)
def test_an_unreadable_issue_is_not_a_config_error(
    tmp_path: Path, capsys: Any, error: Exception
) -> None:
    def gh(_args: Any) -> Any:
        raise error

    result, code = _main(capsys, _plan_args(_config(tmp_path)), gh=gh)
    assert code == 1 and result["status"] == "failed"
    assert "could not read issue 165" in result["detail"]


@pytest.fixture
def two_commits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Make a real two-commit repo the working directory; return its config."""
    config = _config(tmp_path)
    monkeypatch.chdir(tmp_path)
    who = ["-c", "user.name=T", "-c", "user.email=t@example.com"]
    who += ["-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]
    subprocess.run(["git", "init", "-q"], check=True)
    for text in ("one", "two"):
        (tmp_path / "a.txt").write_text(text)
        subprocess.run(["git", "add", "a.txt"], check=True)
        subprocess.run(["git", *who, "commit", "-qm", text], check=True)
    return config


def _plan_range(capsys: Any, config: Path, range_: str) -> tuple[dict[str, Any], int]:
    args = ["plan", "--repo", "o/r", f"--range={range_}", "--issue", "none"]
    code = harness_review.main([*args, "--config", str(config)])
    return json.loads(capsys.readouterr().out), code


def test_plan_pins_the_range_it_checked(two_commits: Path, capsys: Any) -> None:
    """A reviewer in another checkout, or after a new commit, has another HEAD."""
    ends = ["git", "rev-parse", "HEAD~1", "HEAD"]
    shas = subprocess.run(ends, check=True, capture_output=True, text=True).stdout
    result, code = _plan_range(capsys, two_commits, "HEAD~1..HEAD")
    assert code == 0
    assert f"git diff {'..'.join(shas.split())}" in result["requests"]["prompt"]


@pytest.mark.parametrize(
    ("range_", "why"),
    [
        ("..HEAD", "A..B"),
        ("HEAD~1..", "A..B"),
        ("HEAD", "A..B"),
        ("nope..HEAD", "nope"),
        ("HEAD~1...HEAD", "HEAD~1...HEAD"),
        ("--output=x..HEAD", "--output=x"),
        ("HEAD..HEAD", "no changes"),
    ],
)
def test_plan_refuses_a_range_with_nothing_to_review(
    two_commits: Path, capsys: Any, range_: str, why: str
) -> None:
    """A review of an empty diff would come back clean, and the gate would pass."""
    result, code = _plan_range(capsys, two_commits, range_)
    assert code == 1 and result["status"] == "failed"
    assert why in result["detail"]


def test_plan_on_a_pr_reviewer_is_a_config_error(tmp_path: Path, capsys: Any) -> None:
    shipped = json.loads((_ROOT / ".github" / "pr-reviewer.json").read_text())
    config = tmp_path / "bot.json"
    config.write_text(json.dumps(shipped | {"active": "bugbot"}))
    result, code = _main(capsys, _plan_args(config), gh=_gh)
    assert code == 64 and result["status"] == "config_error"
    assert "bugbot" in result["detail"]


def test_plan_with_a_bad_config_is_a_config_error(tmp_path: Path, capsys: Any) -> None:
    config = _config(tmp_path, fallback_prompt="missing.md")
    result, code = _main(capsys, _plan_args(config), gh=_gh)
    assert code == 64 and "missing.md" in result["detail"]


def test_parse_prints_the_findings(tmp_path: Path, capsys: Any) -> None:
    raw = tmp_path / "raw.txt"
    raw.write_text(f"Done.\n{json.dumps([FINDING])}")
    result, code = _main(capsys, ["parse", str(raw)])
    assert code == 0
    assert result == {
        "status": "reviewed",
        "findings": [FINDING],
        "outside_text": "Done.",
    }


def test_parse_of_an_empty_reply_is_a_failed_round(tmp_path: Path, capsys: Any) -> None:
    raw = tmp_path / "raw.txt"
    raw.write_text("")
    result, code = _main(capsys, ["parse", str(raw)])
    assert code == 1 and result["status"] == "failed"
    assert "findings" not in result


def test_parse_of_a_missing_file_is_a_failed_round(tmp_path: Path, capsys: Any) -> None:
    result, code = _main(capsys, ["parse", str(tmp_path / "nope.txt")])
    assert code == 1 and "nope.txt" in result["detail"]


# --- The per-developer CLI setting ----------------------------------------------

CLI = {"command": ["codex", "exec", "-"]}


def _local(config: Path, body: Any) -> Path:
    path = config.with_name("pr-reviewer.local.json")
    path.write_text(body if isinstance(body, str) else json.dumps(body))
    return path


def _git(main: Path | None = None, tracked: bool = False) -> Any:
    """Fake git: whether the local file is tracked, and where the main checkout is."""

    def git(args: Any) -> str:
        if args[0] == "diff" or "--verify" in args:
            return _range_git(args)
        if "ls-files" in args and tracked:
            return "pr-reviewer.local.json"
        if "rev-parse" in args and main is not None:
            return str(main / ".git")
        raise subprocess.CalledProcessError(1, ["git"])

    return git


def _cli(config: Path, git: Any = None) -> Any:
    adapter = reviewer_state.load_reviewer(config)
    return harness_review.load_local_cli(config, adapter, git=git or _git())


def test_no_local_file_means_no_cli(tmp_path: Path) -> None:
    assert _cli(_config(tmp_path)) is None


def test_a_local_file_names_the_cli(tmp_path: Path) -> None:
    config = _config(tmp_path)
    _local(config, {"reviewers": {"h": {"cli": CLI}}})
    assert _cli(config) == harness_review.CliSpec(("codex", "exec", "-"), 900, False)


def test_a_local_file_sets_the_timeout_and_the_skill(tmp_path: Path) -> None:
    config = _config(tmp_path)
    cli = CLI | {"timeout_seconds": 60, "skill": True}
    _local(config, {"reviewers": {"h": {"cli": cli}}})
    spec = _cli(config)
    assert (spec.timeout_seconds, spec.skill) == (60, True)


def test_a_worktree_uses_the_main_checkouts_local_file(tmp_path: Path) -> None:
    """The file is gitignored, so a new worktree never has a copy of its own."""
    main, tree = tmp_path / "main", tmp_path / "tree"
    main.mkdir()
    tree.mkdir()
    _local(_config(main), {"reviewers": {"h": {"cli": CLI}}})
    config = _config(tree)
    assert _cli(config, _git(main)).command == ("codex", "exec", "-")
    own = {"command": ["claude", "-p"]}
    _local(config, {"reviewers": {"h": {"cli": own}}})
    assert _cli(config, _git(main)).command == ("claude", "-p")


@pytest.mark.parametrize(
    ("body", "where"),
    [
        ("{", "not valid JSON"),
        ([], "must be an object"),
        ({"active": "x"}, "active"),
        ({"review_rounds": {}}, "review_rounds"),
        ({"reviewers": {"other": {"cli": CLI}}}, r"reviewers\.other"),
        ({"reviewers": {"h": {"display_name": "x"}}}, r"reviewers\.h\.display_name"),
        ({"reviewers": {"h": {"review_skill": None}}}, r"reviewers\.h\.review_skill"),
        ({"reviewers": {"h": {"cli": {}}}}, r"cli\.command"),
        ({"reviewers": {"h": {"cli": {"command": []}}}}, r"cli\.command"),
        ({"reviewers": {"h": {"cli": {"command": ["a", ""]}}}}, r"cli\.command"),
        ({"reviewers": {"h": {"cli": {"command": "codex"}}}}, r"cli\.command"),
        ({"reviewers": {"h": {"cli": {"command": ["a b"]}}}}, r"cli\.command"),
        ({"reviewers": {"h": {"cli": CLI | {"timeout_seconds": 0}}}}, "timeout"),
        ({"reviewers": {"h": {"cli": CLI | {"timeout_seconds": True}}}}, "timeout"),
        ({"reviewers": {"h": {"cli": CLI | {"skill": "yes"}}}}, r"cli\.skill"),
        ({"reviewers": {"h": {"cli": CLI | {"model": "x"}}}}, r"cli\.model"),
    ],
)
def test_a_bad_local_file_is_rejected(tmp_path: Path, body: Any, where: str) -> None:
    """Only the CLI is per-developer: CI's gate never sees this file."""
    config = _config(tmp_path)
    _local(config, body)
    with pytest.raises(ValueError, match=where):
        _cli(config)


def test_a_committed_local_file_is_refused(tmp_path: Path) -> None:
    config = _config(tmp_path)
    _local(config, {"reviewers": {"h": {"cli": CLI}}})
    with pytest.raises(ValueError, match="git rm --cached"):
        _cli(config, _git(tracked=True))


def test_the_template_gitignores_the_local_file() -> None:
    lines = (_ROOT / ".gitignore").read_text().splitlines()
    assert ".github/pr-reviewer.local.json" in lines


@pytest.mark.parametrize(
    ("skill", "cli_skill", "engine"),
    [(SKILL, True, "skill"), (SKILL, False, "prompt"), (None, True, "prompt")],
)
def test_plan_gives_the_cli_its_request(
    tmp_path: Path, capsys: Any, skill: Any, cli_skill: bool, engine: str
) -> None:
    """A CLI gets the prompt unless its developer says it can run the skill."""
    config = _config(tmp_path, review_skill=skill)
    _local(config, {"reviewers": {"h": {"cli": CLI | {"skill": cli_skill}}}})
    result, code = _main(capsys, _plan_args(config), gh=_gh, git=_git())
    assert code == 0
    assert result["cli"]["command"] == ["codex", "exec", "-"]
    assert result["requests"]["cli"] == result["requests"][engine]


def test_plan_without_a_cli_says_so(tmp_path: Path, capsys: Any) -> None:
    config = _config(tmp_path)
    result, _ = _main(capsys, _plan_args(config), gh=_gh, git=_git())
    assert result["cli"] is None and result["requests"]["cli"] is None


def test_the_merge_gate_never_reads_the_local_file() -> None:
    for script in ("review_gate.py", "merge_gate.py", "local_review.py"):
        text = (_SCRIPTS / script).read_text()
        assert "LOCAL_CONFIG_NAME" not in text and "local.json" not in text, script


# --- Running the CLI ------------------------------------------------------------

_SPEC = harness_review.CliSpec(("/opt/bin/codex", "exec", "-"), 60)
_REPLY = json.dumps([FINDING])


def _ran(code: int = 0, out: str = "", err: str = "") -> Any:
    return harness_review.run_cli(_SPEC, "the request", lambda *_: (code, out, err))


def test_a_cli_round_returns_its_findings_and_engine() -> None:
    seen: list[Any] = []

    def run(*args: Any) -> tuple[int, str, str]:
        seen.append(args)
        return 0, f"One more: it leaks.\n{_REPLY}", "thinking..."

    result = harness_review.run_cli(_SPEC, "the request", run)
    assert result == {
        "status": "reviewed",
        "engine": "cli:codex",
        "findings": [FINDING],
        "outside_text": "One more: it leaks.",
    }
    assert seen == [(("/opt/bin/codex", "exec", "-"), "the request", 60)]


@pytest.mark.parametrize(
    ("ran", "why"),
    [
        ((1, _REPLY, "quota exceeded"), "exited 1"),
        ((0, "", ""), "no findings array"),
        ((0, "", _REPLY), "no findings array"),
        ((0, "Looks fine.", ""), "no findings array"),
    ],
    ids=["non-zero exit with findings", "nothing", "only on stderr", "prose"],
)
def test_a_cli_that_gave_no_review_is_a_failed_round(ran: Any, why: str) -> None:
    result = _ran(*ran)
    assert result["status"] == "failed" and why in result["detail"]
    assert "findings" not in result and result["engine"] == "cli:codex"
    assert result["stderr_tail"] == ran[2] and result["stdout_tail"] == ran[1]


@pytest.mark.parametrize(
    ("error", "why"),
    [
        (subprocess.TimeoutExpired(["codex"], 60, output=_REPLY), "timed out"),
        (FileNotFoundError(2, "No such file"), "could not be started"),
        (PermissionError(13, "Permission denied"), "could not be started"),
    ],
)
def test_a_cli_that_did_not_finish_is_a_failed_round(error: Any, why: str) -> None:
    """Even with a findings array in what it printed before the timeout."""

    def run(*_: Any) -> Any:
        raise error

    result = harness_review.run_cli(_SPEC, "the request", run)
    assert result["status"] == "failed" and why in result["detail"]
    assert "findings" not in result


def _run_args(config: Path) -> list[str]:
    return ["run-cli", *_plan_args(config)[1:]]


def _fake_cli(*args: str, **keys: Any) -> dict[str, Any]:
    script = Path(__file__).parent / "fixtures" / "fake_review_cli.py"
    cli = {"command": [sys.executable, str(script), *args], **keys}
    return {"reviewers": {"h": {"cli": cli}}}


def test_run_cli_gives_a_real_process_the_request(tmp_path: Path, capsys: Any) -> None:
    config = _config(tmp_path)
    _local(config, _fake_cli("echo"))
    result, code = _main(capsys, _run_args(config), gh=_gh, git=_git())
    assert code == 0 and result["status"] == "reviewed"
    planned, _ = _main(capsys, _plan_args(config), gh=_gh, git=_git())
    assert result["findings"][0]["body"] == planned["requests"]["cli"]


def _assert_ended(reader: int, child: int) -> None:
    """Check that the fake CLI's child, which holds the fifo open, is gone."""
    ended, _, _ = select.select([reader], [], [], 10)
    if not ended:
        os.kill(child, signal.SIGKILL)
    os.close(reader)
    assert ended, "the CLI's child is still running"


def test_a_timeout_ends_the_clis_children_too(tmp_path: Path, capsys: Any) -> None:
    """A launcher's child would keep reviewing, on the developer's subscription."""
    config, fifo = _config(tmp_path), tmp_path / "fifo"
    os.mkfifo(fifo)
    reader = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
    _local(config, _fake_cli("hang", str(fifo), timeout_seconds=2))
    result, code = _main(capsys, _run_args(config), gh=_gh, git=_git())
    assert code == 1 and "timed out after 2s" in result["detail"]
    _assert_ended(reader, int(os.read(reader, 32)))


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGHUP])
def test_a_stopped_run_cli_ends_the_cli(
    two_commits: Path, tmp_path: Path, signum: signal.Signals
) -> None:
    """A harness stops a command that runs too long, often before our own timeout."""
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    _local(two_commits, _fake_cli("hang", str(fifo)))
    args = ["run-cli", "--repo", "o/r", "--range", "HEAD~1..HEAD", "--issue", "none"]
    script = str(_SCRIPTS / "harness_review.py")
    with subprocess.Popen(
        [sys.executable, script, *args, "--config", str(two_commits)],
        stdout=subprocess.DEVNULL,
    ) as wrapper:
        reader = os.open(fifo, os.O_RDONLY)  # waits for the CLI to start
        child = int(os.read(reader, 32))
        wrapper.send_signal(signum)
        _assert_ended(reader, child)
    assert wrapper.returncode == 128 + signum


def test_run_cli_without_a_cli_says_so(tmp_path: Path, capsys: Any) -> None:
    result, code = _main(capsys, _run_args(_config(tmp_path)), gh=_gh, git=_git())
    assert code == 0 and result["status"] == "no_cli"
    assert "findings" not in result


def test_run_cli_on_a_range_with_nothing_to_review_runs_nothing(
    two_commits: Path, capsys: Any
) -> None:
    def run(*_args: Any) -> Any:
        raise AssertionError("nothing to review")

    _local(two_commits, {"reviewers": {"h": {"cli": CLI}}})
    args = ["run-cli", "--repo", "o/r", "--range", "HEAD..HEAD", "--issue", "none"]
    code = harness_review.main([*args, "--config", str(two_commits)], run=run)
    result = json.loads(capsys.readouterr().out)
    assert code == 1 and "no changes" in result["detail"]


def test_run_cli_with_a_bad_local_file_runs_nothing(
    tmp_path: Path, capsys: Any
) -> None:
    config = _config(tmp_path)
    _local(config, {"active": "x"})
    result, code = _main(capsys, _run_args(config), gh=_gh, git=_git())
    assert code == 64 and result["status"] == "config_error"


# --- The agent-facing docs ------------------------------------------------------

_SKILL_MD = _SCRIPTS.parent / "SKILL.md"


def _section(path: Path, heading: str) -> str:
    """Return one section's text, whitespace-flattened, up to the next same level."""
    level = heading.split(" ", 1)[0]
    text = path.read_text()
    start = text.index(f"\n{heading}") + 1
    end = text.find(f"\n{level} ", start)
    section = text[start : end if end != -1 else len(text)].replace("\n> ", "\n")
    return " ".join(section.split())


def test_the_notes_give_the_engine_order_and_the_loud_warning() -> None:
    section = _section(harness_review.HARNESS_MD, "## The review engine")
    order = [section.index(f"**The {name}**") for name in ("CLI", "skill", "prompt")]
    assert order == sorted(order)
    for phrase in (
        "harness_review.py plan",
        "harness_review.py run-cli",
        "harness_review.py parse",
        "never record a failed round",
        "`outside_text`",
        "isn't installed in this harness",
        "`install_url`",
        "Never install it yourself",
    ):
        assert phrase in section, phrase


def test_the_notes_document_the_engine_keys_and_flag() -> None:
    config = _section(harness_review.HARNESS_MD, "## Config")
    for phrase in (
        "`review_skill`",
        "`fallback_prompt`",
        "https://github.com/obra/superpowers",
        "{range}",
        "{issue}",
    ):
        assert phrase in config, phrase
    recording = _section(harness_review.HARNESS_MD, "## Recording a round")
    assert "--engine" in recording and "not the configured skill" in recording
    assert "`skill:<name>`" in recording


def test_the_notes_config_example_is_the_shipped_entry() -> None:
    text = harness_review.HARNESS_MD.read_text()
    example = text[text.index("\n## Config") :].split("```json\n", 1)[1]
    shipped = json.loads((_ROOT / ".github" / "pr-reviewer.json").read_text())
    entry = json.loads("{" + example.split("```", 1)[0] + "}")
    assert entry == {"harness": shipped["reviewers"]["harness"]}


def test_the_skill_runs_rounds_through_the_engines() -> None:
    section = _section(_SKILL_MD, "### Harness review rounds")
    for command in ("plan", "run-cli", "parse"):
        assert f"harness_review.py {command}" in section, command
    assert "--engine" in section
    assert "warn the user loudly in chat" in section


def test_the_notes_document_the_cli_set_up() -> None:
    heading = "## Running rounds in another vendor's CLI"
    section = _section(harness_review.HARNESS_MD, heading)
    for phrase in (
        ".github/pr-reviewer.local.json",
        "harness_review.py plan",
        '"codex", "exec", "--sandbox", "read-only"',
        '"claude", "-p", "--restricted"',
        "cli:<name>",
        "main checkout",
        "your subscription",
    ):
        assert phrase in section, phrase


def test_the_notes_cli_examples_are_valid_local_files(tmp_path: Path) -> None:
    text = harness_review.HARNESS_MD.read_text()
    section = text[text.index("\n## Running rounds in another vendor's CLI") :]
    section = section[: section.index("\n## ", 5)]
    examples = [part.split("```", 1)[0] for part in section.split("```json\n")[1:]]
    assert len(examples) >= 3
    config = _config(tmp_path)
    entry = json.loads(config.read_text())["reviewers"].pop("h")
    config.write_text(
        json.dumps({"active": "harness", "reviewers": {"harness": entry}})
    )
    for example in examples:
        _local(config, example)
        assert _cli(config) is not None
