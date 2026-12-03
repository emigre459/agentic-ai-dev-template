"""``.python-version`` pins a Python MINOR, never a patch.

CI reads ``.python-version`` into ``actions/setup-python``, which only installs
patches built for the runner's OS image. A patch pin breaks whenever an image lacks
that patch (when ``ubuntu-latest`` moved to a new Ubuntu release, every Python job
failed at setup), and an older local ``uv`` knows only the patches released before
it was built, so no single patch suits both. A minor pin (``3.13``) lets
setup-python take the newest patch built for each image and lets a developer's
``uv`` use any 3.13 it has; ``requires-python`` sets the floor. Seeded repos copy
this pin at ``make init``.
"""

from __future__ import annotations

import json
import re
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_PIN_FILES = (
    _REPO / ".python-version",
    _REPO / "stacks" / "python" / ".python-version",
)
_PYPROJECTS = (_REPO / "pyproject.toml", _REPO / "stacks" / "python" / "pyproject.toml")
_MANIFEST = (
    "https://raw.githubusercontent.com/actions/python-versions/main/"
    "versions-manifest.json"
)


def _pin() -> str:
    pins = {path.read_text().strip() for path in _PIN_FILES}
    assert len(pins) == 1, f"the .python-version files disagree: {pins}"
    return pins.pop()


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def _violated_clause(version: str, path: Path) -> str | None:
    """Return the ``requires-python`` clause of ``path`` that ``version`` breaks."""
    spec = tomllib.loads(path.read_text())["project"]["requires-python"]
    for clause in spec.split(","):
        match = re.fullmatch(r"\s*(>=|<)\s*([\d.]+)\s*", clause)
        assert match, f"{path.name}: unexpected requires-python clause {clause!r}"
        op, bound = match.groups()
        ok = (
            _version(version) >= _version(bound)
            if op == ">="
            else _version(version) < _version(bound)
        )
        if not ok:
            return clause.strip()
    return None


def test_both_python_version_files_pin_the_same_minor() -> None:
    assert re.fullmatch(r"3\.\d+", _pin()), (
        f".python-version is {_pin()!r}: pin the minor (e.g. '3.13') so CI's "
        "setup-python can take the newest patch built for each runner image"
    )


def test_newest_patch_of_the_pinned_minor_satisfies_requires_python() -> None:
    try:
        with urllib.request.urlopen(_MANIFEST, timeout=20) as response:  # nosec B310
            manifest = json.load(response)
    except (urllib.error.URLError, TimeoutError) as exc:
        pytest.skip(f"setup-python's version manifest is unreachable: {exc}")
    prefix = _pin() + "."
    patches = [
        e["version"]
        for e in manifest
        if e["version"].startswith(prefix) and re.fullmatch(r"[\d.]+", e["version"])
    ]
    assert patches, f"no {_pin()}.x release in setup-python's manifest"
    newest = max(patches, key=_version)
    for path in _PYPROJECTS:
        clause = _violated_clause(newest, path)
        assert clause is None, (
            f"CI would install Python {newest}, which {path.name}'s requires-python "
            f"clause {clause!r} rejects"
        )
