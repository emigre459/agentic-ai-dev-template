"""Writer-only markers: a harness round counts only from a repo writer (#164)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from test_harness_reviewer import (
    HEAD,
    RoundCaps,
    _adapter,
    _final_comment,
    _prior,
    local_review,
    review_gate,
    reviewer_state,
)


def _err(stderr: str) -> subprocess.CalledProcessError:
    return subprocess.CalledProcessError(1, ["gh"], stderr=stderr)


class _Perm:
    """A fake ``gh`` answering the collaborator-permission endpoint."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.calls: list[str] = []

    def __call__(self, args: Any) -> Any:
        assert args[0] == "api", args
        self.calls.append(args[1])
        answer = self.answers[args[1].split("/")[-2]]
        if isinstance(answer, Exception):
            raise answer
        return answer


def _verdict(answer: Any) -> str:
    check = reviewer_state.make_writer_check("o/r", gh=_Perm({"u": answer}))
    verdict: str = check("u")
    return verdict


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ({"permission": "admin"}, "writer"),
        ({"permission": "write"}, "writer"),
        ({"permission": "write", "role_name": "maintain"}, "writer"),
        ({"permission": "read", "role_name": "triage"}, "not_writer"),
        ({"permission": "read"}, "not_writer"),
        ({"permission": "none"}, "not_writer"),
        (_err("gh: Not Found (HTTP 404)"), "unverified"),
        (_err("HTTP 404"), "unverified"),
        (_err("gh: Must have push access (HTTP 403)"), "unverified"),
        (_err(""), "unverified"),
        ({}, "unverified"),
        (None, "unverified"),
        (json.JSONDecodeError("Expecting value", "<html>", 0), "unverified"),
        (FileNotFoundError(2, "No such file or directory", "gh"), "unverified"),
    ],
)
def test_permission_maps_to_a_verdict(answer: Any, expected: str) -> None:
    assert _verdict(answer) == expected


def test_one_gh_call_per_login() -> None:
    fake = _Perm({"a": {"permission": "write"}, "b": {"permission": "read"}})
    check = reviewer_state.make_writer_check("o/r", gh=fake)
    assert [check(x) for x in ("a", "b", "a", "b", "a")] == [
        "writer",
        "not_writer",
        "writer",
        "not_writer",
        "writer",
    ]
    assert fake.calls == [
        "repos/o/r/collaborators/a/permission",
        "repos/o/r/collaborators/b/permission",
    ]


def test_the_cache_is_per_checker() -> None:
    fake = _Perm({"a": {"permission": "write"}})
    reviewer_state.make_writer_check("o/r", gh=fake)("a")
    reviewer_state.make_writer_check("o/r", gh=fake)("a")
    assert len(fake.calls) == 2


def _state(
    tmp_path: Path, comments: list[dict[str, Any]], perms: _Perm
) -> dict[str, Any]:
    def gh(args: Any) -> Any:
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
        writer_check=reviewer_state.make_writer_check("o/r", gh=perms),
    )
    return state


def _final_by(login: str) -> dict[str, Any]:
    comment = _final_comment(0)
    comment["user"] = {"login": login}
    return comment


def test_a_non_writers_final_marker_fails_the_gate(tmp_path: Path) -> None:
    perms = _Perm({"mallory": {"permission": "read"}})
    state = _state(tmp_path, [_final_by("mallory")], perms)
    assert state["local_review"]["head_final"] is None
    status, text = review_gate.gate_status(state)
    assert status == "failure" and "no final round" in text


def test_a_writers_final_marker_passes_the_gate(tmp_path: Path) -> None:
    perms = _Perm({"dev": {"permission": "write", "role_name": "maintain"}})
    state = _state(tmp_path, [_final_by("dev")], perms)
    assert state["local_review"]["head_final"]["open"] == 0
    assert review_gate.gate_status(state)[0] == "success"


def test_an_unverifiable_author_fails_closed_and_is_named(tmp_path: Path) -> None:
    perms = _Perm({"eve": _err("gh: Forbidden (HTTP 403)")})
    state = _state(tmp_path, [_final_by("eve")], perms)
    assert state["local_review"]["head_final"] is None
    status, text = review_gate.gate_status(state)
    assert status == "failure"
    assert "could not verify write access for eve" in text


def test_a_non_writers_incremental_markers_do_not_spend_the_budget(
    tmp_path: Path,
) -> None:
    comments = [
        dict(_prior(False, round_=n), user={"login": "mallory"}) for n in (1, 2, 3)
    ]
    check = reviewer_state.make_writer_check(
        "o/r", gh=_Perm({"mallory": {"permission": "read"}})
    )
    records, unverified = reviewer_state.agent_round_records(
        comments, _adapter(tmp_path), check
    )
    assert records == [] and unverified == []
    state = reviewer_state.agent_review_state(
        comments, _adapter(tmp_path), RoundCaps(), HEAD, reviews=[], writer_check=check
    )
    assert state["before_final"]["used"] == 0


def test_the_defaults_fail_closed(tmp_path: Path) -> None:
    assert reviewer_state.REJECT_ALL("anyone") == "unverified"
    assert (
        local_review.Deps._field_defaults["writer_check"] is reviewer_state.REJECT_ALL
    )
    with pytest.raises(TypeError):
        reviewer_state.agent_review_state(  # type: ignore[call-arg]
            [], _adapter(tmp_path), RoundCaps(), HEAD, reviews=[]
        )
    with pytest.raises(TypeError):
        reviewer_state.collect_local_state(  # type: ignore[call-arg]
            "o/r", 7, _adapter(tmp_path), RoundCaps(), gh=_Perm({})
        )


def test_collect_state_uses_the_repo_writer_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    def gh(args: Any) -> Any:
        seen.append(args[1] if args[0] == "api" else " ".join(args[:2]))
        if args[:2] == ["pr", "view"]:
            return {
                "headRefOid": HEAD,
                "baseRefName": "main",
                "mergeStateStatus": "CLEAN",
            }
        if args[1].endswith("/issues/7/comments"):
            return [_final_by("mallory")]
        if args[1].endswith("/pulls/7/reviews"):
            return []
        if args[1] == "repos/o/r/collaborators/mallory/permission":
            return {"permission": "read"}
        raise AssertionError(args)

    monkeypatch.setattr(reviewer_state, "_gh_json", gh)
    state = reviewer_state.collect_state("o/r", 7, _adapter(tmp_path), RoundCaps())
    assert state["local_review"]["head_final"] is None
    assert "repos/o/r/collaborators/mallory/permission" in seen


def test_real_deps_checks_writers_for_the_repo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        local_review,
        "_gh_json",
        lambda args: {"permission": "read"} if "collaborators" in args[1] else None,
    )
    deps = local_review.real_deps("o/r")
    assert deps.writer_check("someone") == "not_writer"
