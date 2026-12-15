#!/usr/bin/env python3
"""Build a harness review round's request, and read the reviewer's reply.

A round of a local (``harness``) adapter runs through one engine: the review skill the
config names, or the fallback prompt (``references/reviewers/harness.md``, "The review
engine"). Every engine's request ends with the same ground rules and output contract,
so one strict parser reads every reply. It prints one JSON object and exits with its
status:

- ``planned`` (0, ``plan``): ``skill`` (the configured skill and where to install it,
  or ``null``) and ``requests``, the exact text to give a fresh-context reviewer for
  each engine. The script can't see which skills the agent's harness has, so the agent
  picks: the skill if it is installed, else the prompt.
- ``reviewed`` (0, ``parse``): ``findings``, validated, with no dispositions yet, and
  ``outside_text``, anything the reply holds beside them. The agent checks each one,
  adds its ``disposition`` and records the round with ``local_review.py --record``.
- ``failed`` (1): the reply holds no usable findings array, the issue couldn't be
  read, or the range holds no changes to review; ``detail`` says why. A
  failed round is never a clean one: don't record it.
- ``config_error`` (64): the reviewer config is wrong, or its active reviewer isn't a
  local adapter.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404 -- git with a fixed argv; gh runs in reviewer_state
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from reviewer_state import (
    DEFAULT_CONFIG_PATH,
    NoActiveReviewer,
    ReviewerAdapter,
    _gh_json,
    fallback_prompt_path,
    load_reviewer,
    validate_findings,
)

EXIT_CODES = {"planned": 0, "reviewed": 0, "failed": 1, "config_error": 64}
#: The bundled prompt text: read from the notes, so there is one copy of it.
HARNESS_MD = (
    Path(__file__).resolve().parents[1] / "references" / "reviewers" / "harness.md"
)
_INSTRUCTIONS, _BRIEF = "Review instructions", "Skill brief"
_RULES, _CONTRACT = "Ground rules", "Output contract"
#: A code fence around the array: not text the reviewer wrote beside it.
_FENCE_RE = re.compile(r"^```\w*$", re.MULTILINE)
#: The start of an array of objects, whether or not the rest of it is valid JSON.
_OBJECTS_RE = re.compile(r"\[\s*\{")

Git = Callable[[Sequence[str]], str]


class RoundInputError(Exception):
    """The round's range or issue can't be used, so there is nothing to review yet."""


def _git(args: Sequence[str]) -> str:
    done = subprocess.run(  # nosec B603 B607 -- fixed git argv, no shell
        ["git", *args], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def prompt_blocks(text: str) -> dict[str, str]:
    """Return the notes' prompt blocks, keyed by heading.

    Parameters
    ----------
    text : str
        ``harness.md``'s text.

    Returns
    -------
    dict[str, str]
        The ``text`` fenced block under each of the four prompt headings.

    Raises
    ------
    ValueError
        If a block is missing.
    """
    blocks = {}
    for name in (_INSTRUCTIONS, _BRIEF, _RULES, _CONTRACT):
        _, _, section = text.partition(f"\n### {name}\n")
        before, opened, rest = section.partition("\n```text\n")
        body, closed, _ = rest.partition("\n```")
        # A heading before the fence means the block belongs to a later section.
        if not opened or not closed or "\n#" in before:
            raise ValueError(f"harness.md has no `### {name}` prompt block")
        blocks[name] = body.strip()
    return blocks


def _fill(template: str, values: dict[str, str]) -> str:
    """Fill ``{name}`` placeholders in one pass: a value's own text is never filled."""
    names = "|".join(values)
    return re.sub(rf"\{{({names})\}}", lambda m: values[m.group(1)], template)


def build_requests(
    adapter: ReviewerAdapter, *, range_: str, issue: str, config_path: Path
) -> dict[str, str | None]:
    """Return the request text for each engine.

    Each is the engine's own opening, then the ground rules and the output contract,
    which no configuration can drop.

    Parameters
    ----------
    adapter : ReviewerAdapter
        The active local adapter.
    range_ : str
        The round's commit range, ``A..B``.
    issue : str
        The linked issue's title and body, or ``none``.
    config_path : Path
        The config the adapter came from (it locates ``fallback_prompt``).

    Returns
    -------
    dict[str, str or None]
        ``prompt``, and ``skill`` (``None`` with no ``review_skill``).

    Raises
    ------
    ValueError
        If the repo's prompt file is missing or lacks a placeholder.
    """
    blocks = prompt_blocks(HARNESS_MD.read_text())
    own = fallback_prompt_path(config_path, adapter)
    skill = adapter.review_skill
    values = {"range": range_, "issue": issue, "skill": skill.name if skill else ""}

    def request(opening: str) -> str:
        parts = (_fill(opening.strip(), values), blocks[_RULES], blocks[_CONTRACT])
        return "\n\n".join(parts)

    return {
        "skill": request(blocks[_BRIEF]) if skill else None,
        "prompt": request(own.read_text() if own else blocks[_INSTRUCTIONS]),
    }


def _object_arrays(text: str) -> list[tuple[list[dict[str, Any]], int, int]]:
    """Return each array of objects in ``text``, with where it starts and ends."""
    malformed = "a findings array in the reply is malformed"
    arrays = []
    decoder = json.JSONDecoder()
    at = text.find("[")
    while at != -1:
        try:
            value, end = decoder.raw_decode(text, at)
        except json.JSONDecodeError as exc:
            if _OBJECTS_RE.match(text, at):
                raise ValueError(f"{malformed}: {exc}") from exc
            end = at + 1
        else:
            objects = [isinstance(item, dict) for item in value]
            if any(objects) and not all(objects):
                raise ValueError(f"{malformed}: not every item is an object")
            if all(objects):
                arrays.append((value, at, end))
        at = text.find("[", end)
    return arrays


def read_reply(text: str) -> dict[str, Any]:
    """Read the one findings array in a reviewer's reply.

    Text around a non-empty array is tolerated and returned, since it may state a
    finding the array leaves out. An empty array is a clean round only when it is the
    whole reply: next to anything else, the reviewer may have written its findings as
    prose and then added ``[]``.

    Parameters
    ----------
    text : str
        The reviewer's raw reply.

    Returns
    -------
    dict[str, Any]
        ``findings``, validated, without dispositions; and ``outside_text``, what the
        reply holds beside the array (``""`` for nothing but a code fence).

    Raises
    ------
    ValueError
        If there is no findings array, more than one different array, a malformed
        array or finding, or an empty array beside other text.
    """
    arrays = _object_arrays(text)
    if not arrays:
        raise ValueError("no findings array in the reviewer's reply")
    findings = arrays[0][0]
    if any(value != findings for value, _, _ in arrays):
        raise ValueError("ambiguous: different findings arrays in the reply")
    outside = text
    for _, start, end in reversed(arrays):
        outside = outside[:start] + outside[end:]
    outside = _FENCE_RE.sub("", outside).strip()
    if not findings and outside:
        raise ValueError(
            "an empty findings array must be the whole reply: the text around it "
            "may hold findings"
        )
    return {
        "findings": validate_findings(findings, dispositions=False),
        "outside_text": outside,
    }


def fetch_issue(number: str, repo: str, gh: Callable[[Sequence[str]], Any]) -> str:
    """Return the linked issue's title and body for a request.

    Parameters
    ----------
    number : str
        The issue number, or ``none``.
    repo : str
        Repository as ``owner/name``.
    gh : Callable
        Runs ``gh`` and returns its parsed JSON.

    Returns
    -------
    str
        ``<title>``, a blank line, then ``<body>``; or ``none``.
    """
    if number == "none":
        return "none"
    issue = gh(["issue", "view", number, "--repo", repo, "--json", "title,body"])
    return f"{issue['title']}\n\n{issue['body']}".strip()


def _load_local(config: Path) -> ReviewerAdapter:
    """Return the active adapter, refusing one that isn't local."""
    try:
        adapter = load_reviewer(config)
    except NoActiveReviewer as exc:
        raise ValueError(str(exc)) from exc
    if adapter.kind != "local":
        raise ValueError(
            f"{config}: the active reviewer, {adapter.key}, is a PR reviewer; "
            "harness_review.py is for a local adapter"
        )
    return adapter


def _stderr(exc: subprocess.CalledProcessError) -> str:
    return str(exc.stderr or "").strip()[-500:]


def _resolve_range(range_: str, git: Git) -> str:
    """Return the range with both ends as SHAs: the reviewer's HEAD may be another one.

    A range with nothing to review is refused: its review would come back clean.
    """
    start, _, end = range_.partition("..")
    if not start or not end:
        raise RoundInputError(f"--range must be A..B with both ends, not {range_!r}")
    try:
        verify = ["rev-parse", "--verify", "--end-of-options"]
        pinned = "..".join(git([*verify, f"{rev}^{{commit}}"]) for rev in (start, end))
        changed = git(["diff", "--name-only", pinned, "--"])
    except subprocess.CalledProcessError as exc:
        raise RoundInputError(
            f"could not read the range {range_}: {_stderr(exc)}"
        ) from exc
    except OSError as exc:
        raise RoundInputError(f"could not read the range {range_}: {exc}") from exc
    if not changed:
        raise RoundInputError(f"the range {range_} holds no changes to review")
    return pinned


def _read_issue(args: argparse.Namespace, gh: Callable[[Sequence[str]], Any]) -> str:
    """Return the issue's text; a failed read is never a config error."""
    try:
        return fetch_issue(args.issue, args.repo, gh)
    except subprocess.CalledProcessError as exc:
        why = _stderr(exc)
    except (OSError, json.JSONDecodeError) as exc:
        why = str(exc)
    raise RoundInputError(f"could not read issue {args.issue}: {why}")


def _plan(
    args: argparse.Namespace, gh: Callable[[Sequence[str]], Any], git: Git
) -> Any:
    """Return the ``plan`` result: the configured engines and their requests."""
    try:
        adapter = _load_local(args.config)
        range_ = _resolve_range(args.range, git)
        issue = _read_issue(args, gh)
        requests = build_requests(
            adapter, range_=range_, issue=issue, config_path=args.config
        )
    except RoundInputError as exc:
        return {"status": "failed", "detail": str(exc)}
    except (FileNotFoundError, ValueError) as exc:
        return {"status": "config_error", "detail": str(exc)}
    skill = adapter.review_skill
    return {
        "status": "planned",
        "skill": skill._asdict() if skill else None,
        "requests": requests,
    }


def _parse(args: argparse.Namespace) -> Any:
    """Return the ``parse`` result: the reply's findings, or why it has none."""
    try:
        reply = read_reply(args.reply.read_text())
    except (OSError, ValueError) as exc:
        return {"status": "failed", "detail": str(exc)}
    return {"status": "reviewed"} | reply


def main(
    argv: Sequence[str] | None = None,
    *,
    gh: Callable[[Sequence[str]], Any] = _gh_json,
    git: Git = _git,
) -> int:
    """Run one subcommand and print its result as JSON.

    Parameters
    ----------
    argv : Sequence[str] or None
        Command-line arguments, or ``None`` for ``sys.argv``.
    gh : Callable
        Runs ``gh`` and returns its parsed JSON (injected by the tests).
    git : Git
        Runs ``git`` and returns its output (injected by the tests).

    Returns
    -------
    int
        The result's exit code.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="print each engine's request")
    plan.add_argument("--repo", required=True, help="owner/name")
    plan.add_argument("--range", required=True, help="the round's commits, A..B")
    plan.add_argument("--issue", required=True, help="the linked issue, or none")
    plan.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parse = commands.add_parser("parse", help="read a reviewer's raw reply")
    parse.add_argument("reply", type=Path, help="a file holding the raw reply")
    args = parser.parse_args(argv)
    result = _plan(args, gh, git) if args.command == "plan" else _parse(args)
    print(json.dumps(result, indent=2))
    return EXIT_CODES[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
