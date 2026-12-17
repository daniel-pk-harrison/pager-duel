# Review record: replay-confirmation

The diff: the replay's manifestation confirmation — the fix for issue #67. Base
`d26ac58`; the reviewed commit is `1a59233`, and the review's two response commits are
`545068f` (the design bullet) and `079a0a9` (the disjoint-failure pin). Review and check
ran as two fresh reviews in sequence; the response is the author's.

## Review

Diff under review: commit `1a59233` against base `d26ac58` (`.superpowers/sdd/m3/review-confirm-package.txt`).
Task: issue #67 (`.superpowers/sdd/m3/replay-followup-issue.md`).

Evidence gathered for this review:

- `uv run pytest tests/test_match.py -q` on the branch: **42 passed in 4.23s**.
- `uv run ruff check src/pager_duel/match.py tests/test_match.py`: All checks passed.
- `uv run ruff format --check` on both files: already formatted.
- `uv run pyright src/pager_duel/match.py`: 0 errors, 0 warnings.
- Pre-fix probe (scratch copy under `/tmp/pager-duel/`, since deleted): HEAD's tests run
  against the base `d26ac58` `src/pager_duel/match.py` fail both replay tests —
  `test_a_replayed_match_whose_break_never_manifests_pages_nobody` fails with
  `AssertionError: nobody is paged for a break that never showed` (the pre-fix code pages the
  on-call for a break that never manifested — exactly issue #67), and the updated event-sequence
  assertion in `test_a_replayed_match_applies_the_accepted_break_and_pages_with_its_alert` fails
  with the missing `checks` (manifest) event. The new test is not vacuous and the updated
  assertion pins the new shape.

### 1. The decision issue #67 requires is not recorded anywhere in the repository

- **Place**: `docs/design.md` section 13 (unchanged by the diff). The diff touches only
  `src/pager_duel/match.py` and `tests/test_match.py`.
- **Problem**: Issue #67's "What is needed" says: "a decision, recorded in docs/design.md
  section 13 — either the replay confirms manifestation after the apply (and what it records
  when the break never showed: no match, or a match flagged as such), or the trade-off is
  accepted as written." The PR implements the first option and chose "no match"
  (`MatchResult(None, None, recording)` at src/pager_duel/match.py:760), but section 13 of
  the design doc — the run-orchestration section a future run engine (task 7b) must follow —
  says nothing about the confirmation window or the no-match outcome. Grepping design.md for
  "manifest"/"confirm" finds no relevant text.
- **What goes wrong**: The semantic decision that a non-manifesting replay is "no match",
  recorded with the break event and manifest rounds but no verdict, is visible only in code
  comments and the closed issue. A reader of design.md section 13 will not know that
  `play_replayed_match` can now return a no-match result whose recording still carries a
  break event claiming `validation.passed: true`. AGENTS.md permits writing a decision and
  its reason "in the design doc or the pull request", and the PR description becomes the
  squash commit on `main`, so this does not have to block the merge — but the issue asked
  for design.md specifically, and nothing in the diff does it.
- **Blocks**: No — conditional on the controller acting: the PR description must state the
  decision (replay confirms manifestation after the apply; a break that never shows is no
  match, not a flagged match; the recording keeps the break copy and the manifest rounds)
  and its reason (issue #67). Adding the decision to docs/design.md section 13 is the
  issue's preferred home and a one-line change if the controller wants it in this PR.

### 2. The replay's manifest window has no test for a failing round that shares nothing

- **Place**: `tests/test_match.py` — the new test
  `test_a_replayed_match_whose_break_never_manifests_pages_nobody` (line 1364) and the
  updated success test (line 1307); gate code at `src/pager_duel/match.py:757-760`.
- **Problem**: The one path where the gate refuses to page even though the replayed shop is
  visibly failing — a round that fails checks *outside* the invention's `no_action_run`
  failure set keeps the window polling, and on expiry the last round's `failed & shared` is
  empty, so the match ends as no match (the owner's #37 semantics, restated in
  `manifested_round`'s docstring) — is not pinned by any replay test. The new test only
  covers an all-healthy window; the success test only covers a round-1 shared failure.
- **What goes wrong**: If a future edit drops the `share_with` argument or the intersection
  re-check at match.py:759, a disjoint failing round could end the window or page for a
  break that did not reproduce the invention's failure, and no replay test would fail. The
  risk is low because the helper behavior is tested for `play_match` (`disjoint_forever`
  test, tests/test_match.py:834) and the current code path is one line, but the replay's
  gate is a new composition of two tested halves.
- **Blocks**: No. Minor coverage gap; the behavior follows from the shared helper and is
  covered there. A table entry or a small `disjoint_forever`-style replay test would close
  it if the controller wants belt-and-braces.

### Verified non-issues (checked, nothing wrong)

These were probed so the check phase need not redo them:

- **The shared set cannot be empty or wrong for an accepted invention.**
  `validate_break` (src/pager_duel/referee.py:131) requires `checks_fail`, i.e.
  `len(no_action_run.failed) >= 1`, for `passed`; `play_replayed_match` refuses any
  invention whose validation did not pass (match.py:734); and the event's
  `no_action_run` field is the same round object passed to `validate_break`
  (match.py:481 vs 491). So `shared` is always non-empty when the gate runs. If a future
  run engine rebuilds the invention from the ledger's accepted-break payload
  (src/pager_duel/ledger.py:196), the payload is documented to hold the copied break event,
  which carries `no_action_run`; and a mismatched checks file could only make the gate fail
  closed (no match), the safe direction.
- **Window expiry is honest.** `manifested_round` (match.py:296-324) returns immediately on
  a round failing a shared check; on expiry it returns the last round, whose
  `failed & shared` is then empty by construction, so the gate at match.py:759 correctly
  yields no match. The intersection re-check is redundant with the helper's contract but
  harmless and defensive.
- **The no-match shape has precedent.** `MatchResult(None, None, recording)` is the same
  shape `play_replayed_match` already returns when warm-up fails (match.py:745-746), which
  the existing test at tests/test_match.py:1572 documents as the shape the run engine reads
  as "no match on this shop". `stopped_by_budget` is correctly `False`. No production
  caller of `play_replayed_match` exists yet, so no consumer misreads the shape today.
- **The new test reaches its behavior and fails pre-fix** (probe above): pre-fix, the code
  goes straight from the break copy to `_page_and_judge`, the `never_paged` factory raises,
  and the test errors; the recording assertions (break copy present, one manifest round, no
  steps, no verdict) pin the outcome shape.
- **Docstrings and comments tell the truth**: the `play_replayed_match` docstring's
  "same no-action window play_match gives a break to matter" matches
  `manifested_round("manifest", plan.no_action_s, ...)` and play_match's own replay window;
  the inline comment's #37 semantics match `manifested_round`'s behavior.
- **Nothing a public reader should not see**: only public issue numbers (#67, #37, #42),
  no private paths, names or machine details in the diff.
- **No conflict with the recording gates**: `gates/checks/recording_schema.py` and
  `recording_validation.py` hold no phase allowlist; the new `"manifest"` phase is free.
  No `site/` code consumes phases yet.
- **Existing tests correctly updated**: the only sequence-pinning replay test was the
  success test, updated to include the manifest `checks` event; the budget-stop and
  label tests do not pin the sequence and pass unchanged (42/42 green).

## Check

Findings from `confirm-review.md`, ruled against base `d26ac58`, head `1a59233`.
Fast suite on the branch: `uv run pytest tests/test_match.py -q` → 42 passed in 4.27s.
Working tree left clean; probes written under `/tmp/pager-duel/` and deleted by full path.

### 1. The decision issue #67 requires is not recorded anywhere in the repository

The semantic decision (replay confirms manifestation after the apply; a break that never
shows is no match) exists only in code and the closed issue — docs/design.md section 13 is
unchanged and says nothing about it.

**CONFIRMED** (non-blocking, as the reviewer ruled).

Evidence:

- `git diff --stat d26ac58 1a59233` → only `src/pager_duel/match.py` and
  `tests/test_match.py`; docs untouched.
- `grep -n -i "manifest\|confirm" docs/design.md` → three hits (lines 107, 173, 371), all
  about Kubernetes install manifests; nothing about the confirmation window or the
  no-match outcome. Read section 13 (lines 498-518): run plans, SQLite ledgers, resume,
  pilot sizing — no replay-confirmation text.
- The issue text (`.superpowers/sdd/m3/replay-followup-issue.md`) does ask for "a decision,
  recorded in docs/design.md section 13", so the issue's preferred home is untouched.
- Mitigating fact the reviewer's condition leans on: the prepared PR description
  (`.superpowers/sdd/m3/pr-confirm-body.md`, lines 3-9) already states the decision and
  its reason and closes #67, which satisfies AGENTS.md ("write the decision and its reason
  in the design doc or the pull request"). So the reviewer's "Blocks: No — conditional on
  the controller acting" holds, with one narrowing: the PR-description half of the
  condition is already met by the drafted body; only the design.md edit (or an explicit
  decision to rely on the PR body) remains for the controller.

### 2. The replay's manifest window has no test for a failing round that shares nothing

No replay test covers a manifest round failing checks outside the invention's
`no_action_run.failed` set: the window keeps polling, expires, and the gate at
match.py:759-760 returns no match.

**CONFIRMED** (non-blocking, as the reviewer ruled), with the reachability and
test-difficulty facts the controller needs below.

Evidence — the gap is real:

- The two replay tests pin only the endpoints: the never-manifests test
  (`tests/test_match.py:1364`) uses `healthy_forever` (no failing round at all) and the
  success test (`tests/test_match.py:1307`) has its single manifest round fail all checks
  (the fake world at `tests/test_match.py:77` fails every check when the port is wrong).
- A throwaway probe confirmed a subtlety that makes the gap wider than it looks: with
  `_accepted_invention` as written, `invention.event["no_action_run"]["failed"]` is **all
  10 checks** (probe output: `SHARED SET : ['add-to-cart', ..., 'view-cart']` — the full
  list), so a disjoint failing round is impossible with the standard helper. Any pinning
  test must build its own invention with a proper-subset shared set.

Evidence — the path is reachable in product behavior, narrowly:

- Code path verified by reading: `manifested_round` (src/pager_duel/match.py:316-324) does
  not end the window on a round whose failures miss `share_with`; at expiry it returns the
  last round, and the gate (`match.py:759`) then sees an empty intersection and returns
  `MatchResult(None, None, recording)`.
- One product fact narrows the scenario: the warm-up gate (`_healthy_start`, early return
  at match.py:745-746) refuses a shop already failing at start — my first probe draft hit
  exactly this (recording ended at `health` with zero manifest rounds). So the reachable
  product scenario is: shop healthy at warm-up, break applied, then a round fails checks
  the invention's no-action run never failed — the diff manifesting on different checks on
  the fresh shop, or an unrelated check failing during a window in which the break itself
  never shows. Issue #37's own replay window (invention validation, match.py:476-478) is
  built on disjoint failing rounds being a real phenomenon, so the manifest window — the
  same helper — can meet them too.

Evidence — a pinning test is cheap (~50 lines, no new infrastructure) and would catch
both mutations the reviewer names. Probe (written, run against HEAD, then deleted):

- Part (a), the invention: `_accepted_invention` cannot be reused (shared set is all 10
  checks); instead call `match.invent_break` directly (pattern at tests/test_match.py:1187)
  with a ~6-line runner that fails only `names[:5]` when the port is wrong. Probe output:
  `validation: True {...all rules True}`, `no_action failed: ['home', 'catalog-api',
  'product-detail', 'product-detail-second', 'add-to-cart']` — a proper subset.
- Part (b), the replay: `play_replayed_match` on a fresh `FakeClient(_healthy())` with a
  runner keyed on the fake client's port (healthy at 8000, fails `names[5:]` otherwise —
  the `_fake_rounds` pattern), plan `no_action_s=0.2, heal_gap_s=0.05`, and the existing
  `never_paged` factory.
- Result: **2 passed in 0.70s** — the window kept polling past the disjoint rounds
  (1325 rounds at `heal_gap_s=0.0`; use 0.05 to keep the recording small, as the existing
  disjoint test does), expired, returned validation/verdict `None`, nobody paged, recording
  ending at the manifest rounds.
- Mutation coverage: dropping `share_with=shared` (match.py:758) ends the window on the
  first failing round, so an asserted manifest-round count >= 2 fails; deleting the
  intersection re-check (match.py:759) lets the disjoint expiry round proceed to
  `_page_and_judge`, where `never_paged` raises. Both mutations the reviewer worries about
  are caught.

Verdict on severity: agrees with the reviewer — minor, non-blocking. The behavior is
correct in current code, the shared helper is tested for `play_match`
(`disjoint_forever`, tests/test_match.py:811-848), and the uncovered scenario needs a
narrow product coincidence. But the cost of closing it is low and the test would be
mutation-catching, not decorative; the controller's choice is between adding it and
writing down why not, and the facts above are the whole basis for that choice.

## Response

**Finding 1 — the decision #67 asks for is not recorded in the repo (confirmed, not
blocking): fixed.** docs/design.md section 13 now carries the decision and its reason:
the replay never re-validates — the invention's verdict is the single source — but it
confirms the break went live before the page, one no-action window after the apply,
ending on a failing round that shares a check with the invention's no-action run; a
break that never shows is no match (commit `545068f`). The issue named the design doc
as the decision's home, so the PR body's statement is now backed by it.

**Finding 2 — no replay test pins the window for a failing round that shares no check
(confirmed, not blocking): fixed.** Added
`test_a_replayed_match_ignores_a_failing_round_that_shares_no_check`: a hand-built
Invention whose no-action set names a check the fake shop never fails, with a check
runner that fails exactly one real check once the break is applied — the window ends on
the disjoint failure, nobody is paged, and the round is recorded (commit `079a0a9`). The
invention is built by hand because, as the check pointed out, a real invention's
no-action set is every check the fake shop fails, so no failing round could ever be
disjoint from it; the test pins the gate, not the invention flow, and says so. The
check's probe had verified the path behaves as claimed on the reviewed head and that a
test of this shape catches both mutations the reviewer names.

Both fixes are docs- and test-only; the full fast suite passes at 458 passed, 9 skipped,
with ruff, pyright and the four gates clean.
