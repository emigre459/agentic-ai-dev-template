"""Tests for path ownership in the ``review-gate`` status (``path_owners.py``).

A CODEOWNERS file says who may merge a PR on the reviewer and CI alone: a PR passes
when its author owns every changed file (or the file has no owner); otherwise an
owner of each such file must approve the head. A line GitHub skips is dropped, as
if absent; a valid line this gate can't resolve (a team or email owner) is skipped,
left to GitHub, never fatal. The script lives outside the importable package tree,
so it is loaded by path.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

_SCRIPTS = (
    Path(__file__).resolve().parents[2] / ".agents" / "skills" / "resolve-pr-concerns"
) / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


path_owners = _load("path_owners")

HEAD = "0123456789abcdef0123456789abcdef01234567"
OLD = "fedcba9876543210fedcba9876543210fedcba98"

POLICY = """
# comment
* @Owner

/src/app/open/
/tests/
docs/*.md @docs-writer
"""


def _owners(text: str, path: str) -> tuple[str, ...] | None:
    result: tuple[str, ...] | None = path_owners.owners_for(
        path_owners.parse_codeowners(text), path
    )
    return result


# --- pattern matching (the CODEOWNERS subset GitHub documents) ---------------------


@pytest.mark.parametrize(
    ("pattern", "path", "matches"),
    [
        ("*", "anything/at/all.py", True),
        ("*.js", "a/b/c.js", True),
        ("*.js", "a/b/c.jsx", False),
        ("/build/logs/", "build/logs/x/y.log", True),
        ("/build/logs/", "other/build/logs/y.log", False),
        ("docs/", "a/docs/x.md", True),  # a trailing-slash-only pattern: anywhere
        ("docs/*", "docs/x.md", True),
        ("docs/*", "docs/sub/x.md", False),  # GitHub: `docs/*` does not recurse
        ("/apps/web", "apps/web/x.py", True),  # a directory matches its contents
        ("/apps/web", "apps/webber.py", False),
        ("apps/", "apps/x.py", True),
        ("**/logs", "a/b/logs/x.log", True),
        ("/src/**/api/", "src/a/b/api/x.py", True),
        ("/conf/settings.yaml", "conf/settings.yaml", True),
        ("/conf/settings.yaml", "conf/settings.yaml.bak", False),
    ],
)
def test_patterns_follow_github_codeowners_rules(
    pattern: str, path: str, matches: bool
) -> None:
    assert _owners(f"{pattern} @someone", path) == (("someone",) if matches else None)


def test_the_last_matching_line_wins() -> None:
    assert _owners(POLICY, "src/app/core.py") == ("owner",)
    assert _owners(POLICY, "src/app/open/agent.py") is None
    assert _owners(POLICY, "docs/readme.md") == ("docs-writer",)


def test_logins_are_case_insensitive() -> None:
    assert _owners("* @MixedCase", "x.py") == ("mixedcase",)


# --- lines this gate can't resolve: skipped, never fatal ---------------------------


@pytest.mark.parametrize(
    "owner", ["@owner/infra-team", "someone@example.com"], ids=["team", "email"]
)
def test_team_owner_lines_are_skipped_not_fatal(owner: str) -> None:
    """A team or email owner is left to GitHub's own code-owner rule."""
    rules = path_owners.parse_codeowners(f"* @octocat\n/src/app/infra/ {owner}\n")
    assert [r.skipped for r in rules] == [False, True]
    assert rules[1].owners == ()
    # The skipped line still wins for its paths, so they are ungated here...
    assert path_owners.owners_for(rules, "src/app/infra/main.tf") is None
    # ...and the earlier user-owned line still gates everything else.
    assert path_owners.owners_for(rules, "src/app/core.py") == ("octocat",)


def test_a_mixed_user_and_team_line_is_skipped() -> None:
    """Gating on the user alone would wrongly reject a team member's approval."""
    rules = path_owners.parse_codeowners(
        "* @hubot\n/src/app/api/ @octocat @owner/api-team\n"
    )
    assert rules[1].skipped and rules[1].owners == ()
    assert path_owners.owners_for(rules, "src/app/api/routes.py") is None
    status = path_owners.ownership_status(
        rules, ["src/app/api/routes.py"], "reviewer-a", set(), changed_files=1
    )
    assert status is None


# --- lines GitHub skips: dropped, as if absent ------------------------------------


def test_an_unescaped_bracket_line_is_dropped_so_the_earlier_owner_gates() -> None:
    text = "* @alice\n/app/[slug]/ @bob\n"
    assert [r.pattern for r in path_owners.parse_codeowners(text)] == ["*"]
    assert _owners(text, "app/[slug]/page.tsx") == ("alice",)
    rules = path_owners.parse_codeowners(text)
    status = path_owners.ownership_status(
        rules, ["app/[slug]/page.tsx"], "carol", set(), changed_files=1
    )
    assert status is not None and status[0] == "failure"
    assert "@alice" in status[1] and "@bob" not in status[1]


def test_an_unescaped_bracket_team_line_is_dropped_too() -> None:
    """Dropped, not delegated: the earlier user rule still gates the path."""
    assert _owners("* @alice\n/app/[x]/ @org/team\n", "app/[x]/a.ts") == ("alice",)


def test_escaped_brackets_match_literally() -> None:
    text = "* @alice\n/app/\\[slug\\]/ @bob\n"
    assert _owners(text, "app/[slug]/page.tsx") == ("bob",)


@pytest.mark.parametrize("line", ["notes\\[1 @bob", "\\[draft\\]* @bob"])
def test_bracket_patterns_github_matches_nothing_are_dropped(line: str) -> None:
    assert _owners(f"* @alice\n{line}\n", "notes[1") == ("alice",)
    assert _owners(f"* @alice\n{line}\n", "[draft]notes.md") == ("alice",)


@pytest.mark.parametrize("line", ["\\*.bak @bob", "/tmp/*** @bob"])
def test_bad_escapes_and_triple_stars_drop_the_line(line: str) -> None:
    assert len(path_owners.parse_codeowners(f"* @alice\n{line}\n")) == 1


def test_bang_with_a_slash_is_a_literal_character() -> None:
    text = "* @alice\n!important/notes.md @bob\n"
    assert _owners(text, "!important/notes.md") == ("bob",)
    assert _owners(text, "important/notes.md") == ("alice",)


def test_bang_without_a_slash_matches_files_of_that_name_only() -> None:
    text = "* @alice\n!secrets @bob\n"
    assert _owners(text, "secrets") == ("bob",)
    assert _owners(text, "config/secrets") == ("bob",)
    assert _owners(text, "secrets/key") == ("alice",)


def test_escapes_are_literal() -> None:
    assert _owners("My\\ Documents/ @bob\n", "My Documents/a.txt") == ("bob",)
    assert _owners("win\\\\path @bob\n", "win\\path") == ("bob",)
    assert _owners("/src/C\\#/ @bob\n", "src/C#/x.cs") == ("bob",)
    assert _owners("foo\\\\# c @bob\n", "foo\\") is None  # ``\\`` then a comment


def test_a_pattern_starting_with_an_escaped_hash_is_dropped() -> None:
    """GitHub's docs: escaping a leading ``#`` to make it a pattern doesn't work."""
    text = "* @alice\n\\#notes @bob\n"
    assert [r.pattern for r in path_owners.parse_codeowners(text)] == ["*"]
    assert _owners(text, "#notes") == ("alice",)


def test_a_bom_does_not_disable_the_first_line(tmp_path: Path) -> None:
    """A UTF-8 BOM must not glue onto ``*`` and leave every path ungated."""
    file = tmp_path / "CODEOWNERS"
    file.write_bytes("\ufeff* @alice\n".encode())
    rules = path_owners.load_rules(file)
    assert path_owners.owners_for(rules, "src/a.py") == ("alice",)


def test_an_unescaped_hash_still_starts_a_comment() -> None:
    assert _owners("* @alice\n/src/C#/ @bob\n", "src/C/x") is None  # ownerless /src/C


@pytest.mark.parametrize(
    "owners",
    ["@first.last", "@acme/team/sub", "admin@localhost", "@acme/ok not-an-owner"],
)
def test_a_malformed_owner_drops_the_line(owners: str) -> None:
    assert _owners(f"* @alice\n/owned/ {owners}\n", "owned/x") == ("alice",)


def test_an_ownerless_line_is_open_not_skipped() -> None:
    rules = path_owners.parse_codeowners("* @octocat\n/tests/\n")
    assert [r.skipped for r in rules] == [False, False]
    assert path_owners.owners_for(rules, "tests/test_x.py") is None


def test_an_unmatched_path_has_no_owner() -> None:
    assert _owners("/src/ @octocat", "README.md") is None


@pytest.mark.parametrize("text", ["", "\n\n", "# only a comment\n   # indented\n"])
def test_an_empty_codeowners_gates_nothing(text: str) -> None:
    rules = path_owners.parse_codeowners(text)
    assert rules == []
    status = path_owners.ownership_status(
        rules, ["src/app/core.py"], "reviewer-a", set(), changed_files=1
    )
    assert status is None
    # Even a PR too large to list needs nobody when nothing is owned.
    assert (
        path_owners.ownership_status(
            rules, ["src/app/core.py"], "reviewer-a", set(), changed_files=5000
        )
        is None
    )


def test_a_missing_file_gates_nothing(tmp_path: Path) -> None:
    assert path_owners.load_rules(tmp_path / "CODEOWNERS") == []


def test_codeowners_is_found_at_githubs_locations_in_order(tmp_path: Path) -> None:
    assert path_owners.find_codeowners(tmp_path) is None
    for location in reversed(path_owners.CODEOWNERS_LOCATIONS):
        (tmp_path / location).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / location).write_text("* @octocat\n")
        assert path_owners.find_codeowners(tmp_path) == tmp_path / location
    assert path_owners.CODEOWNERS_LOCATIONS == (
        ".github/CODEOWNERS",
        "CODEOWNERS",
        "docs/CODEOWNERS",
    )


# --- approvals ---------------------------------------------------------------------


def _review(user: str, state: str, commit: str = HEAD) -> dict[str, Any]:
    return {"user": {"login": user}, "state": state, "commit_id": commit}


def test_an_approval_of_the_head_counts() -> None:
    assert path_owners.approvers([_review("Owner", "APPROVED")], HEAD) == {"owner"}


def test_an_approval_of_an_older_commit_does_not_count() -> None:
    assert path_owners.approvers([_review("owner", "APPROVED", OLD)], HEAD) == set()


@pytest.mark.parametrize("later", ["CHANGES_REQUESTED", "DISMISSED"])
def test_a_later_decisive_review_replaces_the_approval(later: str) -> None:
    reviews = [_review("owner", "APPROVED"), _review("owner", later)]
    assert path_owners.approvers(reviews, HEAD) == set()


def test_a_later_comment_keeps_the_approval() -> None:
    reviews = [_review("owner", "APPROVED"), _review("owner", "COMMENTED")]
    assert path_owners.approvers(reviews, HEAD) == {"owner"}


# --- the gate ----------------------------------------------------------------------


def _gate(
    files: list[str],
    author: str,
    approved: set[str] | None = None,
    changed_files: int | None = None,
) -> tuple[str, str] | None:
    result: tuple[str, str] | None = path_owners.ownership_status(
        path_owners.parse_codeowners(POLICY),
        files,
        author,
        approved or set(),
        changed_files=len(files) if changed_files is None else changed_files,
    )
    return result


def test_the_owner_passes_anywhere() -> None:
    assert _gate(["src/app/core.py", "tests/test_x.py"], "Owner") is None


def test_anyone_passes_on_unowned_paths() -> None:
    assert _gate(["src/app/open/agent.py", "tests/test_x.py"], "reviewer-a") is None


def test_an_owned_file_needs_its_owner_to_approve() -> None:
    status = _gate(["src/app/open/agent.py", "src/app/capture.py"], "reviewer-a")
    assert status is not None
    state, description = status
    assert state == "failure"
    assert "@owner" in description and "src/app/capture.py" in description
    assert "1 file" in description


def test_the_owners_approval_of_the_head_satisfies_the_gate() -> None:
    assert _gate(["src/app/capture.py"], "reviewer-a", approved={"owner"}) is None


def test_another_owners_approval_covers_only_their_files() -> None:
    status = _gate(
        ["src/app/capture.py", "docs/a.md"], "reviewer-a", approved={"docs-writer"}
    )
    assert status is not None and "src/app/capture.py" in status[1]


def test_a_pr_too_large_to_list_needs_every_owner_covered() -> None:
    """The files API stops at 3,000 files; an unlisted file could be anyone's."""
    listed = ["tests/test_x.py"]
    status = _gate(listed, "reviewer-a", changed_files=3001)
    assert status is not None and "3001" in status[1]
    assert "@owner" in status[1] and "@docs-writer" in status[1]
    # One owner's approval can't clear a file another owner may hold.
    assert _gate(listed, "reviewer-a", {"owner"}, changed_files=3001) is not None
    assert _gate(listed, "owner", changed_files=3001) is not None
    assert _gate(listed, "owner", {"docs-writer"}, changed_files=3001) is None
    assert (
        _gate(listed, "reviewer-a", {"owner", "docs-writer"}, changed_files=3001)
        is None
    )


def test_moving_a_file_out_of_an_owned_path_changes_that_path() -> None:
    status = path_owners.ownership_status(
        path_owners.parse_codeowners(POLICY),
        ["src/app/open/capture.py"],
        "reviewer-a",
        set(),
        changed_files=1,
        renamed_from=["src/app/capture.py"],
    )
    assert status is not None and "src/app/capture.py" in status[1]


def test_the_description_fits_the_status_api() -> None:
    status = _gate([f"src/app/{'x' * 200}.py"], "reviewer-a")
    assert status is not None and len(status[1]) <= 140


# --- a typical single-maintainer policy --------------------------------------------
# One maintainer owns everything; ownerless lines open the trees anyone may merge;
# a later owned line takes back a file inside an open tree.

_MAINTAINER_POLICY = """
* @octocat

# Open to every contributor.
/src/app/analysis/
/tests/
/scripts/
/src/app/plugins/legacy/

# ...except what feeds shared code.
/src/app/plugins/*/offline.py @octocat
"""
_MAINTAINER_RULES = path_owners.parse_codeowners(_MAINTAINER_POLICY)


@pytest.mark.parametrize(
    "path",
    [
        "src/app/analysis/runner.py",
        "tests/test_anything.py",
        "scripts/build_data.py",
        "src/app/plugins/legacy/driver.py",
    ],
)
def test_the_policys_open_trees_are_open(path: str) -> None:
    assert path_owners.owners_for(_MAINTAINER_RULES, path) is None


@pytest.mark.parametrize(
    "path",
    [
        "src/app/config.py",
        "src/app/plugins/shared/base.py",
        "pyproject.toml",
        ".github/CODEOWNERS",
        ".github/workflows/review-gate.yml",
        # The review gate's own code: opening it would let a PR loosen the gate.
        ".agents/skills/resolve-pr-concerns/scripts/path_owners.py",
        ".agents/skills/resolve-pr-concerns/scripts/review_gate.py",
    ],
)
def test_everything_else_is_the_maintainers(path: str) -> None:
    assert path_owners.owners_for(_MAINTAINER_RULES, path) == ("octocat",)


def test_a_later_owned_line_takes_back_a_file_in_an_open_tree() -> None:
    assert path_owners.owners_for(
        _MAINTAINER_RULES, "src/app/plugins/legacy/offline.py"
    ) == ("octocat",)


def test_the_policy_names_no_other_owner() -> None:
    """A second owner would be auto-requested as a reviewer on every matching PR."""
    assert {o for rule in _MAINTAINER_RULES for o in rule.owners} == {"octocat"}


@pytest.mark.parametrize(
    "line",
    ["a\\", "!", "!\\", "\\", "foo\\\tbar @x"],
)
def test_hostile_lines_never_raise(line: str) -> None:
    rules = path_owners.parse_codeowners(f"{line}\n")
    assert isinstance(rules, list)
    path_owners.owners_for(rules, "x")


def test_an_escaped_tab_in_a_pattern_matches_the_tab_path() -> None:
    assert _owners("foo\\\tbar @bob\n", "foo\tbar") == ("bob",)


def test_a_slashless_bang_is_stripped_and_matches_at_any_depth() -> None:
    assert _owners("!*.py @bob\n", "src/x.py") == ("bob",)
