"""Tests for ``upgrade-deps/scripts/setup_skills_update_app.py``.

The script lives outside the importable package tree, so it is loaded by path. A
fake ``gh`` on ``GH_CMD`` logs every call's argv and stdin as JSON lines and answers
from a small config file. The App's private key in the canned conversion response
holds the marker ``SECRET``: the tests check that the marker never reaches argv,
stdout, stderr, a repr, or an error message. The one-shot callback listener is
exercised on loopback only.
"""

from __future__ import annotations

import html
import importlib.util
import io
import json
import queue
import re
import stat
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

_SCRIPT = (
    Path(__file__).resolve().parents[2]
    / ".agents"
    / "skills"
    / "upgrade-deps"
    / "scripts"
    / "setup_skills_update_app.py"
)

# Ceiling for a loopback round trip; the tests wait on the real event, not a sleep.
_LOOPBACK_CEILING = 10.0

PEM = "-----BEGIN RSA PRIVATE KEY-----\nSECRET\n-----END RSA PRIVATE KEY-----\n"
CONVERSION = {
    "id": 42,
    "slug": "acme-skills",
    "pem": PEM,
    "client_id": "Iv1.abc",
    "client_secret": "shh",
    "webhook_secret": None,
    "owner": {"login": "owner"},
}


def _load() -> ModuleType:
    name = "setup_skills_update_app"
    spec = importlib.util.spec_from_file_location(name, _SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


app = _load()


_FAKE_GH = r"""
import base64, json, os, sys

WORKFLOW = "jobs:\n  skills-update:\n    runs-on: ubuntu-latest\n    environment: skills-update\n"

args = sys.argv[1:]
stdin = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()
with open(os.environ["FAKE_LOG"], "a") as fh:
    fh.write(json.dumps({"argv": args, "stdin": stdin}) + "\n")
cfg = json.load(open(os.environ["FAKE_CFG"]))
if args[:2] == ["auth", "status"]:
    sys.exit(0 if cfg.get("authed", True) else 1)
path = next((a for a in args[1:] if a.startswith(("repos/", "orgs/"))), "")
method = args[args.index("-X") + 1] if "-X" in args else "GET"
not_found = "gh: Not Found (HTTP 404)\n"
if args[:1] == ["api"] and "/contents/.github/workflows/" in path:
    if cfg.get("workflow_missing"):
        sys.stderr.write(not_found)
        sys.exit(1)
    print(base64.b64encode(cfg.get("workflow", WORKFLOW).encode()).decode())
    sys.exit(0)
if args[:1] == ["api"] and path.endswith("/environments/skills-update/secrets"):
    if cfg.get("env_secrets_error"):
        sys.stderr.write(cfg["env_secrets_error"] + "\n")
        sys.exit(1)
    for name in cfg.get("env_secrets", []):
        print(name)
    sys.exit(0)
if args[:1] == ["api"] and path.endswith("/environments/skills-update") and method == "GET":
    if cfg.get("env_existing") is None:
        sys.stderr.write(not_found)
        sys.exit(1)
    env = {"name": "skills-update", "deployment_branch_policy": cfg["env_existing"]}
    # gh applies --jq .deployment_branch_policy itself; mirror that.
    print(json.dumps(env["deployment_branch_policy"] if "--jq" in args else env))
    sys.exit(0)
if args[:1] == ["api"] and path.endswith("/environments/skills-update"):
    if cfg.get("env_put_error"):
        sys.stderr.write(cfg["env_put_error"] + "\n")
        sys.exit(1)
    print(json.dumps({"name": "skills-update"}))
    sys.exit(0)
if args[:1] == ["api"] and "/deployment-branch-policies" in path:
    if method == "GET":
        policies = cfg.get("policies", [])
        print(json.dumps({"total_count": len(policies), "branch_policies": policies}))
    sys.exit(0)
if args[:1] == ["api"] and (
    path.endswith("/actions/secrets") or path.endswith("/actions/organization-secrets")
):
    if cfg.get("secrets_list_error"):
        sys.stderr.write(cfg["secrets_list_error"] + "\n")
        sys.exit(1)
    key = "repo_secrets" if path.endswith("/actions/secrets") else "org_visible_secrets"
    for name in cfg.get(key, []):
        print(name)
    sys.exit(0)
if args[:1] == ["api"] and args[1].startswith("repos/"):
    owner = args[1].split("/")[1]
    kind = cfg.get("owner_type") or ("Organization" if owner == "acme" else "User")
    print(json.dumps({
        "admin": cfg.get("admin", True),
        "owner_type": kind,
        "id": cfg.get("repo_id", 777),
        "default_branch": cfg.get("default_branch", "main"),
        "private": cfg.get("private", False),
    }))
    sys.exit(0)
if args[:1] == ["api"] and "/actions/secrets/" in " ".join(args):
    # GET orgs/<org>/actions/secrets/<NAME>, or
    # PUT orgs/<org>/actions/secrets/<NAME>/repositories/<repo_id>.
    path = args[3] if args[1:3] == ["-X", "PUT"] else args[1]
    name = path.split("/actions/secrets/")[1].split("/")[0]
    if name in cfg.get("org_secrets", []):
        print(json.dumps({"name": name}))
        sys.exit(0)
    sys.stderr.write("gh: Not Found (HTTP 404)\n")
    sys.exit(1)
if args[:2] == ["api", "user"]:
    print(cfg.get("user", "owner"))
    sys.exit(0)
if args[:3] == ["api", "-X", "POST"] and "/app-manifests/" in args[3]:
    print(json.dumps(cfg["conversion"]))
    sys.exit(0)
if args[:2] == ["secret", "set"]:
    if cfg.get("fail_secret") == args[2]:
        # Simulate a gh that echoes what it was given into its error output.
        sys.stderr.write("gh: could not set secret: " + stdin + "\n")
        print(stdin)
        sys.exit(1)
    sys.exit(0)
sys.stderr.write("fake gh: unexpected call\n")
sys.exit(2)
"""


class FakeGh:
    """A fake ``gh`` executable wired up through ``GH_CMD``."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        bin_dir = root / "bin"
        bin_dir.mkdir(parents=True)
        impl = bin_dir / "gh_impl.py"
        impl.write_text(_FAKE_GH)
        wrapper = bin_dir / "gh"
        wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{impl}" "$@"\n')
        wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
        self.log = root / "gh.log"
        self.cfg = root / "gh.json"
        self.configure()
        monkeypatch.setenv("GH_CMD", str(wrapper))
        monkeypatch.setenv("FAKE_LOG", str(self.log))
        monkeypatch.setenv("FAKE_CFG", str(self.cfg))

    def configure(self, **over: Any) -> None:
        cfg: dict[str, Any] = {"conversion": CONVERSION}
        cfg.update(over)
        self.cfg.write_text(json.dumps(cfg))

    def calls(self) -> list[dict[str, Any]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]


@pytest.fixture
def gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeGh:
    return FakeGh(tmp_path / "fake", monkeypatch)


def _creds() -> Any:
    return app.AppCredentials(
        app_id=42, client_id="Iv1.abc", slug="acme-skills", pem=PEM
    )


ORG_SECRETS = ["SKILLS_UPDATE_APP_CLIENT_ID", "SKILLS_UPDATE_APP_PRIVATE_KEY"]
EXISTING = ["--repo", "acme/repo", "--org", "acme", "--existing-app", "acme-skills"]
INSTALL_URL = "https://github.com/apps/acme-skills/installations/new"


# --------------------------------------------------------------------------- #
# Pure pieces
# --------------------------------------------------------------------------- #


def test_manifest_is_private_minimal_and_webhookless() -> None:
    redirect = "http://127.0.0.1:5555/callback"
    manifest = app.build_manifest("owner/repo", redirect)
    assert manifest["default_permissions"] == {
        "contents": "write",
        "pull_requests": "write",
    }
    assert manifest["public"] is False
    assert manifest["hook_attributes"]["active"] is False
    assert manifest["hook_attributes"]["url"] == "https://github.com/owner/repo"
    assert manifest["url"] == "https://github.com/owner/repo"
    assert manifest["redirect_url"] == redirect
    assert manifest["name"] == "repo-skills-update"
    assert "default_events" not in manifest or manifest["default_events"] == []
    assert app.build_manifest("owner/repo", redirect, name="x")["name"] == "x"


def test_registration_url_user_vs_org() -> None:
    assert app.registration_url(None) == "https://github.com/settings/apps/new"
    assert (
        app.registration_url("acme")
        == "https://github.com/organizations/acme/settings/apps/new"
    )


def test_form_posts_manifest_and_state() -> None:
    manifest = app.build_manifest("owner/repo", "http://127.0.0.1:1/callback")
    manifest["name"] = 'quote " and <tag> & amp'
    action = app.registration_url(None) + "?state=st8"
    page = app.form_html(action, manifest, "st8")
    form = re.search(r"<form[^>]*>", page)
    assert form is not None
    assert 'method="post"' in form.group(0)
    assert "state=st8" in form.group(0)
    value = re.search(r'name="manifest" value="([^"]*)"', page)
    assert value is not None
    assert json.loads(html.unescape(value.group(1))) == manifest
    assert re.search(r'name="state" value="st8"', page)
    assert "submit()" in page


def test_parse_callback() -> None:
    url = "http://127.0.0.1:5555/callback?code=abc123&state=good"
    assert app.parse_callback(url, "good") == "abc123"
    assert app.parse_callback("/callback?code=abc123&state=good", "good") == "abc123"
    with pytest.raises(ValueError, match="state"):
        app.parse_callback(url, "other")
    with pytest.raises(ValueError, match="state"):
        app.parse_callback("/callback?code=abc123", "good")
    assert app.parse_callback("  abc123\n", "good", allow_bare=True) == "abc123"
    with pytest.raises(ValueError):
        app.parse_callback("abc123", "good")
    with pytest.raises(ValueError, match="code"):
        app.parse_callback("/callback?state=good", "good")
    with pytest.raises(ValueError, match="code"):
        app.parse_callback("", "good", allow_bare=True)
    # The code goes into an API path, so anything but a plain token is refused.
    with pytest.raises(ValueError, match="code"):
        app.parse_callback("/callback?code=..%2Fuser&state=good", "good")
    with pytest.raises(ValueError, match="code"):
        app.parse_callback("../user", "good", allow_bare=True)
    # A crafted non-ASCII state is refused, not a crash.
    with pytest.raises(ValueError, match="state"):
        app.parse_callback("/callback?code=abc&state=%C3%A9", "good")


def test_credentials_repr_hides_the_key() -> None:
    creds = _creds()
    assert "SECRET" not in repr(creds)
    assert "SECRET" not in str(creds)
    assert "acme-skills" in repr(creds)
    assert creds.pem == PEM


def test_write_lane_file_creates_merges_and_dedupes(tmp_path: Path) -> None:
    path = tmp_path / ".github" / "skills-update-lane.json"
    assert app.write_lane_file(path, "acme-skills[bot]") is True
    text = path.read_text()
    assert text.endswith("\n")
    assert json.loads(text) == {
        "branch": "skills-update",
        "authors": ["acme-skills[bot]"],
    }
    assert app.write_lane_file(path, "acme-skills[bot]") is False
    assert path.read_text() == text

    path.write_text(
        json.dumps({"branch": "nightly", "authors": ["someone"], "extra": 1}) + "\n"
    )
    assert app.write_lane_file(path, "acme-skills[bot]") is True
    data = json.loads(path.read_text())
    assert data == {
        "branch": "nightly",
        "authors": ["someone", "acme-skills[bot]"],
        "extra": 1,
    }
    assert path.read_text() == json.dumps(data, indent=2) + "\n"


def test_write_lane_file_refuses_a_broken_file(tmp_path: Path) -> None:
    path = tmp_path / "lane.json"
    path.write_text("[1, 2]\n")
    with pytest.raises(SystemExit, match="lane.json"):
        app.write_lane_file(path, "acme-skills[bot]")
    path.write_text("{not json")
    with pytest.raises(SystemExit, match="lane.json"):
        app.write_lane_file(path, "acme-skills[bot]")


# --------------------------------------------------------------------------- #
# The loopback listener
# --------------------------------------------------------------------------- #


def _serve_in_thread(state: str, timeout: float) -> tuple[threading.Thread, Any, Any]:
    ports: queue.Queue[int] = queue.Queue()
    outcome: dict[str, Any] = {}

    def run() -> None:
        try:
            outcome["code"] = app.wait_for_callback(0, state, timeout, ready=ports.put)
        except (ValueError, TimeoutError) as exc:
            outcome["error"] = exc

    thread = threading.Thread(target=run)
    thread.start()
    return thread, ports, outcome


def test_wait_for_callback_returns_the_code_on_loopback() -> None:
    thread, ports, outcome = _serve_in_thread("st8", _LOOPBACK_CEILING)
    port = ports.get(timeout=_LOOPBACK_CEILING)
    # A stray request (a favicon) is answered and ignored.
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(f"http://127.0.0.1:{port}/favicon.ico")
    url = f"http://127.0.0.1:{port}/callback?code=abc123&state=st8"
    with urllib.request.urlopen(url, timeout=_LOOPBACK_CEILING) as resp:
        body = resp.read().decode()
    thread.join(_LOOPBACK_CEILING)
    assert outcome == {"code": "abc123"}
    assert "close this tab" in body
    assert "abc123" not in body


def test_wait_for_callback_refuses_a_wrong_state() -> None:
    thread, ports, outcome = _serve_in_thread("st8", _LOOPBACK_CEILING)
    port = ports.get(timeout=_LOOPBACK_CEILING)
    url = f"http://127.0.0.1:{port}/callback?code=abc123&state=evil"
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(url, timeout=_LOOPBACK_CEILING)
    err.value.close()
    thread.join(_LOOPBACK_CEILING)
    assert isinstance(outcome.get("error"), ValueError)


def test_wait_for_callback_times_out() -> None:
    with pytest.raises(TimeoutError):
        app.wait_for_callback(0, "st8", 0.05)


# --------------------------------------------------------------------------- #
# gh calls
# --------------------------------------------------------------------------- #


def test_convert_manifest_posts_the_code(gh: FakeGh) -> None:
    creds = app.convert_manifest("abc123")
    assert (creds.app_id, creds.client_id, creds.slug, creds.pem) == (
        42,
        "Iv1.abc",
        "acme-skills",
        PEM,
    )
    (call,) = gh.calls()
    assert call["argv"] == ["api", "-X", "POST", "/app-manifests/abc123/conversions"]


@pytest.mark.parametrize(
    "broken",
    [
        {"id": 42, "client_id": "Iv23li", "slug": "acme-skills", "pem": None},
        {"id": 42, "client_id": "Iv23li", "slug": "acme-skills", "pem": ""},
        {"id": 42, "client_id": "Iv23li", "slug": "", "pem": PEM},
        {"id": 42, "client_id": "Iv23li", "slug": None, "pem": PEM},
        {"id": "42", "client_id": "Iv23li", "slug": "acme-skills", "pem": PEM},
        {"id": True, "client_id": "Iv23li", "slug": "acme-skills", "pem": PEM},
        {"id": 42, "slug": "acme-skills", "pem": PEM},
        {"id": 42, "client_id": "", "slug": "acme-skills", "pem": PEM},
        {"id": 42, "client_id": None, "slug": "acme-skills", "pem": PEM},
        {"id": 42, "client_id": 7, "slug": "acme-skills", "pem": PEM},
    ],
)
def test_convert_manifest_requires_real_fields(
    gh: FakeGh, broken: dict[str, Any]
) -> None:
    gh.configure(conversion=broken)
    with pytest.raises(SystemExit) as err:
        app.convert_manifest("abc123")
    assert "SECRET" not in str(err.value)
    assert "BEGIN" not in str(err.value)


def test_convert_manifest_failure_never_echoes_the_response(gh: FakeGh) -> None:
    gh.configure(conversion={"slug": "acme-skills", "pem": PEM})  # no id
    with pytest.raises(SystemExit) as err:
        app.convert_manifest("abc123")
    assert "SECRET" not in str(err.value)
    assert err.value.__suppress_context__ or err.value.__context__ is None


def test_set_secrets_sends_the_key_on_stdin_only(gh: FakeGh) -> None:
    app.set_secrets("owner/repo", _creds(), None)
    calls = gh.calls()
    assert all("SECRET" not in arg for call in calls for arg in call["argv"])
    by_name = {call["argv"][2]: call for call in calls}
    id_call = by_name["SKILLS_UPDATE_APP_CLIENT_ID"]
    key_call = by_name["SKILLS_UPDATE_APP_PRIVATE_KEY"]
    assert id_call["argv"][:3] == ["secret", "set", "SKILLS_UPDATE_APP_CLIENT_ID"]
    assert "--body" in id_call["argv"]
    assert id_call["argv"][id_call["argv"].index("--body") + 1] == "Iv1.abc"
    assert key_call["stdin"] == PEM
    assert "--body" not in key_call["argv"]
    for call in calls:
        assert call["argv"][call["argv"].index("--repo") + 1] == "owner/repo"


def test_org_secrets_are_scoped_to_the_repo(gh: FakeGh) -> None:
    app.set_secrets("acme/repo", _creds(), "acme")
    calls = gh.calls()
    assert len(calls) == 2
    for call in calls:
        argv = call["argv"]
        assert "--repo" not in argv
        tail = argv[argv.index("--org") :]
        assert tail[:6] == [
            "--org",
            "acme",
            "--visibility",
            "selected",
            "--repos",
            "repo",
        ]


def test_failed_gh_call_never_leaks_the_key(gh: FakeGh) -> None:
    gh.configure(fail_secret="SKILLS_UPDATE_APP_PRIVATE_KEY")
    with pytest.raises(SystemExit) as err:
        app.set_secrets("owner/repo", _creds(), None)
    message = str(err.value)
    assert "SECRET" not in message
    assert "secret set" in message
    assert err.value.__suppress_context__ or err.value.__context__ is None


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #


def _feed(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))


def _enter_repo(root: Path, monkeypatch: pytest.MonkeyPatch, sub: str = "") -> None:
    """Make ``root`` a git work tree and run from it (or from ``root/sub``)."""
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    where = root / sub
    where.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(where)


def test_main_refuses_without_admin(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(admin=False)
    _enter_repo(tmp_path, monkeypatch)
    assert app.main(["--repo", "owner/repo", "--no-browser"]) == 1
    assert "admin" in capsys.readouterr().err
    assert not any("app-manifests" in " ".join(c["argv"]) for c in gh.calls())


def test_main_refuses_without_gh_auth(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(authed=False)
    _enter_repo(tmp_path, monkeypatch)
    assert app.main(["--repo", "owner/repo", "--no-browser"]) == 1
    assert "gh auth login" in capsys.readouterr().err


def test_main_refuses_an_org_repo_without_org(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _enter_repo(tmp_path, monkeypatch)
    assert app.main(["--repo", "acme/repo", "--no-browser"]) == 1
    assert "--org acme" in capsys.readouterr().err
    assert app.main(["--repo", "acme/repo", "--org", "other", "--no-browser"]) == 1
    assert "acme" in capsys.readouterr().err


def test_main_refuses_org_flags_on_a_personal_repo(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _enter_repo(tmp_path, monkeypatch)
    assert app.main(["--repo", "owner/repo", "--org", "owner", "--no-browser"]) == 1
    assert "personal" in capsys.readouterr().err
    argv = ["--repo", "owner/repo", "--org", "owner", "--org-secrets", "--no-browser"]
    assert app.main(argv) == 1
    assert "personal" in capsys.readouterr().err
    assert not any("app-manifests" in " ".join(c["argv"]) for c in gh.calls())


def test_main_collaborator_on_a_personal_repo_is_told_only_the_owner_can(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(user="helper")
    _enter_repo(tmp_path, monkeypatch)
    assert app.main(["--repo", "owner/repo", "--no-browser"]) == 1
    err = capsys.readouterr().err
    assert "only owner" in err
    assert "--org" not in err
    assert not any("app-manifests" in " ".join(c["argv"]) for c in gh.calls())


def test_main_writes_the_lane_file_at_the_repo_root(
    gh: FakeGh, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enter_repo(tmp_path, monkeypatch, sub="deep/inside")
    gh.configure(org_secrets=ORG_SECRETS)
    _feed(monkeypatch, "\n")
    assert app.main([*EXISTING, "--no-browser"]) == 0
    lane = tmp_path / ".github" / "skills-update-lane.json"
    assert json.loads(lane.read_text())["authors"] == ["acme-skills[bot]"]
    assert not (tmp_path / "deep" / "inside" / ".github").exists()


def test_main_refuses_outside_a_git_work_tree(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    outside = tmp_path / "not-a-repo"
    outside.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.chdir(outside)
    assert app.main(["--repo", "owner/repo", "--no-browser"]) == 1
    assert "git" in capsys.readouterr().err
    assert not any("app-manifests" in " ".join(c["argv"]) for c in gh.calls())


def test_main_existing_app_adds_the_repo_to_the_org_secrets(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A second repo joins the org secrets' lists; nothing replaces them."""
    _enter_repo(tmp_path, monkeypatch)
    gh.configure(org_secrets=ORG_SECRETS, repo_id=777)
    opened: list[str] = []

    def fake_open(url: str) -> bool:
        opened.append(url)
        return True

    monkeypatch.setattr(app.webbrowser, "open", fake_open)
    _feed(monkeypatch, "\n")
    assert app.main(EXISTING) == 0
    assert opened == [INSTALL_URL]
    calls = [c["argv"] for c in gh.calls()]
    joined = [" ".join(argv) for argv in calls]
    assert not any("app-manifests" in j or "secret set" in j for j in joined)
    puts = [argv for argv in calls if argv[1:3] == ["-X", "PUT"]]
    assert puts == [
        [
            "api",
            "-X",
            "PUT",
            f"orgs/acme/actions/secrets/{name}/repositories/777",
        ]
        for name in ORG_SECRETS
    ]
    lane = json.loads((tmp_path / ".github" / "skills-update-lane.json").read_text())
    assert lane["authors"] == ["acme-skills[bot]"]
    out = capsys.readouterr().out
    assert "skills-update-lane.json" in out
    assert "acme/repo" in out and "org secrets" in out
    assert "you confirmed the install" in out
    assert "workflow_dispatch" in out or "workflow run" in out


def test_main_existing_app_refuses_a_personal_repo(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _enter_repo(tmp_path, monkeypatch)
    gh.configure(org_secrets=ORG_SECRETS)
    _feed(monkeypatch, "\n")
    argv = ["--repo", "owner/repo", "--existing-app", "acme-skills", "--no-browser"]
    assert app.main(argv) == 1
    captured = capsys.readouterr()
    assert "personal" in captured.err
    assert "its own App" in captured.err and "PAT" in captured.err
    assert INSTALL_URL not in captured.out
    joined = [" ".join(c["argv"]) for c in gh.calls()]
    assert not any("PUT" in j or "secret set" in j for j in joined)
    assert not (tmp_path / ".github").exists()


def test_main_existing_app_needs_the_matching_org(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _enter_repo(tmp_path, monkeypatch)
    gh.configure(org_secrets=ORG_SECRETS)
    argv = ["--repo", "acme/repo", "--existing-app", "acme-skills", "--no-browser"]
    assert app.main(argv) == 1
    assert "--org acme" in capsys.readouterr().err
    assert app.main([*argv, "--org", "other"]) == 1
    assert "--org acme" in capsys.readouterr().err
    assert not any("PUT" in " ".join(c["argv"]) for c in gh.calls())


def test_main_existing_app_fails_clearly_without_the_org_secrets(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _enter_repo(tmp_path, monkeypatch)
    gh.configure(org_secrets=[])
    _feed(monkeypatch, "\n")
    assert app.main([*EXISTING, "--no-browser"]) == 1
    captured = capsys.readouterr()
    assert "SKILLS_UPDATE_APP_CLIENT_ID" in captured.err
    assert "acme" in captured.err and "--org-secrets" in captured.err
    assert INSTALL_URL not in captured.out
    assert not (tmp_path / ".github").exists()


def test_main_existing_app_eof_at_the_install_prompt_is_not_a_confirmation(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Run by an agent with no terminal, the install prompt reads end of input."""
    _enter_repo(tmp_path, monkeypatch)
    gh.configure(org_secrets=ORG_SECRETS)
    _feed(monkeypatch, "")
    assert app.main([*EXISTING, "--no-browser"]) == 0
    out = capsys.readouterr().out
    assert "you confirmed" not in out
    done = out[out.index("Done:") :]
    assert "not confirmed" in done
    assert INSTALL_URL in done
    assert "Actions tab" in done


def test_main_branch_flag_names_the_lane_branch(
    gh: FakeGh, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enter_repo(tmp_path, monkeypatch)
    gh.configure(org_secrets=ORG_SECRETS)
    _feed(monkeypatch, "\n")
    assert app.main([*EXISTING, "--no-browser", "--branch", "nightly-skills"]) == 0
    lane = json.loads((tmp_path / ".github" / "skills-update-lane.json").read_text())
    assert lane == {"branch": "nightly-skills", "authors": ["acme-skills[bot]"]}


def test_main_refuses_a_malformed_branch(
    gh: FakeGh, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enter_repo(tmp_path, monkeypatch)
    with pytest.raises(SystemExit) as err:
        app.main([*EXISTING, "--no-browser", "--branch", "bad branch"])
    assert err.value.code == 2


def test_main_no_lane_leaves_the_file_alone(
    gh: FakeGh, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enter_repo(tmp_path, monkeypatch)
    _feed(monkeypatch, "\n")
    gh.configure(org_secrets=ORG_SECRETS)
    assert app.main([*EXISTING, "--no-lane", "--no-browser"]) == 0
    assert not (tmp_path / ".github").exists()


def _forms(out: str) -> list[Path]:
    return [Path(p) for p in re.findall(r"(\S+\.html)", out)]


def test_main_create_flow_end_to_end(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _enter_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(app, "_new_state", lambda: "fixedstate")
    redirect = "http://127.0.0.1:9/callback?code=abc123&state=fixedstate"
    _feed(monkeypatch, redirect + "\n\n")
    assert app.main(["--repo", "owner/repo", "--no-browser"]) == 0
    captured = capsys.readouterr()
    assert "SECRET" not in captured.out + captured.err
    assert "https://github.com/apps/acme-skills/installations/new" in captured.out
    assert "abc123" not in captured.out + captured.err

    calls = [c["argv"] for c in gh.calls()]
    assert ["api", "-X", "POST", "/app-manifests/abc123/conversions"] in calls
    names = [argv[2] for argv in calls if argv[:2] == ["secret", "set"]]
    assert names == ["SKILLS_UPDATE_APP_CLIENT_ID", "SKILLS_UPDATE_APP_PRIVATE_KEY"]
    assert all("SECRET" not in arg for argv in calls for arg in argv)

    lane = json.loads((tmp_path / ".github" / "skills-update-lane.json").read_text())
    assert lane == {"branch": "skills-update", "authors": ["acme-skills[bot]"]}
    # Nothing in the working tree holds the key.
    for path in tmp_path.rglob("*"):
        if path.is_file() and "fake" not in path.parts:
            assert "SECRET" not in path.read_text(errors="replace")


def test_main_create_flow_refuses_a_pasted_wrong_state(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _enter_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(app, "_new_state", lambda: "fixedstate")
    _feed(monkeypatch, "http://127.0.0.1:9/callback?code=abc123&state=evil\n")
    assert app.main(["--repo", "owner/repo", "--no-browser"]) == 1
    assert "state" in capsys.readouterr().err
    assert not any("app-manifests" in " ".join(c["argv"]) for c in gh.calls())


def test_main_create_flow_through_the_listener(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The browser path: the opened form's redirect lands on the local listener."""
    _enter_repo(tmp_path, monkeypatch)
    gh.configure(user="acme")
    opened: list[str] = []
    pages: list[str] = []
    replies: queue.Queue[str] = queue.Queue()

    def fake_open(url: str) -> bool:
        opened.append(url)
        if url.startswith("file:"):
            page = Path(urllib.parse.urlsplit(url).path).read_text()
            pages.append(page)
            action = re.search(r'<form[^>]*action="([^"]*)"', page)
            value = re.search(r'name="manifest" value="([^"]*)"', page)
            assert action and value
            state = urllib.parse.parse_qs(
                urllib.parse.urlsplit(html.unescape(action.group(1))).query
            )["state"][0]
            redirect = json.loads(html.unescape(value.group(1)))["redirect_url"]
            target = f"{redirect}?code=abc123&state={state}"

            def hit() -> None:
                with urllib.request.urlopen(target, timeout=_LOOPBACK_CEILING) as r:
                    replies.put(r.read().decode())

            threading.Thread(target=hit).start()
        return True

    monkeypatch.setattr(app.webbrowser, "open", fake_open)
    _feed(monkeypatch, "\n")
    argv = ["--repo", "acme/repo", "--org", "acme", "--org-secrets"]
    assert app.main(argv) == 0
    assert "close this tab" in replies.get(timeout=_LOOPBACK_CEILING)
    assert opened[0].startswith("file:")
    assert "organizations/acme/settings/apps/new?state=" in pages[0]
    # The form (state included) is cleaned up once the code is in.
    assert not Path(urllib.parse.urlsplit(opened[0]).path).exists()
    assert opened[1] == "https://github.com/apps/acme-skills/installations/new"
    calls = [c["argv"] for c in gh.calls()]
    assert ["api", "-X", "POST", "/app-manifests/abc123/conversions"] in calls
    for argv_ in calls:
        if argv_[:2] == ["secret", "set"]:
            assert "--org" in argv_ and "--repos" in argv_
    captured = capsys.readouterr()
    assert "SECRET" not in captured.out + captured.err
    # The listener doesn't log the request line: it carries the one-time code.
    assert "abc123" not in captured.out + captured.err


def test_main_secret_failure_explains_recovery_without_the_key(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _enter_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(app, "_new_state", lambda: "fixedstate")
    gh.configure(fail_secret="SKILLS_UPDATE_APP_PRIVATE_KEY")
    _feed(monkeypatch, "http://127.0.0.1:9/callback?code=abc123&state=fixedstate\n")
    assert app.main(["--repo", "owner/repo", "--no-browser"]) == 1
    captured = capsys.readouterr()
    assert "SECRET" not in captured.out + captured.err
    assert "new private key" in captured.err
    assert "https://github.com/settings/apps/acme-skills" in captured.err
    assert (
        "gh secret set SKILLS_UPDATE_APP_PRIVATE_KEY --env skills-update "
        "--repo owner/repo < the-key.pem"
    ) in captured.err
    # --existing-app needs org secrets, so a personal repo finishes by hand.
    assert "--existing-app" not in captured.err
    assert INSTALL_URL in captured.err
    assert "skills-update-lane.json" in captured.err
    assert not (tmp_path / ".github").exists()


def test_main_org_secret_failure_shows_the_org_scoped_recovery(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _enter_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(app, "_new_state", lambda: "fixedstate")
    gh.configure(fail_secret="SKILLS_UPDATE_APP_PRIVATE_KEY")
    _feed(monkeypatch, "http://127.0.0.1:9/callback?code=abc123&state=fixedstate\n")
    argv = ["--repo", "acme/repo", "--org", "acme", "--org-secrets", "--no-browser"]
    assert app.main(argv) == 1
    err = capsys.readouterr().err
    assert "SECRET" not in err
    assert "https://github.com/organizations/acme/settings/apps/acme-skills" in err
    assert (
        "gh secret set SKILLS_UPDATE_APP_PRIVATE_KEY --org acme --visibility "
        "selected --repos repo < the-key.pem"
    ) in err
    assert "--repo acme/repo <" not in err
    assert "--existing-app acme-skills --org acme" in err


def test_main_org_secrets_refuses_when_the_org_already_has_them(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An existing org secret belongs to an App already; never overwrite it."""
    _enter_repo(tmp_path, monkeypatch)
    gh.configure(org_secrets=["SKILLS_UPDATE_APP_CLIENT_ID"])
    opened: list[str] = []

    def fake_open(url: str) -> bool:
        opened.append(url)
        return True

    def no_listener(*args: Any, **kwargs: Any) -> str:
        raise AssertionError("the listener must not start")

    monkeypatch.setattr(app.webbrowser, "open", fake_open)
    monkeypatch.setattr(app, "wait_for_callback", no_listener)
    _feed(monkeypatch, "")
    argv = ["--repo", "acme/repo", "--org", "acme", "--org-secrets"]
    assert app.main(argv) == 1
    err = capsys.readouterr().err
    assert "SKILLS_UPDATE_APP_CLIENT_ID" in err and "--existing-app" in err
    assert opened == []
    joined = [" ".join(c["argv"]) for c in gh.calls()]
    assert not any("app-manifests" in j or "secret set" in j for j in joined)


# --- The skills-update environment (#97) ------------------------------------------

ENV_PATH = "repos/owner/repo/environments/skills-update"
POLICIES_PATH = ENV_PATH + "/deployment-branch-policies"
MAIN_POLICY = {"id": 1, "name": "main", "type": "branch"}


def _argvs(gh: FakeGh) -> list[list[str]]:
    return [c["argv"] for c in gh.calls()]


def _policy_posts(gh: FakeGh) -> list[list[str]]:
    return [a for a in _argvs(gh) if "POST" in a and POLICIES_PATH in a]


def test_ensure_environment_creates_it_with_a_default_branch_policy(
    gh: FakeGh,
) -> None:
    app.ensure_environment("owner/repo", "main")
    put = next(c for c in gh.calls() if ENV_PATH in c["argv"] and "PUT" in c["argv"])
    assert put["argv"] == ["api", "-X", "PUT", ENV_PATH, "--input", "-"]
    assert json.loads(put["stdin"]) == {
        "deployment_branch_policy": {
            "protected_branches": False,
            "custom_branch_policies": True,
        }
    }
    (post,) = _policy_posts(gh)
    assert "name=main" in post and "type=branch" in post


def test_ensure_environment_names_a_non_main_default_branch(gh: FakeGh) -> None:
    app.ensure_environment("owner/repo", "trunk")
    (post,) = _policy_posts(gh)
    assert "name=trunk" in post


def test_ensure_environment_is_idempotent(gh: FakeGh) -> None:
    gh.configure(policies=[MAIN_POLICY])
    app.ensure_environment("owner/repo", "main")
    assert _policy_posts(gh) == []


def test_ensure_environment_refuses_an_extra_policy(gh: FakeGh) -> None:
    gh.configure(
        policies=[MAIN_POLICY, {"id": 7, "name": "release/*", "type": "branch"}]
    )
    with pytest.raises(app.SetupError) as exc:
        app.ensure_environment("owner/repo", "main")
    message = str(exc.value)
    assert "release/*" in message
    assert POLICIES_PATH + "/7" in message
    assert _policy_posts(gh) == []


def test_ensure_environment_refuses_a_tag_policy_named_like_the_branch(
    gh: FakeGh,
) -> None:
    # A tag rule named "main" is not the branch rule; it widens who can deploy.
    gh.configure(policies=[{"id": 3, "name": "main", "type": "tag"}])
    with pytest.raises(app.SetupError):
        app.ensure_environment("owner/repo", "main")


def test_ensure_environment_public_failure_raises(gh: FakeGh) -> None:
    gh.configure(env_put_error="gh: Not Found (HTTP 404)")
    with pytest.raises(app.SetupError):
        app.ensure_environment("owner/repo", "main")


def test_ensure_environment_failure_on_a_private_repo_fails_closed(gh: FakeGh) -> None:
    # Live check G (#97): a GitHub Free private repo gets the environment too, so a
    # failed PUT is never read as "no environments on this plan": it stops, with
    # GitHub's own error, instead of quietly keeping repo-level secrets.
    gh.configure(env_put_error="gh: Not Found (HTTP 404)")
    with pytest.raises(app.SetupError) as exc:
        app.ensure_environment("owner/repo", "main")
    assert "HTTP 404" in str(exc.value)
    assert not any(POLICIES_PATH in a for a in _argvs(gh))
    assert not hasattr(app, "EnvironmentsUnavailable")


def test_ensure_environment_other_failures_raise(gh: FakeGh) -> None:
    for error in ("gh: Forbidden (HTTP 403)", "gh: Server Error (HTTP 502)"):
        gh.configure(env_put_error=error)
        with pytest.raises(app.SetupError):
            app.ensure_environment("owner/repo", "main")


_JOB = "jobs:\n  skills-update:\n    runs-on: ubuntu-latest\n"


@pytest.mark.parametrize(
    "snippet",
    [
        "    environment: skills-update\n",
        '    environment: "skills-update"\n',
        "    environment: 'skills-update'\n",
        "    environment:\n      name: skills-update\n",
        "    environment:  skills-update   # default branch only\n",
    ],
    ids=["bare", "double-quoted", "single-quoted", "mapping", "comment"],
)
def test_workflow_uses_environment_accepts_forms(gh: FakeGh, snippet: str) -> None:
    gh.configure(workflow=_JOB + snippet)
    assert app.workflow_uses_environment("owner/repo", "main") is True
    (read,) = [a for a in _argvs(gh) if any("/contents/" in x for x in a)]
    assert any(x.endswith("skills-update.yml?ref=main") for x in read)


@pytest.mark.parametrize(
    "workflow",
    [
        _JOB,
        _JOB + "    environment: skills-update-staging\n",
        _JOB + "    # environment: skills-update\n",
    ],
    ids=["absent", "other-name", "commented-out"],
)
def test_workflow_uses_environment_false_without_the_line(
    gh: FakeGh, workflow: str
) -> None:
    gh.configure(workflow=workflow)
    assert app.workflow_uses_environment("owner/repo", "main") is False


def test_workflow_uses_environment_false_when_the_file_is_missing(gh: FakeGh) -> None:
    gh.configure(workflow_missing=True)
    assert app.workflow_uses_environment("owner/repo", "main") is False


def test_leftover_secrets_splits_repo_and_org(gh: FakeGh) -> None:
    gh.configure(
        repo_secrets=["SKILLS_UPDATE_TOKEN", "OTHER"],
        org_visible_secrets=["SKILLS_UPDATE_APP_PRIVATE_KEY", "NPM_TOKEN"],
    )
    assert app.leftover_secrets("acme/repo", org_owned=True) == (
        ["SKILLS_UPDATE_TOKEN"],
        ["SKILLS_UPDATE_APP_PRIVATE_KEY"],
    )


def test_leftover_secrets_skips_org_lookup_for_a_personal_repo(gh: FakeGh) -> None:
    gh.configure(repo_secrets=["SKILLS_UPDATE_APP_CLIENT_ID"])
    assert app.leftover_secrets("owner/repo", org_owned=False) == (
        ["SKILLS_UPDATE_APP_CLIENT_ID"],
        [],
    )
    assert not any(any("organization-secrets" in x for x in a) for a in _argvs(gh))


def test_preflight_reads_the_default_branch(gh: FakeGh) -> None:
    gh.configure(default_branch="trunk")
    checked = app._preflight("owner/repo", want_root=False)
    assert checked.default_branch == "trunk"


def _create(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str] | None = None,
) -> int:
    """Run the App-creation flow with a pasted redirect and a confirmed install."""
    _enter_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(app, "_new_state", lambda: "fixedstate")
    _feed(monkeypatch, "http://127.0.0.1:9/callback?code=abc123&state=fixedstate\n\n")
    return app.main(argv or ["--repo", "owner/repo", "--no-browser"])


def _secret_sets(gh: FakeGh) -> list[list[str]]:
    return [a for a in _argvs(gh) if a[:2] == ["secret", "set"]]


def _index_of(gh: FakeGh, needle: str) -> int:
    return next(i for i, a in enumerate(_argvs(gh)) if any(needle in x for x in a))


def test_main_create_flow_sets_environment_secrets(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _create(gh, tmp_path, monkeypatch) == 0
    sets = _secret_sets(gh)
    assert [a[2] for a in sets] == [
        "SKILLS_UPDATE_APP_CLIENT_ID",
        "SKILLS_UPDATE_APP_PRIVATE_KEY",
    ]
    for argv in sets:
        i = argv.index("--env")
        assert argv[i : i + 4] == ["--env", "skills-update", "--repo", "owner/repo"]
    # The environment and the workflow check come before anyone clicks Create.
    assert _index_of(gh, ENV_PATH) < _index_of(gh, "/app-manifests/")
    assert _index_of(gh, "/contents/") < _index_of(gh, "/app-manifests/")
    out = capsys.readouterr().out
    assert "skills-update environment" in out
    assert "SECRET" not in out


def test_main_refuses_when_the_workflow_lacks_the_environment(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(workflow=_JOB)
    assert _create(gh, tmp_path, monkeypatch) == 1
    err = capsys.readouterr().err
    assert "    environment:\n      name: skills-update\n      deployment: false" in err
    assert ".github/workflows/skills-update.yml" in err and "merge" in err
    assert not any("/app-manifests/" in x for a in _argvs(gh) for x in a)
    assert _secret_sets(gh) == []


def test_main_environment_failure_stops_before_the_app(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(private=True, env_put_error="gh: Not Found (HTTP 404)")
    assert _create(gh, tmp_path, monkeypatch) == 1
    err = capsys.readouterr().err
    assert "gh: Not Found (HTTP 404)" in err
    assert not any("/app-manifests/" in x for a in _argvs(gh) for x in a)
    assert _secret_sets(gh) == []


def test_main_paid_private_env_failure_stops_before_the_app(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gh.configure(private=True, env_put_error="gh: Forbidden (HTTP 403)")
    assert _create(gh, tmp_path, monkeypatch) == 1
    assert not any("/app-manifests/" in x for a in _argvs(gh) for x in a)


def test_main_reports_repo_level_leftovers_without_deleting(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(repo_secrets=["SKILLS_UPDATE_APP_CLIENT_ID", "SKILLS_UPDATE_TOKEN"])
    assert _create(gh, tmp_path, monkeypatch) == 0
    out = capsys.readouterr().out
    assert "gh secret delete SKILLS_UPDATE_APP_CLIENT_ID --repo owner/repo" in out
    assert "gh secret delete SKILLS_UPDATE_TOKEN --repo owner/repo" in out
    assert "any branch" in out
    assert not any("delete" in x.lower() for a in _argvs(gh) for x in a)


def test_main_reports_org_level_leftovers_without_deleting(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(org_visible_secrets=ORG_SECRETS)
    argv = ["--repo", "acme/repo", "--org", "acme", "--no-browser"]
    assert _create(gh, tmp_path, monkeypatch, argv) == 0
    out = capsys.readouterr().out
    assert (
        "gh api -X DELETE "
        "orgs/acme/actions/secrets/SKILLS_UPDATE_APP_PRIVATE_KEY/repositories/777"
    ) in out
    assert "other repos" in out
    assert not any(a[1:3] == ["-X", "DELETE"] for a in _argvs(gh))


def test_main_org_secrets_mode_skips_the_environment_and_warns(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    argv = ["--repo", "acme/repo", "--org", "acme", "--org-secrets", "--no-browser"]
    assert _create(gh, tmp_path, monkeypatch, argv) == 0
    assert not any(
        "/environments/" in x or "/contents/" in x for a in _argvs(gh) for x in a
    )
    assert "can't be limited to a branch" in capsys.readouterr().out


def test_main_existing_app_warns_of_the_gap(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _enter_repo(tmp_path, monkeypatch)
    gh.configure(org_secrets=ORG_SECRETS)
    monkeypatch.setattr(app.webbrowser, "open", lambda url: True)
    _feed(monkeypatch, "\n")
    assert app.main(EXISTING) == 0
    assert not any("/environments/" in x for a in _argvs(gh) for x in a)
    assert "can't be limited to a branch" in capsys.readouterr().out


def _env_only(
    gh: FakeGh, monkeypatch: pytest.MonkeyPatch, repo: str = "owner/repo"
) -> int:
    # Needs no checkout and reads no stdin: no lane file, no install prompt.
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    return app.main(["--repo", repo, "--environment-only"])


def test_environment_only_creates_the_environment_and_prints_steps(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    assert _env_only(gh, monkeypatch) == 0
    assert any(ENV_PATH in a and "PUT" in a for a in _argvs(gh))
    assert not any("/app-manifests/" in x for a in _argvs(gh) for x in a)
    assert _secret_sets(gh) == []
    out = capsys.readouterr().out
    assert (
        "gh secret set SKILLS_UPDATE_TOKEN --env skills-update --repo owner/repo" in out
    )
    assert (
        "gh secret set SKILLS_UPDATE_APP_PRIVATE_KEY --env skills-update "
        "--repo owner/repo < the-key.pem"
    ) in out
    assert "--body <client-id>" in out
    assert not (tmp_path / ".github").exists()


def test_environment_only_repo_leftover_says_delete_old_key(
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(repo_secrets=["SKILLS_UPDATE_APP_PRIVATE_KEY"])
    assert _env_only(gh, monkeypatch) == 0
    out = capsys.readouterr().out
    assert "gh secret delete SKILLS_UPDATE_APP_PRIVATE_KEY --repo owner/repo" in out
    assert "delete the old key" in out


def test_environment_only_shared_org_app_never_deletes_the_key(
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(org_visible_secrets=ORG_SECRETS)
    assert _env_only(gh, monkeypatch, "acme/repo") == 0
    out = capsys.readouterr().out
    assert "additional" in out
    assert (
        "orgs/acme/actions/secrets/SKILLS_UPDATE_APP_PRIVATE_KEY/repositories/777"
    ) in out
    assert "delete the old key" not in out
    assert not any(a[1:3] == ["-X", "DELETE"] for a in _argvs(gh))


@pytest.mark.parametrize(
    "extra",
    [["--org", "acme", "--org-secrets"], ["--org", "acme", "--existing-app", "x"]],
    ids=["org-secrets", "existing-app"],
)
def test_environment_only_refuses_org_flags(
    extra: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        app.main(["--repo", "acme/repo", "--environment-only", *extra])
    assert exc.value.code == 2
    assert "--environment-only can't be used with" in capsys.readouterr().err


def test_environment_only_environment_failure_stops(
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(private=True, env_put_error="gh: Not Found (HTTP 404)")
    assert _env_only(gh, monkeypatch) == 1
    captured = capsys.readouterr()
    assert "HTTP 404" in captured.err
    assert "gh secret set" not in captured.out


def test_environment_only_refuses_without_the_workflow_line(
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(workflow=_JOB)
    assert _env_only(gh, monkeypatch) == 1
    assert "      name: skills-update" in capsys.readouterr().err


def test_environment_only_pat_leftover_mentions_no_app_key(
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(repo_secrets=["SKILLS_UPDATE_TOKEN"])
    assert _env_only(gh, monkeypatch) == 0
    out = capsys.readouterr().out
    assert "gh secret delete SKILLS_UPDATE_TOKEN --repo owner/repo" in out
    assert "delete the old key" not in out


# --- #135: the leftover warning, and which environment secrets are set -------------

CLIENT_ID = "SKILLS_UPDATE_APP_CLIENT_ID"
KEY = "SKILLS_UPDATE_APP_PRIVATE_KEY"
PAT = "SKILLS_UPDATE_TOKEN"


def _warning_placement(out: str, command: str, after: str) -> None:
    """Check the warning prints once, unbulleted, after ``command``, before ``after``."""
    assert out.count(app.LEFTOVER_WARNING) == 1
    lines = out.splitlines()
    at = next(i for i, line in enumerate(lines) if app.LEFTOVER_WARNING in line)
    assert not lines[at].lstrip().startswith("- ")
    assert next(i for i, line in enumerate(lines) if command in line) < at
    assert at < next(i for i, line in enumerate(lines) if after in line)


def test_move_steps_returns_only_commands() -> None:
    assert app.move_steps("owner/repo", 777, None, [PAT], []) == [
        "gh secret delete SKILLS_UPDATE_TOKEN --repo owner/repo"
    ]
    assert app.move_steps("owner/repo", 777, None, [], []) == []


def test_main_leftover_warning_prints_once_after_the_commands(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(repo_secrets=[PAT])
    assert _create(gh, tmp_path, monkeypatch) == 0
    _warning_placement(
        capsys.readouterr().out,
        "gh secret delete SKILLS_UPDATE_TOKEN --repo owner/repo",
        "Prove the install",
    )


def test_environment_only_leftover_warning_prints_once(
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(repo_secrets=[PAT])
    assert _env_only(gh, monkeypatch) == 0
    _warning_placement(
        capsys.readouterr().out,
        "gh secret delete SKILLS_UPDATE_TOKEN --repo owner/repo",
        "Prove it",
    )


def test_environment_only_no_leftovers_prints_no_warning(
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _env_only(gh, monkeypatch) == 0
    out = capsys.readouterr().out
    assert "remove the copies" not in out
    assert app.LEFTOVER_WARNING not in out


_PAT_STEP = "gh secret set SKILLS_UPDATE_TOKEN --env skills-update --repo owner/repo"
_KEY_STEP = (
    "gh secret set SKILLS_UPDATE_APP_PRIVATE_KEY --env skills-update "
    "--repo owner/repo < the-key.pem"
)
_CLIENT_STEP = "--body <client-id>"


def test_environment_secrets_lists_known_names_in_order(gh: FakeGh) -> None:
    gh.configure(env_secrets=[PAT, "OTHER", CLIENT_ID])
    assert app.environment_secrets("owner/repo") == [CLIENT_ID, PAT]


@pytest.mark.parametrize(
    "present",
    [[PAT], [CLIENT_ID, KEY], [PAT, CLIENT_ID, KEY]],
    ids=["pat", "app", "both"],
)
def test_environment_only_all_set_says_nothing_to_set(
    present: list[str],
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(env_secrets=present)
    assert _env_only(gh, monkeypatch) == 0
    out = capsys.readouterr().out
    assert "Already set in the environment: " in out
    assert all(name in out for name in present)
    assert "Nothing to set." in out
    assert "gh secret set" not in out


def test_environment_only_half_app_prints_only_the_missing_key_step(
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(env_secrets=[CLIENT_ID])
    assert _env_only(gh, monkeypatch) == 0
    out = capsys.readouterr().out
    assert _KEY_STEP in out
    assert _PAT_STEP not in out
    assert _CLIENT_STEP not in out
    assert "Nothing to set." not in out


def test_environment_only_pat_plus_half_app_is_not_complete(
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The workflow fails on half an App even with the PAT set (skills-update.yml,
    # "Detect configured secrets"), so this is not "nothing to set".
    gh.configure(env_secrets=[PAT, CLIENT_ID])
    assert _env_only(gh, monkeypatch) == 0
    out = capsys.readouterr().out
    assert "Nothing to set." not in out
    assert _KEY_STEP in out
    assert (
        "gh secret delete SKILLS_UPDATE_APP_CLIENT_ID --env skills-update "
        "--repo owner/repo"
    ) in out


def test_environment_only_half_app_prints_only_the_missing_client_id_step(
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(env_secrets=[KEY])
    assert _env_only(gh, monkeypatch) == 0
    out = capsys.readouterr().out
    assert _CLIENT_STEP in out
    assert "< the-key.pem" not in out
    assert _PAT_STEP not in out


def test_environment_only_none_set_prints_both_options(
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _env_only(gh, monkeypatch) == 0
    out = capsys.readouterr().out
    assert _PAT_STEP in out and _KEY_STEP in out and _CLIENT_STEP in out
    assert "Already set" not in out


def test_environment_only_unreadable_env_secrets_prints_full_steps(
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(env_secrets_error="gh: HTTP 403")
    assert _env_only(gh, monkeypatch) == 0
    out = capsys.readouterr().out
    assert "Couldn't check which secrets are already set" in out
    assert _PAT_STEP in out and _KEY_STEP in out and _CLIENT_STEP in out


def test_environment_only_key_already_set_skips_the_old_key_note(
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(env_secrets=[CLIENT_ID, KEY], repo_secrets=[KEY])
    assert _env_only(gh, monkeypatch) == 0
    out = capsys.readouterr().out
    assert "gh secret delete SKILLS_UPDATE_APP_PRIVATE_KEY --repo owner/repo" in out
    assert "delete the old key" not in out


# --- #136: no identifier names a secret's name; the output doesn't change -----------
# CodeQL's clear-text-logging query decides sensitivity from identifier names, so the
# name-holding identifiers avoid "secret"/"key". These pin the printed text across that
# rename (and any later one).

_DONE_BLOCK = (
    "Done:\n"
    "  - Created the App acme-skills (id 42, client id Iv1.abc).\n"
    "  - Set SKILLS_UPDATE_APP_CLIENT_ID and SKILLS_UPDATE_APP_PRIVATE_KEY on the skills-update environment of owner/repo (default branch main only).\n"
    "  - Install page opened for owner/repo (you confirmed the install).\n"
    "  - .github/skills-update-lane.json added acme-skills[bot].\n"
    "Next:\n"
    "  - Commit .github/skills-update-lane.json and merge it to the default branch: the review gate reads it from there.\n"
    '  - Prove the install: run "skills update" by hand from the Actions tab (gh workflow run skills-update.yml --repo owner/repo).\n'
)


def test_main_done_lines_are_unchanged(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _create(gh, tmp_path, monkeypatch) == 0
    out = capsys.readouterr().out
    assert out[out.index("Done:\n") :] == _DONE_BLOCK


def test_main_existing_app_done_line_is_unchanged(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _enter_repo(tmp_path, monkeypatch)
    gh.configure(org_secrets=ORG_SECRETS, repo_id=777)
    monkeypatch.setattr(app.webbrowser, "open", lambda url: True)
    _feed(monkeypatch, "\n")
    assert app.main(EXISTING) == 0
    assert (
        "  - Added acme/repo to the org secrets SKILLS_UPDATE_APP_CLIENT_ID and "
        "SKILLS_UPDATE_APP_PRIVATE_KEY of acme (other repos keep theirs).\n"
    ) in capsys.readouterr().out


@pytest.mark.parametrize(
    ("cfg", "expected"),
    [
        pytest.param(
            {},
            (
                "The skills-update environment of owner/repo is ready: only the default branch main can use it.\n"
                "Put the secrets in it (each `gh secret set` prompts or reads stdin; never put a token in argv):\n"
                "  - A PAT: gh secret set SKILLS_UPDATE_TOKEN --env skills-update --repo owner/repo\n"
                "  - A GitHub App: copy its Client ID from https://github.com/settings/apps/<app-slug>, run gh secret set SKILLS_UPDATE_APP_CLIENT_ID --env skills-update --repo owner/repo --body <client-id>, generate a new private key on the same page, run gh secret set SKILLS_UPDATE_APP_PRIVATE_KEY --env skills-update --repo owner/repo < the-key.pem, then delete the downloaded file.\n"
                'Prove it: run "skills update" by hand (gh workflow run skills-update.yml --repo owner/repo).\n'
            ),
            id="none",
        ),
        pytest.param(
            {"env_secrets": ["SKILLS_UPDATE_TOKEN"]},
            (
                "The skills-update environment of owner/repo is ready: only the default branch main can use it.\n"
                "Already set in the environment: SKILLS_UPDATE_TOKEN.\n"
                "Nothing to set.\n"
                'Prove it: run "skills update" by hand (gh workflow run skills-update.yml --repo owner/repo).\n'
            ),
            id="pat",
        ),
        pytest.param(
            {"env_secrets": ["SKILLS_UPDATE_APP_CLIENT_ID"]},
            (
                "The skills-update environment of owner/repo is ready: only the default branch main can use it.\n"
                "Already set in the environment: SKILLS_UPDATE_APP_CLIENT_ID.\n"
                "Set the App's other secret: generate a new private key on https://github.com/settings/apps/<app-slug>, run gh secret set SKILLS_UPDATE_APP_PRIVATE_KEY --env skills-update --repo owner/repo < the-key.pem, then delete the downloaded file.\n"
                'Prove it: run "skills update" by hand (gh workflow run skills-update.yml --repo owner/repo).\n'
            ),
            id="half",
        ),
        pytest.param(
            {"env_secrets": ["SKILLS_UPDATE_TOKEN", "SKILLS_UPDATE_APP_CLIENT_ID"]},
            (
                "The skills-update environment of owner/repo is ready: only the default branch main can use it.\n"
                "Already set in the environment: SKILLS_UPDATE_APP_CLIENT_ID, SKILLS_UPDATE_TOKEN.\n"
                "Set the App's other secret: generate a new private key on https://github.com/settings/apps/<app-slug>, run gh secret set SKILLS_UPDATE_APP_PRIVATE_KEY --env skills-update --repo owner/repo < the-key.pem, then delete the downloaded file.\n"
                "    Until then the nightly run fails, even with SKILLS_UPDATE_TOKEN set. To use the PAT alone instead, delete the lone App secret: gh secret delete SKILLS_UPDATE_APP_CLIENT_ID --env skills-update --repo owner/repo\n"
                'Prove it: run "skills update" by hand (gh workflow run skills-update.yml --repo owner/repo).\n'
            ),
            id="pat_half",
        ),
    ],
)
def test_environment_only_output_is_unchanged(
    cfg: dict[str, Any],
    expected: str,
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(**cfg)
    assert _env_only(gh, monkeypatch) == 0
    assert capsys.readouterr().out == expected


def test_no_identifier_names_a_secret_name() -> None:
    assert [n for n in dir(app) if "SECRET_NAME" in n] == []
    assert app.SKILLS_UPDATE_VARS == (
        "SKILLS_UPDATE_APP_CLIENT_ID",
        "SKILLS_UPDATE_APP_PRIVATE_KEY",
        "SKILLS_UPDATE_TOKEN",
    )


# --- Checkpoint review fixes ---------------------------------------------------------


@pytest.mark.parametrize(
    "workflow",
    [
        # Another job uses the environment; skills-update doesn't.
        (
            "jobs:\n  other:\n    environment: skills-update\n"
            "  skills-update:\n    runs-on: ubuntu-latest\n"
        ),
        # The text sits inside a run block.
        (
            "jobs:\n  skills-update:\n    steps:\n      - run: |\n"
            "          environment: skills-update\n"
        ),
        # An empty environment with a sibling name key.
        "jobs:\n  skills-update:\n    environment:\n    name: skills-update\n",
    ],
    ids=["other-job", "run-block", "sibling-name"],
)
def test_workflow_uses_environment_only_counts_the_skills_update_job(
    gh: FakeGh, workflow: str
) -> None:
    gh.configure(workflow=workflow)
    assert app.workflow_uses_environment("owner/repo", "main") is False


@pytest.mark.parametrize(
    "workflow",
    [
        _JOB.replace("\n", "\r\n") + "    environment: skills-update\r\n",
        _JOB + "    environment:\n      url: https://x\n      name: skills-update\n",
        "jobs:\n    skills-update:\n        runs-on: x\n        environment: skills-update\n",
        "jobs:\n  other:\n    runs-on: x\n"
        + _JOB[len("jobs:\n") :]
        + "    environment: skills-update\n",
    ],
    ids=["crlf", "url-before-name", "four-space-indent", "second-job"],
)
def test_workflow_uses_environment_accepts_more_real_shapes(
    gh: FakeGh, workflow: str
) -> None:
    gh.configure(workflow=workflow)
    assert app.workflow_uses_environment("owner/repo", "main") is True


def test_move_steps_explain_non_selected_org_secrets() -> None:
    steps = "\n".join(
        app.move_steps("acme/repo", 777, "acme", [], ["SKILLS_UPDATE_TOKEN"])
    )
    assert "orgs/acme/actions/secrets/SKILLS_UPDATE_TOKEN/repositories/777" in steps
    assert "selected" in steps
    assert "all" in steps and "private" in steps


def test_main_leftover_check_failure_still_finishes(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The App already exists at that point: a failed read-only check must not
    # abort (a rerun would make a second App).
    gh.configure(secrets_list_error="gh: Server Error (HTTP 502)")
    assert _create(gh, tmp_path, monkeypatch) == 0
    out = capsys.readouterr().out
    assert "Commit .github/skills-update-lane.json" in out
    assert "couldn't check" in out
    assert "repos/owner/repo/actions/secrets" in out


def test_preflight_accepts_an_unusual_default_branch_in_org_modes(
    gh: FakeGh,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gh.configure(default_branch="release+v2@main")
    argv = ["--repo", "acme/repo", "--org", "acme", "--org-secrets", "--no-browser"]
    assert _create(gh, tmp_path, monkeypatch, argv) == 0


# --- Whole-branch review fixes ---------------------------------------------------------


@pytest.mark.parametrize(
    "snippet",
    [
        "    environment: {name: skills-update}\n",
        "    environment: { name: 'skills-update', deployment: false }\n",
    ],
    ids=["flow", "flow-with-deployment"],
)
def test_workflow_uses_environment_accepts_a_flow_mapping(
    gh: FakeGh, snippet: str
) -> None:
    gh.configure(workflow=_JOB + snippet)
    assert app.workflow_uses_environment("owner/repo", "main") is True


def test_workflow_line_refusal_says_to_change_an_existing_key(
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh.configure(workflow=_JOB + "    environment: production\n")
    assert _env_only(gh, monkeypatch) == 1
    assert "rather than adding a second one" in capsys.readouterr().err


def test_environment_only_org_pat_does_not_mark_the_app_shared(
    gh: FakeGh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # An org-wide PAT says nothing about where this repo's App secrets live.
    gh.configure(
        org_visible_secrets=["SKILLS_UPDATE_TOKEN"],
        repo_secrets=["SKILLS_UPDATE_APP_PRIVATE_KEY"],
    )
    assert _env_only(gh, monkeypatch, "acme/repo") == 0
    out = capsys.readouterr().out
    assert "a new private key" in out and "additional" not in out
    assert "shared org secrets" not in out
    assert "delete the old key" in out


def test_ensure_environment_leaves_a_correct_environment_untouched(
    gh: FakeGh,
) -> None:
    # A rerun must not PUT over rules an owner added by hand (required reviewers).
    gh.configure(
        env_existing={"protected_branches": False, "custom_branch_policies": True},
        policies=[MAIN_POLICY],
    )
    app.ensure_environment("owner/repo", "main")
    assert not any("PUT" in a and ENV_PATH in a for a in _argvs(gh))


def test_ensure_environment_puts_when_the_policy_is_wrong(gh: FakeGh) -> None:
    gh.configure(
        env_existing={"protected_branches": True, "custom_branch_policies": False}
    )
    app.ensure_environment("owner/repo", "main")
    assert any("PUT" in a and ENV_PATH in a for a in _argvs(gh))
