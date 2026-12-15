"""The harness reviewer's loader seam: a local-only adapter kind.

The scripts are loaded by path (they live outside any package).
"""

from __future__ import annotations

import importlib.util
import json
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
human_review = _load("human_review")
_load("path_owners")  # review_gate imports it by name
merge_gate = _load("merge_gate")
review_gate = _load("review_gate")


def _write(tmp_path: Path, reviewers: dict[str, Any]) -> Path:
    path = tmp_path / "pr-reviewer.json"
    path.write_text(json.dumps({"active": "h", "reviewers": reviewers}))
    return path


def load(tmp_path: Path, entry: dict[str, Any]) -> Any:
    return reviewer_state.load_reviewer(_write(tmp_path, {"h": entry}))


def test_a_local_adapter_loads(tmp_path: Path) -> None:
    a = load(
        tmp_path, {"kind": "local", "display_name": "Harness reviewer", "notes": None}
    )
    assert a.kind == "local" and a.key == "h"
    assert a.display_name == "Harness reviewer"
    assert a.bot_logins == frozenset() and a.final_review_comment is None
    assert a.local_review is None and a.local_preflight is None
    assert a.check_name == "" and a.trigger_comment == ""


@pytest.mark.parametrize(
    "key",
    [
        "check_name",
        "trigger_comment",
        "bot_logins",
        "local_review",
        "final_review_comment",
    ],
)
def test_a_bot_key_on_a_local_adapter_is_rejected(tmp_path: Path, key: str) -> None:
    with pytest.raises(ValueError, match=key):
        load(tmp_path, {"kind": "local", "display_name": "H", key: "x"})


def test_a_local_adapter_needs_a_display_name(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="display_name"):
        load(tmp_path, {"kind": "local"})


def test_a_local_adapter_validates_notes(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="notes"):
        load(tmp_path, {"kind": "local", "display_name": "H", "notes": "/abs"})


def test_an_unknown_kind_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="kind"):
        load(tmp_path, {"kind": "remote", "display_name": "H"})


def test_shipped_bot_adapters_still_load_as_pr() -> None:
    assert reviewer_state.load_reviewer(key="coderabbit").kind == "pr"


def test_bot_logins_tolerate_a_local_adapter(tmp_path: Path) -> None:
    shipped = json.loads((_ROOT / ".github" / "pr-reviewer.json").read_text())
    bot = shipped["reviewers"]["bugbot"]
    path = _write(
        tmp_path,
        {"h": {"kind": "local", "display_name": "H", "notes": None}, "bugbot": bot},
    )
    assert human_review.load_bot_logins(path) == frozenset(bot["bot_logins"])


# --- The review engine keys: a review skill and its fallback prompt (#165) ------

_SKILL = {"name": "s:review", "install_url": "https://x.example/s"}


def test_a_local_adapter_takes_a_review_skill_and_fallback_prompt(
    tmp_path: Path,
) -> None:
    a = load(
        tmp_path,
        {
            "kind": "local",
            "display_name": "H",
            "review_skill": _SKILL,
            "fallback_prompt": None,
        },
    )
    assert a.review_skill == reviewer_state.ReviewSkill(
        "s:review", "https://x.example/s"
    )
    assert a.fallback_prompt is None


def test_review_skill_and_fallback_prompt_are_optional(tmp_path: Path) -> None:
    a = load(tmp_path, {"kind": "local", "display_name": "H"})
    assert a.review_skill is None and a.fallback_prompt is None


@pytest.mark.parametrize(
    "skill",
    [
        "s",
        {},
        {"name": "", "install_url": None},
        {"name": "a\nb", "install_url": None},
        {"name": "has space", "install_url": None},
        {"name": "s", "install_url": "http://x.example"},
        {"name": "s"},
        {"name": "s", "install_url": None, "extra": 1},
    ],
)
def test_a_bad_review_skill_is_rejected(tmp_path: Path, skill: Any) -> None:
    with pytest.raises(ValueError, match=r"reviewers\.h\.review_skill"):
        load(tmp_path, {"kind": "local", "display_name": "H", "review_skill": skill})


def test_a_bad_fallback_prompt_path_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="fallback_prompt"):
        load(
            tmp_path,
            {"kind": "local", "display_name": "H", "fallback_prompt": "../p.md"},
        )


def test_cli_in_the_committed_config_points_to_the_local_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="pr-reviewer.local.json"):
        load(
            tmp_path,
            {"kind": "local", "display_name": "H", "cli": {"command": ["codex"]}},
        )


def _repo_with_prompt(tmp_path: Path, prompt: str) -> tuple[Path, Any]:
    github = tmp_path / ".github"
    github.mkdir()
    (tmp_path / "p.md").write_text(prompt)
    config = github / "pr-reviewer.json"
    entry = {"kind": "local", "display_name": "H", "fallback_prompt": "p.md"}
    config.write_text(json.dumps({"active": "h", "reviewers": {"h": entry}}))
    return config, reviewer_state.load_reviewer(config)


def test_a_fallback_prompt_file_needs_both_placeholders(tmp_path: Path) -> None:
    config, adapter = _repo_with_prompt(tmp_path, "Review {range} only")
    with pytest.raises(ValueError, match=r"\{issue\}"):
        reviewer_state.fallback_prompt_path(config, adapter)


def test_a_fallback_prompt_file_resolves(tmp_path: Path) -> None:
    config, adapter = _repo_with_prompt(tmp_path, "Review {range} for {issue}")
    found = reviewer_state.fallback_prompt_path(config, adapter)
    assert found == (tmp_path / "p.md").resolve()


def test_no_fallback_prompt_has_no_path(tmp_path: Path) -> None:
    a = load(tmp_path, {"kind": "local", "display_name": "H"})
    assert reviewer_state.fallback_prompt_path(tmp_path / "c.json", a) is None


def test_findings_without_dispositions_validate() -> None:
    raw = {k: v for k, v in FINDINGS[0].items() if k != "disposition"}
    assert reviewer_state.validate_findings([raw], dispositions=False) == [raw]
    with pytest.raises(ValueError, match="exactly the fields"):
        reviewer_state.validate_findings(FINDINGS, dispositions=False)


def test_head_final_carries_the_engine(tmp_path: Path) -> None:
    comment = _prior(final=True)
    record = marker_of(comment["body"]) | {"engine": "cli:codex"}
    comment["body"] = reviewer_state.local_review_marker(record)
    assert _agent_state(tmp_path, [comment])["head_final"]["engine"] == "cli:codex"
    assert _agent_state(tmp_path, [_prior(final=True)])["head_final"]["engine"] is None


# --- Recording an agent-run round ---------------------------------------------

_load("review_preflight")  # local_review imports it by name
local_review = _load("local_review")
RoundCaps = reviewer_state.RoundCaps

HEAD = "1" * 40
BASE = "3" * 40
_FIX = {
    "severity": "should-fix",
    "path": "src/a.py",
    "line": 12,
    "title": "Off-by-one in the page loop",
    "body": "Failure scenario",
    "disposition": "fix",
}
_WONT = dict(_FIX, line=None, disposition="won't fix: not a bug - guarded upstream")
FINDINGS = [_FIX, _WONT]


class _Fake:
    def __init__(
        self,
        comments: list[dict[str, Any]] | None = None,
        reviews: list[dict[str, Any]] | None = None,
        local_head: str = HEAD,
    ) -> None:
        self.comments = comments or []
        self.reviews = reviews or []
        self.local_head = local_head
        self.posted: list[str] = []

    def gh(self, args: Any) -> Any:
        if args[1].endswith("/pulls/7"):
            return {"head": {"sha": HEAD, "ref": "feat"}, "base": {"ref": "main"}}
        if args[1].endswith("/issues/7/comments"):
            return self.comments
        if args[1].endswith("/pulls/7/reviews"):
            return self.reviews
        raise AssertionError(args)

    def git(self, args: Any) -> str:
        if list(args) == ["rev-parse", "HEAD"]:
            return self.local_head
        if args[0] == "merge-base":
            return BASE
        if args[0] == "ls-remote":
            return f"{HEAD}\trefs/heads/feat"
        return ""

    def post(self, repo: str, pr: int, body: str) -> str:
        self.posted.append(body)
        return "https://github.com/o/r/pull/7#issuecomment-1"

    def deps(self) -> Any:
        def unused(*_: Any) -> Any:
            raise AssertionError("not used when recording")

        return local_review.Deps(
            gh=self.gh,
            git=self.git,
            run=unused,
            post=self.post,
            preflight=unused,
            sleep=lambda _s: None,
            writer_check=reviewer_state.ACCEPT_ALL,
        )


def _agent_state(tmp_path: Path, comments: list[dict[str, Any]]) -> dict[str, Any]:
    state: dict[str, Any] = reviewer_state.agent_review_state(
        comments,
        _adapter(tmp_path),
        RoundCaps(),
        HEAD,
        reviews=[],
        writer_check=reviewer_state.ACCEPT_ALL,
    )
    return state


def _adapter(tmp_path: Path, **keys: Any) -> Any:
    entry = {"kind": "local", "display_name": "Harness reviewer", **keys}
    return load(tmp_path, entry)


def _rec(
    tmp_path: Path,
    fake: _Fake,
    findings: Any = FINDINGS,
    *,
    final: bool = False,
    inline: bool = False,
    caps: Any = None,
) -> tuple[dict[str, Any], int]:
    text = findings if isinstance(findings, str) else json.dumps(findings)
    result: tuple[dict[str, Any], int] = local_review.record(
        "o/r",
        7,
        _adapter(tmp_path),
        caps or RoundCaps(local_before_final=2, local_after_final=1),
        fake.deps(),
        text,
        final=final,
        inline=inline,
    )
    return result


def marker_of(body: str) -> dict[str, Any]:
    match = reviewer_state._LOCAL_RECORD_RE.search(body)
    assert match
    parsed: dict[str, Any] = json.loads(match.group(1))
    return parsed


_n = iter(range(1, 1000))


def _prior(
    final: bool,
    head: str = HEAD,
    round_: int = 1,
    at: str | None = None,
    login: str = "dev",
) -> dict[str, Any]:
    tick = next(_n)
    when = at or f"2026-01-01T{tick // 3600:02d}:{tick // 60 % 60:02d}:{tick % 60:02d}Z"
    record = {
        "reviewer": "h",
        "head": head,
        "base": BASE,
        "round": round_,
        "phase": "before_final",
        "final": final,
        "findings": 0,
        "open": 0,
        "fresh_context": True,
    }
    return {
        "body": reviewer_state.local_review_marker(record),
        "created_at": when,
        "updated_at": when,
        "user": {"login": login},
    }


def test_a_final_round_is_recorded_with_its_counts(tmp_path: Path) -> None:
    fake = _Fake()
    result, code = _rec(tmp_path, fake, final=True)
    assert code == 0 and result["status"] == "reviewed"
    assert marker_of(fake.posted[0]) == {
        "reviewer": "h",
        "head": HEAD,
        "base": BASE,
        "round": 1,
        "phase": "before_final",
        "final": True,
        "findings": 2,
        "open": 1,
        "fresh_context": True,
        "engine": None,
    }
    assert "Harness reviewer" in fake.posted[0] and "final round" in fake.posted[0]
    assert "2 finding(s), 1 unanswered" in fake.posted[0]


def test_inline_records_fresh_context_false(tmp_path: Path) -> None:
    fake = _Fake()
    _rec(tmp_path, fake, final=True, inline=True)
    assert marker_of(fake.posted[0])["fresh_context"] is False
    assert "inline" in fake.posted[0]


def test_an_empty_final_round_is_clean(tmp_path: Path) -> None:
    fake = _Fake()
    _, code = _rec(tmp_path, fake, [], final=True)
    rec = marker_of(fake.posted[0])
    assert code == 0 and rec["findings"] == 0 and rec["open"] == 0


def test_a_file_level_finding_renders(tmp_path: Path) -> None:
    fake = _Fake()
    _rec(tmp_path, fake, final=True)
    assert "`src/a.py:12`" in fake.posted[0]
    assert "`src/a.py`" in fake.posted[0] and ":None" not in fake.posted[0]


@pytest.mark.parametrize(
    "bad",
    [
        {"severity": "major"},
        {"disposition": "maybe"},
        {"disposition": "won't fix:"},
        {"disposition": "follow-up: soon"},
        {"line": 0},
        {"extra": 1},
        {"title": "two\nlines"},
        {"path": "a\rb.py"},
        {"disposition": "won't fix: a\nb"},
    ],
)
def test_a_malformed_finding_is_a_usage_error(
    tmp_path: Path, bad: dict[str, Any]
) -> None:
    fake = _Fake()
    result, code = _rec(tmp_path, fake, [dict(_FIX, **bad)], final=True)
    assert code == 64 and result["status"] == "invalid_findings"
    assert "finding 0" in result["detail"] and fake.posted == []


def test_findings_that_are_not_json_are_a_usage_error(tmp_path: Path) -> None:
    fake = _Fake()
    _, code = _rec(tmp_path, fake, "not json", final=True)
    assert code == 64 and fake.posted == []


def test_disposition_kind_classifies() -> None:
    assert reviewer_state.disposition_kind("fix") == "fix"
    assert reviewer_state.disposition_kind("won't fix: why") == "wont_fix"
    assert reviewer_state.disposition_kind("follow-up: #12") == "follow_up"


def test_a_second_incremental_round_on_a_head_is_already_reviewed(
    tmp_path: Path,
) -> None:
    fake = _Fake(comments=[_prior(final=False)])
    result, code = _rec(tmp_path, fake)
    assert code == 0 and result["status"] == "already_reviewed"
    assert fake.posted == []


def test_a_final_round_may_be_recorded_again_on_the_same_head(tmp_path: Path) -> None:
    fake = _Fake(comments=[_prior(final=True)])
    result, code = _rec(tmp_path, fake, [], final=True)
    assert code == 0 and result["status"] == "reviewed"
    assert marker_of(fake.posted[0])["round"] == 2
    comments = fake.comments + [
        {"body": fake.posted[0], "created_at": "2027-01-01T00:00:00Z", "user": {}}
    ]
    state = reviewer_state.agent_review_state(
        comments,
        _adapter(tmp_path),
        RoundCaps(),
        HEAD,
        reviews=[],
        writer_check=reviewer_state.ACCEPT_ALL,
    )
    assert state["head_final"]["round"] == 2 and state["head_final"]["open"] == 0


def test_incremental_rounds_past_the_cap_are_budget_spent(tmp_path: Path) -> None:
    old = "4" * 40
    fake = _Fake(comments=[_prior(False, old, 1), _prior(False, old, 2)])
    result, code = _rec(tmp_path, fake)
    assert code == 65 and result["status"] == "budget_spent"
    assert fake.posted == []


def test_a_final_round_is_never_budget_spent(tmp_path: Path) -> None:
    old = "4" * 40
    fake = _Fake(comments=[_prior(False, old, 1), _prior(False, old, 2)])
    result, code = _rec(tmp_path, fake, final=True)
    assert code == 0 and result["status"] == "reviewed"


def test_a_head_mismatch_is_refused(tmp_path: Path) -> None:
    fake = _Fake(local_head="9" * 40)
    result, code = _rec(tmp_path, fake, final=True)
    assert code == 65 and result["status"] == "head_mismatch"
    assert fake.posted == []


def test_a_local_adapter_without_record_is_record_required(tmp_path: Path) -> None:
    result, code = local_review.review(
        "o/r", 7, _adapter(tmp_path), RoundCaps(), _Fake().deps()
    )
    assert code == 64 and result["status"] == "record_required"
    assert "harness.md" in result["detail"]


def test_record_on_a_pr_adapter_is_a_usage_error(tmp_path: Path) -> None:
    findings = tmp_path / "f.json"
    findings.write_text("[]")
    shipped = json.loads((_ROOT / ".github" / "pr-reviewer.json").read_text())
    shipped["active"] = "bugbot"
    config = tmp_path / "bot.json"
    config.write_text(json.dumps(shipped))
    assert (
        local_review.main(
            [
                "--repo",
                "o/r",
                "--pr",
                "7",
                "--record",
                str(findings),
                "--config",
                str(config),
            ]
        )
        == 64
    )


def test_record_reads_the_findings_file_and_a_missing_one_is_a_usage_error(
    tmp_path: Path,
) -> None:
    config = _write(tmp_path, {"h": {"kind": "local", "display_name": "H"}})
    code = local_review.main(
        [
            "--repo",
            "o/r",
            "--pr",
            "7",
            "--record",
            str(tmp_path / "missing.json"),
            "--config",
            str(config),
        ]
    )
    assert code == 64


def test_change_requests_after_the_first_final_add_incremental_rounds(
    tmp_path: Path,
) -> None:
    old = "4" * 40
    final = _prior(True, old, 1, at="2026-01-01T00:00:00Z")
    incremental = [_prior(False, old, n, at=f"2026-01-02T00:00:0{n}Z") for n in (1, 2)]
    reviews = [
        {
            "state": "CHANGES_REQUESTED",
            "submitted_at": "2026-01-03T00:00:00Z",
            "user": {"login": "boss"},
        }
    ]
    caps = RoundCaps(
        local_before_final=2, local_after_final=1, local_per_change_request=2
    )
    # cap after final = 1 + 1 request * 2 = 3; two used, so a third is allowed.
    fake = _Fake(comments=[final, *incremental], reviews=reviews)
    result, code = _rec(tmp_path, fake, caps=caps)
    assert code == 0 and result["status"] == "reviewed"
    assert marker_of(fake.posted[0])["round"] == 3
    assert marker_of(fake.posted[0])["phase"] == "after_final"
    # without the change request the cap of 1 is already spent
    result, code = _rec(tmp_path, _Fake(comments=[final, *incremental]), caps=caps)
    assert code == 65


def test_a_marker_from_a_non_writer_does_not_count(tmp_path: Path) -> None:
    fake = _Fake(comments=[_prior(final=False, login="stranger")])
    deps = fake.deps()._replace(
        writer_check=lambda login: "not_writer" if login == "stranger" else "writer"
    )
    result, code = local_review.record(
        "o/r", 7, _adapter(tmp_path), RoundCaps(), deps, "[]", final=False, inline=False
    )
    assert code == 0 and result["status"] == "reviewed"


def test_a_multiline_body_is_allowed(tmp_path: Path) -> None:
    fake = _Fake()
    _, code = _rec(tmp_path, fake, [dict(_FIX, body="a\nb")], final=True)
    assert code == 0


@pytest.mark.parametrize("root", [{}, "x", [1]])
def test_a_non_array_findings_root_is_invalid(tmp_path: Path, root: Any) -> None:
    fake = _Fake()
    result, code = _rec(tmp_path, fake, root, final=True)
    assert code == 64 and result["status"] == "invalid_findings"
    assert fake.posted == []


def test_a_follow_up_disposition_counts_as_answered(tmp_path: Path) -> None:
    fake = _Fake()
    follow = dict(_FIX, disposition="follow-up: #12")
    _, code = _rec(tmp_path, fake, [follow], final=True)
    rec = marker_of(fake.posted[0])
    assert code == 0 and rec["findings"] == 1 and rec["open"] == 0
    assert "— follow-up: #12" in fake.posted[0]


def test_a_finding_title_mentions_and_links_nobody(tmp_path: Path) -> None:
    """A title like ``@pytest.mark.timeout`` must not notify a GitHub user."""
    fake = _Fake()
    title = "Missing @someone's `@pytest.mark.timeout` (see #12)"
    follow = dict(_FIX, title=title, disposition="follow-up: #34")
    _, code = _rec(tmp_path, fake, [follow], final=True)
    assert code == 0
    line = next(x for x in fake.posted[0].splitlines() if x.startswith("- **"))
    # Everything between the path span and the disposition is the title span.
    shown = line.split("`src/a.py:12` ", 1)[1].rsplit(" — ", 1)[0]
    assert shown.startswith("``") and shown.endswith("``")
    assert title in shown
    # The disposition link to the follow-up issue still works.
    assert line.endswith("— follow-up: #34")


def test_a_reason_and_a_path_mention_nobody_and_keep_their_span(
    tmp_path: Path,
) -> None:
    fake = _Fake()
    wont = dict(
        _FIX,
        path="src/we`ird.py",
        disposition="won't fix: @someone covered this",
    )
    _, code = _rec(tmp_path, fake, [wont], final=True)
    assert code == 0
    line = next(x for x in fake.posted[0].splitlines() if x.startswith("- **"))
    assert "— won't fix: `@someone covered this`" in line
    assert "``src/we`ird.py:12``" in line


def test_the_record_mismatch_advice_differs_from_the_command_run_one(
    tmp_path: Path,
) -> None:
    """Pushing fix commits then re-recording would record against the wrong head."""
    fake = _Fake(local_head="9" * 40)
    result, _ = _rec(tmp_path, fake, final=True)
    detail = result["detail"]
    assert "rerun the review on the new head" in detail
    assert "record from the reviewed head" in detail
    run_detail = local_review._mismatch(_adapter(tmp_path), 7, HEAD, "9" * 40)[0][
        "detail"
    ]
    assert "rerun the review" not in run_detail and detail != run_detail


def test_record_on_a_pr_adapter_directly_is_a_usage_error() -> None:
    fake = _Fake()
    _, code = local_review.record(
        "o/r",
        7,
        reviewer_state.load_reviewer(key="coderabbit"),
        RoundCaps(),
        fake.deps(),
        "[]",
        final=True,
        inline=False,
    )
    assert code == 64 and fake.posted == []


def test_an_unverified_author_is_excluded_and_listed(tmp_path: Path) -> None:
    comments = [_prior(final=True, login="flaky")]
    state = reviewer_state.agent_review_state(
        comments,
        _adapter(tmp_path),
        RoundCaps(),
        HEAD,
        reviews=[],
        writer_check=lambda login: "unverified",
    )
    assert state["head_final"] is None and state["final_rounds"] == 0
    assert state["unverified_authors"] == ["flaky"]


# --- The engine a round ran through (#165) --------------------------------------


def _rec_engine(tmp_path: Path, skill: Any, **engine: str) -> str:
    fake = _Fake()
    _, code = local_review.record(
        "o/r",
        7,
        _adapter(tmp_path, review_skill=skill),
        RoundCaps(),
        fake.deps(),
        "[]",
        final=True,
        inline=False,
        **engine,
    )
    assert code == 0
    return fake.posted[0]


def test_the_record_names_its_engine(tmp_path: Path) -> None:
    body = _rec_engine(tmp_path, _SKILL, engine="cli:codex")
    assert marker_of(body)["engine"] == "cli:codex"
    assert "via `cli:codex`" in body
    assert "configured skill" not in body


def test_a_round_recorded_without_an_engine_claims_none(tmp_path: Path) -> None:
    """A forgotten flag must not say the prompt ran, or that the skill didn't."""
    body = _rec_engine(tmp_path, _SKILL)
    assert marker_of(body)["engine"] is None
    assert "engine not stated" in body
    assert "via" not in body and "configured skill" not in body


def test_a_prompt_round_says_it_is_not_the_configured_skills(tmp_path: Path) -> None:
    """True whether the skill was missing or ran and gave no usable reply."""
    body = _rec_engine(tmp_path, _SKILL, engine="prompt")
    assert "via `prompt`, not the configured skill `s:review`:" in body
    assert "configured skill" not in _rec_engine(
        tmp_path, _SKILL, engine="skill:s:review"
    )


def _record_args(tmp_path: Path, *extra: str) -> list[str]:
    config = _write(tmp_path, {"h": {"kind": "local", "display_name": "H"}})
    return ["--repo", "o/r", "--pr", "7", "--config", str(config), *extra]


@pytest.mark.parametrize(
    "engine", ["codex", "cli:", "skill:", "cli:a b", "cli:a`b", ""]
)
def test_a_malformed_engine_is_a_usage_error(
    tmp_path: Path, capsys: Any, engine: str
) -> None:
    findings = tmp_path / "f.json"
    findings.write_text("[]")
    args = _record_args(tmp_path, "--record", str(findings), "--engine", engine)
    assert local_review.main(args) == 64
    assert "--engine" in capsys.readouterr().err


def test_an_engine_without_a_record_is_a_usage_error(
    tmp_path: Path, capsys: Any
) -> None:
    assert local_review.main(_record_args(tmp_path, "--engine", "prompt")) == 64
    assert "need --record" in capsys.readouterr().err


# --- State for a local adapter --------------------------------------------------

OLD = "2" * 40


def _final_comment(
    open_: int, head: str = HEAD, round_: int = 1, reviewer: str = "h"
) -> dict[str, Any]:
    comment = _prior(final=True, head=head, round_=round_)
    record = marker_of(comment["body"])
    record.update(reviewer=reviewer, open=open_, findings=open_)
    comment["body"] = reviewer_state.local_review_marker(record)
    return comment


def _state(tmp_path: Path, comments: list[dict[str, Any]]) -> dict[str, Any]:
    def gh(args: Any) -> Any:
        if any("graphql" in str(a) for a in args):
            raise AssertionError(f"GraphQL read for a local adapter: {args}")
        if args[:2] == ["pr", "view"]:
            return {
                "headRefOid": HEAD,
                "baseRefName": "main",
                "mergeStateStatus": "CLEAN",
            }
        if args[1].endswith("/issues/7/comments"):
            return comments
        if args[1].endswith("/pulls/7/reviews"):
            return []
        raise AssertionError(args)

    state: dict[str, Any] = reviewer_state.collect_local_state(
        "o/r",
        7,
        _adapter(tmp_path),
        RoundCaps(),
        gh=gh,
        writer_check=reviewer_state.ACCEPT_ALL,
    )
    return state


def test_a_clean_final_on_the_head_passes(tmp_path: Path) -> None:
    s = _state(tmp_path, [_final_comment(0)])
    assert s["verdict"] == "pass" and s["final_review_outcome"] == "finished"
    assert s["needs_final_review"] is False
    assert s["head_sha"] == HEAD and s["base_ref"] == "main"
    assert s["merge_state_status"] == "CLEAN"
    assert s["reviewer"] == "h" and s["reviewer_name"] == "Harness reviewer"
    assert s["local_review"]["head_final"]["open"] == 0
    assert s["rate_limit"]["refused"] is False and s["round_budget"] is None


def test_an_open_finding_on_the_head_reads_findings(tmp_path: Path) -> None:
    s = _state(tmp_path, [_final_comment(1)])
    assert s["verdict"] == "findings" and s["final_review_outcome"] == "finished"
    assert s["local_review"]["head_final"]["open"] == 1


def test_no_final_on_the_head_reads_none(tmp_path: Path) -> None:
    s = _state(tmp_path, [_final_comment(0, head=OLD)])
    assert s["verdict"] == "none" and s["final_review_outcome"] == "not_requested"
    assert s["needs_final_review"] is True
    assert s["local_review"]["head_final"] is None


def test_another_reviewers_marker_does_not_count(tmp_path: Path) -> None:
    s = _state(tmp_path, [_final_comment(0, reviewer="coderabbit")])
    assert s["local_review"]["head_final"] is None and s["verdict"] == "none"


def test_the_newest_final_on_a_head_counts(tmp_path: Path) -> None:
    comments = [_final_comment(1, round_=1), _final_comment(0, round_=2)]
    s = _state(tmp_path, comments)
    assert s["verdict"] == "pass" and s["local_review"]["head_final"]["round"] == 2


def test_collect_state_never_reads_graphql_for_a_local_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def gh(args: Any) -> Any:
        if any("graphql" in str(a) for a in args):
            raise AssertionError("GraphQL")
        if args[:2] == ["pr", "view"]:
            return {"headRefOid": HEAD, "baseRefName": "main", "mergeStateStatus": "X"}
        return []

    monkeypatch.setattr(reviewer_state, "_gh_json", gh)
    s = reviewer_state.collect_state("o/r", 7, _adapter(tmp_path), RoundCaps())
    assert s["verdict"] == "none" and s["unthreaded_findings"] == []


# --- The gates ------------------------------------------------------------------

NAME = "Harness reviewer"


def _gstate(final: dict[str, Any] | None, **local: Any) -> dict[str, Any]:
    return {
        "head_sha": HEAD,
        "reviewer_name": NAME,
        "verdict": "none" if final is None else "pass",
        "open_findings": [],
        "unindexed_threads": 0,
        "local_review": {
            "configured": True,
            "kind": "local",
            "head_final": final,
            "unverified_authors": [],
            **local,
        },
    }


def _final(open_: int = 0, findings: int | None = None, **over: Any) -> dict[str, Any]:
    record = {
        "round": 1,
        "findings": open_ if findings is None else findings,
        "open": open_,
        "fresh_context": True,
    }
    record.update(over)
    return record


def test_gate_with_no_final_round_names_the_command() -> None:
    assert review_gate.gate_status(_gstate(None)) == (
        "failure",
        (
            f"{NAME}: no final round on {HEAD[:7]}: "
            "record one with local_review.py --record --final"
        ),
    )


def test_gate_names_the_access_check_for_unverified_authors() -> None:
    state = _gstate(None, unverified_authors=["mallory", "eve"])
    assert review_gate.gate_status(state) == (
        "failure",
        (
            f"{NAME}: could not verify write access for mallory, eve; "
            "see references/reviewers/harness.md"
        ),
    )


def test_gate_fails_on_unanswered_findings() -> None:
    assert review_gate.gate_status(_gstate(_final(open_=2, findings=3))) == (
        "failure",
        f"{NAME}: 2 finding(s) unanswered on {HEAD[:7]}",
    )


def test_gate_passes_on_an_answered_final_round() -> None:
    assert review_gate.gate_status(_gstate(_final(open_=0, findings=3))) == (
        "success",
        f"{NAME}: final round on {HEAD[:7]}, 3 finding(s) answered",
    )


def test_gate_marks_an_inline_final_round() -> None:
    status, text = review_gate.gate_status(_gstate(_final(fresh_context=False)))
    assert status == "success" and text.endswith(" (inline)")


def test_gate_on_a_moved_head_names_the_new_head(tmp_path: Path) -> None:
    # The PR head moved to HEAD after a clean final round on OLD: the real state
    # path drops the old round, and the gate names the new head, not the old one.
    state = _state(tmp_path, [_final_comment(0, head=OLD)])
    status, text = review_gate.gate_status(state)
    assert status == "failure" and HEAD[:7] in text and OLD[:7] not in text


def test_the_new_gate_path_beats_the_old_local_review_branch() -> None:
    # configured is True here too: kind must be checked first.
    assert review_gate.gate_status(_gstate(_final()))[0] == "success"


def _merge(**over: Any) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "check_conclusions": {},
        "merge_state_status": "CLEAN",
        "unresolved_thread_total": 0,
        "reviewer_verdict": "none",
        "reviewer_name": NAME,
        "agent_review": True,
        "agent_final": None,
    }
    kwargs.update(over)
    report: dict[str, Any] = merge_gate.evaluate_gate(**kwargs)
    return report


def test_merge_gate_blocks_without_a_final_round() -> None:
    report = _merge()
    assert report["blockers"] == [
        (
            f"{NAME} has no final round on the current head "
            "\u2014 record one with local_review.py --record --final"
        )
    ]
    assert "trigger" not in " ".join(report["blockers"])


def test_merge_gate_blocks_on_unanswered_findings() -> None:
    report = _merge(agent_final=_final(open_=2))
    assert report["blockers"] == [f"2 {NAME} finding(s) unanswered on the current head"]


def test_merge_gate_passes_on_an_answered_final_round() -> None:
    report = _merge(agent_final=_final(open_=0, findings=2), reviewer_verdict="pass")
    assert report["mergeable"] is True and report["blockers"] == []


def test_merge_gate_gives_no_trigger_or_final_comment_advice() -> None:
    report = _merge(
        reviewer_verdict="none",
        final_review_outcome="not_requested",
        trigger_comment="@bot review",
        final_review_comment="@bot full review",
    )
    text = " ".join(report["blockers"])
    assert "@bot" not in text and "trigger" not in text


def test_want_gates_a_local_adapter_in_the_usual_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _gstate(_final())
    monkeypatch.setattr(
        review_gate.reviewer_state, "collect_state", lambda r, p, a: state
    )
    monkeypatch.setattr(review_gate, "_bot_lane", lambda r, p, h: (h, None))
    monkeypatch.setattr(review_gate, "_docs_only", lambda r, p, h: None)
    owners = ("failure", "CODEOWNERS approval missing")
    monkeypatch.setattr(review_gate, "ownership_gate_status", lambda r, p, h: owners)
    assert review_gate._want("o/r", 7, _adapter_obj())[1] == owners
    monkeypatch.setattr(review_gate, "ownership_gate_status", lambda r, p, h: None)
    assert review_gate._want("o/r", 7, _adapter_obj())[1][0] == "success"
    monkeypatch.setattr(review_gate, "_docs_only", lambda r, p, h: ("success", "docs"))
    assert review_gate._want("o/r", 7, _adapter_obj())[1] == ("success", "docs")
    monkeypatch.setattr(review_gate, "ownership_gate_status", lambda r, p, h: owners)
    lane = ("success", "release-pin")
    monkeypatch.setattr(review_gate, "_bot_lane", lambda r, p, h: (h, lane))
    assert review_gate._want("o/r", 7, _adapter_obj())[1] == lane


def _adapter_obj() -> Any:
    return object()  # collect_state is stubbed: the adapter is never read


def test_collect_and_evaluate_passes_a_local_adapter_through_the_agent_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = _adapter(tmp_path)
    state = _gstate(_final(open_=1))
    monkeypatch.setattr(
        merge_gate, "load_config", lambda p=None: (adapter, RoundCaps(), [])
    )
    monkeypatch.setattr(
        merge_gate,
        "_gh_json",
        lambda a: {
            "state": "OPEN",
            "mergeStateStatus": "CLEAN",
            "headRefOid": HEAD,
            "baseRefName": "main",
        },
    )
    monkeypatch.setattr(merge_gate, "branch_rules", lambda r, b: [])
    monkeypatch.setattr(merge_gate, "check_conclusions", lambda r, h: {})
    monkeypatch.setattr(merge_gate, "unresolved_threads", lambda r, p: 0)
    monkeypatch.setattr(
        merge_gate.human_review, "standing_requests", lambda r, p, b: []
    )
    monkeypatch.setattr(
        merge_gate.reviewer_state, "collect_state", lambda r, p, a, c: state
    )
    report = merge_gate.collect_and_evaluate("o/r", 7)
    assert f"1 {NAME} finding(s) unanswered on the current head" in report["blockers"]


@pytest.mark.parametrize(
    "bad",
    [
        {"open": None},
        {"open": "1"},
        {"open": True},
        {"open": 2, "findings": 1},
        {"findings": -1},
        {"final": "yes"},
    ],
    ids=["missing-open", "str-open", "bool-open", "open-gt-findings", "neg", "final"],
)
def test_a_malformed_final_record_does_not_count(
    tmp_path: Path, bad: dict[str, Any]
) -> None:
    comment = _final_comment(0)
    record = marker_of(comment["body"])
    record.update(bad)
    record = {k: v for k, v in record.items() if not (k == "open" and v is None)}
    comment["body"] = reviewer_state.local_review_marker(record)
    s = _state(tmp_path, [comment])
    assert s["verdict"] == "none" and s["local_review"]["head_final"] is None
    status, text = review_gate.gate_status(s)
    assert status == "failure" and "no final round" in text
