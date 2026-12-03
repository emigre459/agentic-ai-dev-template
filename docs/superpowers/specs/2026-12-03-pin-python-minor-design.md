# Pin the Python minor, not a patch (#137) — design

**Size:** a small change. Short design, approved at the read-back on 2026-12-03.

## Intent

PR #57 pinned both `.python-version` files to the patch `3.13.13`. A patch pin
breaks whenever a runner image lacks that patch, and it can't satisfy both an older
local uv (which knows only patches released before it was built) and a newer image.
A minor pin (`3.13`) lets setup-python take the newest 3.13 built for each image and
lets a local uv use whichever 3.13 it has; `requires-python` (`>=3.13.5,<3.14`) still
sets the floor. The same fix landed downstream (gridium-agent#2745, ynab-mcp PR #70).

## Goals

- Both `.python-version` files (root, `stacks/python/`) pin `3.13`.
- `tests/template/test_python_pin.py`, rewritten on ynab-mcp's model:
  - both files agree and pin a minor only (`3\.\d+`);
  - the newest `3.13.x` in setup-python's version manifest satisfies both
    pyprojects' `requires-python`; the test skips when the manifest is unreachable,
    as today's does (the template's root tests aren't network-blocked; only
    `stacks/python` is).
  - The lowest-patch-on-every-image test goes: a minor pin makes it moot.
- `make init` still seeds a working pin: `test_initialize_python_promotes_and_prunes`
  asserts the seeded repo's `.python-version` is `3.13`.
- `uv_build`'s floor rises from `>=0.13.0` to `>=0.13.8` in
  `stacks/python/pyproject.toml` (the user's call at the read-back, matching
  gridium-agent and ynab-mcp; the card left it optional).

## Non-goals

`requires-python`, the CI workflow (it already reads `.python-version`), and the
uv_build ceiling.

## Approaches

1. **Minor pin plus a manifest check (chosen):** the card's fix, and the downstream
   model.
2. Keep a patch pin and bump it as images move: the recurring breakage the card
   removes.
