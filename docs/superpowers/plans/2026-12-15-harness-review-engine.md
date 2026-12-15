# Harness Review Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the `harness` reviewer run each round through a configured review skill, a fallback prompt, or (per developer) another vendor's headless CLI, with every engine's output converted to findings by one strict parser and the engine named on the PR record.

**Architecture:** `reviewer_state.py` learns two new optional keys on a local adapter (`review_skill`, `fallback_prompt`). A new stdlib script, `harness_review.py`, builds each engine's request from text blocks in `harness.md`, parses raw reviewer output into validated findings, and (layer 2) reads the gitignored `.github/pr-reviewer.local.json` and runs the CLI. `local_review.py --record` gains `--engine`, stored in the marker and shown in the comment. The agent still dispositions and records as today.

**Tech Stack:** Python 3 stdlib only (scripts), pytest (tests in `tests/template/`), `gh` CLI.

**Spec:** `docs/superpowers/specs/2026-12-15-harness-review-engine-design.md`

## Global Constraints

- Scripts under `.agents/skills/resolve-pr-concerns/scripts/` are stdlib-only, run as `python3 <skill-dir>/scripts/<name>.py`, print one JSON object and exit with its status's code.
- Tests load scripts by path (see `tests/template/test_harness_reviewer.py::_load`) and inject fakes; no network, no real CLI.
- `review_gate.py`, `merge_gate.py` and `reviewer_state.py`'s gate verdict never read `.github/pr-reviewer.local.json`.
- Shipped `review_skill`: `{"name": "superpowers:requesting-code-review", "install_url": "https://github.com/obra/superpowers"}`; shipped `fallback_prompt`: `null`.
- Engine strings: `prompt`, `skill:<name>`, `cli:<argv0>` (no whitespace after the colon part). Without `--engine` the record says "engine not stated".
- Fallback note text on the record (engine `prompt` while `review_skill` is set): `(configured skill \`<name>\` did not run)`.
- `cli.timeout_seconds` default `900`; `cli.skill` default `false`; prompt goes to the CLI on stdin.
- A failed, timed-out, empty, unparseable or ambiguous output is status `failed` (exit 1), never findings `[]`.
- Docs: plain prose in the repo's existing harness.md voice; CLI examples must be checked against each CLI's current docs (Context7) when written.

## Review Focus

1. **Two different valid arrays in one reply** (e.g. findings, then a later "otherwise `[]`"): expect `failed` ("ambiguous"), never the later `[]` as a clean round. Test in Task 2.
2. **CLI times out after printing a valid array**: expect `failed` (timeout wins over the partial output). Test in Task 6.
3. **CLI exits 0 but prints its answer only to stderr**: expect `failed` (empty stdout). Test in Task 6.
4. **A repo's `fallback_prompt` file without `{range}` or `{issue}`**: expect a config error naming the missing placeholder at load, not a prompt that reviews nothing. Test in Task 1.
5. **`gh issue view` fails (not logged in, no such issue)**: expect `failed` with the gh error, not a silent `issue: none`. Test in Task 2.

## Stack

Two layers, built bottom-up with `gh stack` (6 tasks across distinct parts: the config loader, a new engine script, the record path, docs, the per-developer CLI runner):

- **L1 `165-harness-reviewer-vendor-cli`** (the existing linked branch): Tasks 1–4. Skill + fallback config, the prompt split, `harness_review.py plan|parse`, `--engine` on the record, docs for the skill/prompt engines, shipped config. Green and useful on its own: rounds run skill-first with prompt fallback.
- **L2 `165-l2-vendor-cli`**: Tasks 5–6. The local overlay, `harness_review.py run-cli`, `.gitignore`, CLI set-up docs.

---

### Task 1: Local adapter keys `review_skill` and `fallback_prompt` (L1)

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/reviewer_state.py` (`LOCAL_ADAPTER_KEYS`, `_load_local_adapter`, `ReviewerAdapter`, `_load_notes`, `validate_findings`, `agent_review_state`)
- Modify: `.github/pr-reviewer.json` (harness entry)
- Test: `tests/template/test_harness_reviewer.py`

**Interfaces:**
- Produces:
  - `class ReviewSkill(NamedTuple): name: str; install_url: str | None`
  - `ReviewerAdapter.review_skill: ReviewSkill | None = None`, `ReviewerAdapter.fallback_prompt: str | None = None` (repo-relative path as written)
  - `LOCAL_ADAPTER_KEYS = frozenset({"kind", "display_name", "notes", "review_skill", "fallback_prompt"})`
  - `fallback_prompt_path(config_path: Path, adapter: ReviewerAdapter) -> Path | None`: resolved file inside the repo (reuse `_notes_root` + the `_check_notes_file` checks), `None` for `null`; raises `ValueError` if missing, outside the repo, or lacking `{range}` / `{issue}`.
  - `validate_findings(raw, *, dispositions: bool = True)`: `dispositions=False` requires exactly `LOCAL_FINDING_FIELDS` (no `disposition`).
  - `agent_review_state(...)["head_final"]["engine"]`: `newest.get("engine")`.

- [ ] **Step 1: Write the failing tests** in `test_harness_reviewer.py`:
  - `test_a_local_adapter_takes_a_review_skill_and_fallback_prompt`: entry with `review_skill={"name": "s:review", "install_url": "https://x.example/s"}`, `fallback_prompt=None` → `a.review_skill == ReviewSkill("s:review", "https://x.example/s")`, `a.fallback_prompt is None`.
  - `test_review_skill_and_fallback_prompt_are_optional`: entry without them → both `None`.
  - parametrized `test_a_bad_review_skill_is_rejected` over `"s"`, `{}`, `{"name": ""}`, `{"name": "a\nb", "install_url": None}`, `{"name": "s", "install_url": "http://x"}`, `{"name": "s", "install_url": None, "extra": 1}` → `ValueError` matching `review_skill`.
  - `test_cli_in_the_committed_config_points_to_the_local_file`: entry with `"cli": {...}` → `ValueError` matching `pr-reviewer.local.json`.
  - `test_a_fallback_prompt_file_needs_both_placeholders` (Review Focus 4): repo layout `tmp/.github/pr-reviewer.json` + `tmp/p.md` containing only `{range}` → `fallback_prompt_path` raises `ValueError` matching `{issue}`; with both → returns the resolved path.
  - `test_a_fallback_prompt_outside_the_repo_is_rejected`: `"../p.md"` → `ValueError`.
  - `test_findings_without_dispositions_validate`: `validate_findings([{severity,path,line,title,body}], dispositions=False)` passes; with a `disposition` key it raises.
  - `test_the_shipped_harness_names_superpowers_review`: shipped config's harness `review_skill` equals the Global Constraints value and `fallback_prompt is None`.
  - `test_head_final_carries_the_engine`: a final marker with `"engine": "cli:codex"` → `head_final["engine"] == "cli:codex"`; without → `None`.
- [ ] **Step 2: Run** `uv run pytest tests/template/test_harness_reviewer.py -q` → the new tests FAIL.
- [ ] **Step 3: Implement** in `reviewer_state.py`. Generalize `_load_notes` into `_load_repo_path(path, key, field, value)` (same rules, field named in the message) and keep `_load_notes` calling it. `cli` gets its own message before the generic extra-keys error. Update `.github/pr-reviewer.json`.
- [ ] **Step 4: Run** `uv run pytest tests/template/test_harness_reviewer.py tests/template/test_local_review.py tests/template/test_review_gate.py -q` → PASS.
- [ ] **Step 5: Commit + push** (`git push` after every commit).

### Task 2: `harness_review.py plan|parse` and the prompt split in `harness.md` (L1)

**Files:**
- Create: `.agents/skills/resolve-pr-concerns/scripts/harness_review.py`
- Modify: `.agents/skills/resolve-pr-concerns/references/reviewers/harness.md` ("The reviewer prompt" section → three headed `text` blocks)
- Test: `tests/template/test_harness_review.py`

**Interfaces:**
- Consumes: Task 1's `ReviewSkill`, `fallback_prompt_path`, `validate_findings(..., dispositions=False)`, `load_reviewer`.
- Produces:
  - `HARNESS_MD: Path` = `Path(__file__).resolve().parents[1] / "references" / "reviewers" / "harness.md"`
  - `prompt_blocks(text: str) -> dict[str, str]`: the `text` fenced block under each of the headings `### Review instructions`, `### Skill brief`, `### Output contract`; `ValueError` if one is missing.
  - `build_requests(adapter, *, range_: str, issue: str, config_path: Path) -> dict[str, str | None]`: keys `prompt` (instructions + contract, or the repo's file + contract), `skill` (brief + contract with `{skill}` filled, or `None` with no `review_skill`).
  - `extract_findings(text: str) -> list[dict[str, Any]]`: raises `ValueError` (`no findings array`, `ambiguous`, or the validation message).
  - `fetch_issue(number: str, gh: Callable[[Sequence[str]], Any]) -> str`: `"none"` passes through; otherwise `"<title>\n\n<body>"`; `subprocess.CalledProcessError` propagates.
  - `main(argv) -> int`; statuses `reviewed` 0, `failed` 1, `config_error` 64. `plan --range A..B --issue N|none [--config PATH]` prints `{"status": "planned", "skill": {"name","install_url"}|null, "cli": null, "requests": {...}}` (exit 0); `parse FILE` prints `{"status": "reviewed", "findings": [...]}` or `failed`.
- Algorithm for `extract_findings`:
  1. Whole text stripped parses as JSON → validate it (a non-list or invalid list → `ValueError` with the reason). Done.
  2. Otherwise candidates = every fenced block body and every balanced top-level `[...]` span (scan with a bracket counter that skips string literals). Keep those that parse as a list *and* validate. Dedupe by `json.dumps(sort_keys=True)`.
  3. Exactly one distinct → it. None → `ValueError("no findings array in the output")` (empty/whitespace text gives the same). More than one → `ValueError("ambiguous: N different findings arrays in the output")`.

- [ ] **Step 1: Restructure harness.md's prompt** into the three headed blocks. "Review instructions" = today's prompt up to (not including) "Give each finding one severity"; "Output contract" = from there to the end, unchanged; "Skill brief" = the spec's brief text with `{skill}`, `{range}`, `{issue}` and the same rules list. Keep the surrounding prose accurate.
- [ ] **Step 2: Write the failing tests** in `tests/template/test_harness_review.py`:
  - `test_harness_md_has_the_three_blocks`: `prompt_blocks(HARNESS_MD.read_text())` has the three keys; instructions contain `{range}` and `{issue}`; contract contains `Output ONLY a JSON array` and `If you find nothing worth reporting, output [].`; brief contains `{skill}`.
  - `test_the_prompt_request_is_instructions_plus_contract` / `test_a_repo_fallback_prompt_replaces_the_instructions` / `test_the_skill_request_names_the_skill` / `test_no_review_skill_means_no_skill_request`; all requests end with the contract and have no `{range}`/`{issue}` left.
  - `extract_findings` cases: bare array; `[]` bare → `[]`; fenced ```` ```json ````; prose around an array; same array twice → it; Review Focus 1: a findings array then later `[]` → `ValueError` matching `ambiguous`; empty string and prose-only → `no findings array`; `{"a": 1}` → `ValueError`; array with a missing field → `ValueError`; brackets inside a JSON string (`"title": "x [y]"`) don't break the scan.
  - `test_fetch_issue_formats_title_and_body`, `test_fetch_issue_none_passes_through`, Review Focus 5: `test_a_failed_issue_fetch_fails_the_plan` (fake gh raises `CalledProcessError` → `main(["plan", ...])` prints `failed`, exit 1).
  - `test_parse_prints_reviewed` and `test_parse_of_empty_output_fails` via `main(["parse", path])` (capsys), exit codes 0 / 1.
- [ ] **Step 3: Run** `uv run pytest tests/template/test_harness_review.py -q` → FAIL.
- [ ] **Step 4: Implement** `harness_review.py` (module docstring lists statuses like `local_review.py`'s; inject `gh` via a module-level default so tests can pass a fake to a `run(argv, gh=...)` helper that `main` calls).
- [ ] **Step 5: Run** the test file and `uv run pytest tests/template -q -k "harness or local_review"` → PASS.
- [ ] **Step 6: Commit + push.**

### Task 3: `local_review.py --record --engine` (L1)

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/local_review.py` (`record`, `_agent_record_body`, `main`)
- Test: `tests/template/test_local_review.py` (or the existing `--record` tests' file: `grep -n "def test_.*record" tests/template/*.py`)

**Interfaces:**
- Consumes: Task 1's `ReviewerAdapter.review_skill`.
- Produces: `record(..., *, final: bool, inline: bool, engine: str | None = None)`; marker key `"engine"`; `ENGINE_PATTERN = re.compile(r"^(prompt|skill:\S+|cli:\S+)$")`.

- [ ] **Step 1: Write the failing tests:**
  - `test_the_record_names_its_engine`: `record(..., engine="cli:codex")` → posted marker JSON has `"engine": "cli:codex"`, body contains ``via `cli:codex` ``.
  - `test_a_round_recorded_without_an_engine_claims_none`: no engine → marker `"engine": null`, body says "engine not stated" and never "did not run".
  - `test_a_prompt_round_under_a_configured_skill_says_the_skill_did_not_run`: adapter with `review_skill=ReviewSkill("s:review", None)`, engine `prompt` → body contains ``(configured skill `s:review` did not run)``; engine `skill:s:review` → no such text; adapter without skill + `prompt` → no such text.
  - `test_a_malformed_engine_is_a_usage_error`: `main([... "--record", f, "--engine", "codex"])` → exit 64; `--engine` without `--record` → 64.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** `uv run pytest tests/template -q -k "local_review or harness"` → PASS.
- [ ] **Step 5: Commit + push.**

### Task 4: The round's engine order in the docs (L1)

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/references/reviewers/harness.md` ("How a round runs" step 3, "Recording a round", "Config", new "The review engine" section)
- Modify: `.agents/skills/resolve-pr-concerns/SKILL.md` (delegations line + "Harness review rounds")
- Test: `tests/template/test_harness_review.py`

- [ ] **Step 1: Write the failing doc tests:** `test_harness_md_documents_the_engine_order` (harness.md contains `harness_review.py plan`, `harness_review.py parse`, `--engine`, `review_skill`, `fallback_prompt`, `https://github.com/obra/superpowers`, and the phrase `warn` near `not installed`); `test_skill_md_points_to_the_engine_order` (SKILL.md "Harness review rounds" mentions `harness_review.py` and the skill → prompt order).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Write the docs.** Step 3 of a round becomes the try order (L1: skill if installed → prompt; leave a one-line placeholder that L2 fills for the CLI). Include the loud chat warning, verbatim from the spec, when `review_skill` is set but not installed. Config section shows the new keys and their validation. Recording section documents `--engine` and the fallback note.
- [ ] **Step 4: Run** the doc tests + `uv run pytest tests/template -q` → PASS.
- [ ] **Step 5: Commit + push.** L1 is done: run `make lint` here.

### Task 5: The per-developer local file (L2)

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/harness_review.py`
- Modify: `.gitignore` (add `.github/pr-reviewer.local.json` under a `# Per-developer reviewer settings` comment)
- Test: `tests/template/test_harness_review.py`

**Interfaces:**
- Produces:
  - `class CliSpec(NamedTuple): command: tuple[str, ...]; timeout_seconds: int = 900; skill: bool = False`
  - `LOCAL_CONFIG_NAME = "pr-reviewer.local.json"` (sibling of the committed config)
  - `load_local_cli(config_path: Path, adapter: ReviewerAdapter, *, tracked: Callable[[Path], bool]) -> CliSpec | None`: no file → `None`; tracked → `ValueError` ("untrack it and add it to .gitignore"); top level may hold only `reviewers`; `reviewers` only the active local adapter's key; that entry only `cli`; anything else → `ValueError` naming the full key path (e.g. `review_rounds`, `reviewers.harness.display_name`).
  - `plan` now fills `cli` (`{"command", "timeout_seconds", "skill"}`) and `requests["cli"]` (the skill request when `cli.skill` and a skill is configured, else the prompt request).

- [ ] **Step 1: Write the failing tests:** absent file → `None`; valid file → `CliSpec(("codex","exec","-"), 900, False)`; parametrized rejections for `{"active": "x"}`, `{"review_rounds": {}}`, `{"reviewers": {"other": {...}}}`, `{"reviewers": {"h": {"display_name": "x"}}}`, `cli.command` `[]` / `["", "x"]` / `"codex"`, `timeout_seconds` `0` / `true`, `skill` `"yes"`; a tracked file (fake `tracked` returns True) → `ValueError` matching `untrack`; `plan` with `skill: true` uses the brief, with `skill: false` the prompt; `test_the_template_gitignores_the_local_file` (`.gitignore` contains `.github/pr-reviewer.local.json`).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** (`tracked` default runs `git ls-files --error-unmatch <path>`, returning False on `CalledProcessError`). **Step 4: Run** → PASS.
- [ ] **Step 5: Commit + push** (on L2: `gh stack add 165-l2-vendor-cli` before the first L2 commit).

### Task 6: `harness_review.py run-cli` and the CLI set-up docs (L2)

**Files:**
- Modify: `.agents/skills/resolve-pr-concerns/scripts/harness_review.py`
- Modify: `.agents/skills/resolve-pr-concerns/references/reviewers/harness.md` (new "Running rounds in another vendor's CLI" section; fill the step-3 CLI line)
- Test: `tests/template/test_harness_review.py`

**Interfaces:**
- Consumes: Task 5's `CliSpec`, `load_local_cli`; Task 2's `build_requests`, `extract_findings`.
- Produces: `run_cli(spec: CliSpec, request: str, run: Callable[[Sequence[str], str, float], tuple[int, str, str]]) -> dict[str, Any]` returning the result object (`reviewed` with `findings` and `engine` `cli:<argv0 basename>`, or `failed` with `detail` and `stderr_tail` (last 500 chars)); `run-cli` subcommand prints it, or `{"status": "no_cli"}` exit 0.

- [ ] **Step 1: Write the failing tests** with a fake `run`: success (array on stdout) → `reviewed`, request passed as stdin, timeout passed through; non-zero exit with a valid array → `failed`; `FileNotFoundError` → `failed` matching `not installed`; Review Focus 2: `subprocess.TimeoutExpired` whose `output` holds a valid array → `failed` matching `timed out`; Review Focus 3: exit 0, stdout empty, stderr holds an array → `failed` matching `no findings array`; garbage stdout → `failed`; `main(["run-cli", ...])` with no local file → `no_cli`, exit 0. Plus one real-subprocess test: a tiny fixture script under `tests/template/fixtures/` (`fake_review_cli.py`, echoes a fixed array after reading stdin) run through the default `run` via `[sys.executable, fixture]`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** (default `run` = `subprocess.run(argv, input=request, capture_output=True, text=True, timeout=..., check=False)`, `# nosec B603` with the reason).
- [ ] **Step 4: Write the CLI docs** (Context7-check each CLI first): the local file and its allowed keys, try order with the CLI first, codex (`codex exec --sandbox read-only -`), claude (`claude -p` with a read-only `--allowedTools` list; `"skill": true` adds `Skill`), gemini only if its headless + read-only flags are confirmed; what `failed` means; API-key/gateway set-ups out of scope; how the record shows `via cli:<name>`. Add a doc test asserting the section names `pr-reviewer.local.json`, `run-cli`, `codex exec` and `claude -p`.
- [ ] **Step 5: Run** `uv run pytest tests/template -q` → PASS; `make lint` → exit 0.
- [ ] **Step 6: Commit + push.**

## After the tasks (orchestrator)

E2E (build-from-issue Step 6): on this PR, run `harness_review.py plan` and `parse` on a real subagent reply; with a temporary local file naming `claude -p` (`"skill": false`), run `run-cli` for real; record rounds with `--engine`. Then `make pr_check` on L2, `make lint` on L1, `gh stack submit`.
