# review-gate false successes (#141): design

## Intent

`review-gate` is the status a ruleset requires before a PR merges. A consumer
repo's review of the vendored skills found four ways it posts **success** when it
shouldn't. Each one lets a PR merge without the review or the owner approval the
gate exists to enforce. They only bite repos with a reviewer or a CODEOWNERS file
(the template itself runs `"active": null`), so they surface in consumers, who
can't patch the vendored folder.

Goal: the gate posts success only when the review and ownership state really
allow it. Non-goals: what #98 judged theoretical (PRs sharing a head SHA, stale
reads mid-collection), and full GitHub fidelity for CODEOWNERS matching (only
line validity, escapes and `!` are in scope; see item 4). Anti-goal: over-gating
(blocking owner-authored PRs, or holding threads a ruleset already holds).

## Approaches (decided 2026-12-13)

| Item | Options considered | Picked |
|---|---|---|
| 1 Open threads | make the code wait on threads for every reviewer / narrow the docs to local reviewers | **Code matches the docs** (user) |
| 2 Pagination | one sensible way: `--paginate`, as `merge_gate.py` does | — |
| 3 Transient green | (a) in `collect_state`: no head status means timing can't place the trigger / (b) in `review_gate` only: post pending on a no-status carry | **(a)** (user): one place, and agents reading `reviewer_state.py` get the same answer as the gate |
| 4 CODEOWNERS | (A) the card literally: drop every line with `!`, `[ ]` or `\` / (B) drop exactly the lines GitHub skips and read escapes and `!` as GitHub does / (C) fail closed on any line the gate can't parse | **(B)** (user). (A) under-gates `/app/\[id\]/ @bob`, which GitHub honors; (C) blocks owner-authored PRs |

Stack: none - four small independent fixes below the stack signals; the user chose one PR.

## 1. Open reviewer threads, any reviewer

`gate_status` (`review_gate.py`) reads `open_findings` only on the local-review
path. A PR-round reviewer whose verdict is `findings` (or `pass` with older
threads still open) passes the gate with its threads open when the default
branch's rules don't require conversation resolution. `SKILL.md` (Overview,
"Local review rounds", merge-ready bar), `references/reviewers/coderabbit.md` and
`test_pr_reviewer_seam.py` promise that "otherwise `review-gate` itself waits for
them" for any reviewer.

Design:
- `gate_status` fails with `N <reviewer> thread(s) still open` wherever it would
  otherwise return success, when `open_findings` is non-empty and threads aren't
  enforced. Same wording as the local path; pending/failure outcomes earlier in
  the function are unchanged (they already block).
- `_want` reads the rules (`_threads_enforced`) for any reviewer with open
  findings, not only a local one. When the rules require conversation
  resolution, the gate leaves the threads to that rule, as the local path does
  (resolving a thread fires no Actions event, so a thread-based status would lag).
- The 30-minute sweep (`review-gate.yml`, `--all-open`) already runs for every
  reviewer, so it clears the failure once threads resolve.
- Docs: re-read the four promise sites. They should hold without edits; update
  only a sentence that says the gate waits only for a local reviewer. Tighten the
  seam test only if it can pin the new behavior.

## 2. Thread pagination

`_THREADS_QUERY` (`reviewer_state.py`) reads `reviewThreads(first:100)` with no
cursor, so thread 101 onward is never seen. `open_findings`,
`unresolved_thread_total`, the thread verdict and `_local_gate_status` all
undercount.

Design: add `$endCursor` and `pageInfo { hasNextPage endCursor }` to the threads
connection, run the query with `gh api graphql --paginate` (as `merge_gate.py`
does), and concatenate `reviewThreads.nodes` across pages. The other fields
(`headRefOid`, `commits`, `prCommits`, `mergeStateStatus`) are read from the
first page. Reuse or mirror `merge_gate`'s `_pages` handling of the paginated
output. Test: a PR whose 101st thread is an open reviewer finding reports it.

## 3. Transient green before the head has a status

`collect_state` bounds when the head reached the PR by
`head_at = max(committed_at, first_status)`. On the gate's first read of a new
head there is no status yet, so `head_at` is the commit time. A commit made before
a trigger, then pushed, makes that trigger look `on_head`. If the trigger was
answered "no changes", the old verdict carries and the gate posts success. Its
own post then gives the head a status newer than the trigger, the next pass reads
`on_head` false, and the gate flips to failure. With auto-merge on, that window
can merge the PR.

Design: when the head's statuses were read (the adapter has a done pattern; without
one the outcome is `not_tracked` and timing is never used) and there are none, the
timing evidence can't place the request. Then `on_head` holds only on the other
evidence, a verdict-bearing review of this head posted after the request
(`_verdict_review_since`). The first read now agrees with every later read: the
gate posts "has not reviewed <sha>: post `<trigger>`", and the agent sees
`needs_trigger: true`, as it would seconds later anyway.

Unchanged: the same-patch carry (rebase / merge from base) does not depend on
timing. A trigger posted after the head's first status still counts.

## 4. CODEOWNERS lines GitHub skips

`path_owners.parse_codeowners` marks lines with `!`, `[`, `]` or `\` as skipped,
and skipped lines still win last-match-wins with no owner. So `* @alice` then
`/app/[slug]/ @bob` leaves `app/[slug]/page.tsx` ungated, though GitHub skips the
invalid second line and `@alice` owns the file. `test_path_owners.py`
(`test_bang_and_bracket_patterns_are_skipped`) pins that wrong premise.

What GitHub actually does, checked on 2026-12-13: GitHub's
`codeowners/errors` API on a public repo reports `/src/app/[locale]/layout.tsx`
as `Invalid pattern` ("both `[` and `]` must be escaped with a `\`"). The
public `chdsbd/codeowners-comparison` project records 4,157 line/path cases
read from GitHub and documents the rules below. (It has no license, so the tests
use our own cases written from these behaviors, not its data.)

Design. The parser returns, in file order, only the lines GitHub applies:

- **Dropped (GitHub skips the line, as if absent):**
  - an unescaped `[` or `]` in the pattern;
  - a `\` escaping anything but a space, a tab, `#`, `[`, `]` or `\`;
  - `***` in the pattern;
  - any owner token that isn't `@user`, `@org/team` or an email address with a
    dot in its domain (`@first.last`, `@acme/team/sub`, `admin@localhost`,
    `@acme/ok not-an-owner` all drop the line).
- **Kept but owning nothing (equivalent to dropped for matching):** escaped
  brackets that don't pair up by count (`notes\[1`); a pattern with no slash
  starting with `\[`.
- **Read as GitHub does:**
  - Escapes `\ `, `\<tab>`, `\#`, `\[`, `\]`, `\\` are literal characters. An
    escaped space doesn't split the pattern from the owners (`My\ Documents/ @x`).
  - An unescaped `#` starts a comment anywhere, even mid-pattern (as today), but
    `\#` does not.
  - `!` is not negation. With a slash in the pattern it's a literal character
    (`!important/notes.md` owns that file). Without a slash, GitHub drops the `!`
    and matches files only, not directories (`!secrets` owns `secrets` and
    `config/secrets`, not `secrets/key`).
- **Delegated (unchanged):** a valid line naming a team or email owner, alone or
  beside users, stays a `skipped=True` rule with no owners: it still takes part in
  last-match-wins, and its paths are left to GitHub's own code-owner rule.
- A user that doesn't exist keeps its line (GitHub applies it); the gate keeps
  requiring that owner, as today.

Out of scope, noted in the module docstring: `?` matching one byte rather than one
character, and escaped brackets matching a path that contains the backslashes.

Tests: rewrite `test_bang_and_bracket_patterns_are_skipped` around the real
behavior, including the card's case (`* @alice`, `/app/[slug]/ @bob` →
`app/[slug]/page.tsx` owned by `alice`), the escaped twin (`/app/\[slug\]/ @bob`
→ `bob`), `!` with and without a slash, each escape, each dropped-owner form, and
team/email delegation unchanged.

## Left to the builder

- Function names and whether item 4's validity check lives in `_resolvable` or a
  new helper.
- Whether item 2 reuses `merge_gate._pages` (review_gate already imports
  `merge_gate`; `reviewer_state` must stay importable on its own) or mirrors it.
- Exact docstring wording, kept in the existing style.
