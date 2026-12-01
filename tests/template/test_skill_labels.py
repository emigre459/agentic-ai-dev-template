"""Every label a skill applies is a label repo set-up creates.

`make apply_repo_settings_bootstrap` creates the labels in
``.github/repo-settings/labels.json``. A skill that applies a label the list lacks
fails in a fresh repo (`gh issue create --label X` refuses an unknown label), so
the list must cover every label the skills name in a ``--label`` or
``--add-label`` flag.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = REPO_ROOT / ".agents" / "skills"
LABELS_JSON = REPO_ROOT / ".github" / "repo-settings" / "labels.json"

# A placeholder such as `--label <name>` starts with `<`, so it never matches.
_LABEL_FLAG = re.compile(r"--(?:add-)?label[ =]+[\"']?([A-Za-z][\w-]*)")


def skill_labels(text: str) -> set[str]:
    """Return the label names a skill text passes to ``--label`` / ``--add-label``.

    Parameters
    ----------
    text : str
        A skill file's Markdown.

    Returns
    -------
    set[str]
        The literal label names (placeholders excluded).
    """
    return set(_LABEL_FLAG.findall(text))


def test_skill_label_scan_skips_placeholders() -> None:
    text = "gh issue create --label <name> --add-label EPIC --label=minor"
    assert skill_labels(text) == {"EPIC", "minor"}


def test_every_label_a_skill_applies_is_a_setup_label() -> None:
    setup = {label["name"] for label in json.loads(LABELS_JSON.read_text())}
    found: dict[str, set[str]] = {}
    for md in sorted(SKILLS_DIR.glob("**/*.md")):
        for name in skill_labels(md.read_text(encoding="utf-8")):
            found.setdefault(name, set()).add(str(md.relative_to(REPO_ROOT)))
    assert "EPIC" in found, "the scan should see plan-issues' EPIC label"
    missing = {name: files for name, files in found.items() if name not in setup}
    assert not missing, f"add these labels to {LABELS_JSON.name}: {missing}"
