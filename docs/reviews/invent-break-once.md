# Review record: invent-break-once

The diff: split `play_match` into shared phases and add the free-break invention
(`invent_break` and the `Invention` result) — the first half of the run engine (issue
#42). Base `3168b32`; commits `58e9618` (refactor), `15964de` (engine) and `a1b8ab7`
(the review fix below). Review and check ran as two fresh reviews in sequence; the
response is the author's.
## Review

Diff under review: `.superpowers/sdd/m3/review-invent-package.txt`
(base `3168b32`, commits `58e9618` + `15964de`, `src/pager_duel/match.py` and `tests/test_match.py`).

### 1. `invent_break`'s warm-up-failure branch ships without a test

- **Place:** `src/pager_duel/match.py`, `invent_break`, the `if healthy.failed:` branch (lines 672–677). No test in `tests/test_match.py` reaches it: all three new tests use `FakeClient(_healthy())`, and `invent_break` has exactly three call sites, all in those tests.
- **Problem:** The branch returns a specific public shape — `Invention(diff=[], alert=None, validation=Validation(passed=False, rules={}, repeats=False), event=None, repeats=False, stopped_by_budget=False)` — and this is one of the five outcomes the run engine (task 7b) must branch on. Nothing pins it.
- **What goes wrong because of it:** A later refactor can silently change the shape — e.g. set `stopped_by_budget=True` on a warm-up failure, or emit a break event where none was measured — and 7b could page or replay on the wrong outcome with no test failing. It also breaks the repo's own rule (AGENTS.md: "Write a test that fails, then the code that makes it pass"): this branch shipped untested.
- **Evidence the behavior is correct today:** a throwaway probe (run, then deleted) drove `invent_break` with a check runner that never passes: the returned Invention had exactly the shape above, the recording held only `schema`, `match`, `health` (no break, no verdict, no steps), the agent factory was never called, and teardown ran.
- **Blocking?** No. The behavior is verified correct and the shape is documented in the `Invention.event` field comment. But the pinning test is one small test away and should be added — in 7b at the latest, when the run engine starts depending on the distinction.

### 2. `invent_break` silently ignores `plan.break_name`

- **Place:** `src/pager_duel/match.py`, `invent_break` (lines 644–704). The function never reads `plan.break_name` and never calls `_load_break_if_scripted`, while accepting any `MatchPlan`.
- **Problem:** If a caller passes a scripted plan (or a `break_label` that does not match it), the script is neither loaded nor applied; the model invents under whatever label it was handed and the recording says the break was that label.
- **What goes wrong because of it:** A wiring slip in the run engine would record a "free" invention under a scripted break's name — a recording whose `break` label does not correspond to anything the referee played, in a product whose whole claim is that recordings are honest. `play_match` enforces its side of this contract with `_load_break_if_scripted`; `invent_break` enforces nothing.
- **Blocking?** No. The only intended caller is task 7b, which invents for `"free"` entries with `break_name=None`, and the docstring says "One free break". A one-line guard (`plan.break_name is not None` → `ValueError`) would make the contract enforced instead of intended; worth adding in 7b or as a follow-up.

### Checked and clean

- **The refactor preserves `play_match`'s observable behavior.** Line-by-line comparison of the removed and added code: the match event's fields and firing order, the warm-up loop, breaker steps emitted before the budget check, the after-break / no-action / repair / replay round sequence, the break event's fields with `alert` only when validation passed, the repeat verdict emitted before reset, the breaker budget stop (`MatchResult(None, None, recording, True)`), the on-call budget stop (`MatchResult(validation, None, recording, True)`), the warm-up failure (`MatchResult(None, None, recording)`) and the `finally` teardown under `keep_cluster` are all unchanged. The one semantic-looking edit, `alert = _alert(no_action) if validation.passed else None` (was: unconditional), is behavior-identical because `_alert` is pure and the alert was only ever stored or paged on a pass; `cast("str", broke.alert)` in `play_match` is safe for the same reason.
- **Existing tests pass untouched.** The test diff is purely additive. `uv run pytest tests/test_match.py tests/test_cli.py -q` → 80 passed. `uv run pytest --ignore=tests/cluster -q` → 450 passed, 9 skipped. `uv run ruff format --check . && uv run ruff check . && uv run pyright` → clean, 0 errors. `uv run python gates/run.py` → all four gates pass (exit 0). `tests/cluster` was not run, per this review's constraints; CI covers it.
- **`invent_break` honors its contract.** Validation runs exactly once (one `_break_and_validate` call); the on-call factory is never invoked (test 1 pins this with a factory that asserts `side == "breaker"`); no verdict is ever emitted (all three tests assert its absence); a budget stop records the breaker's partial steps with their spend (test 3 asserts `cost_usd == 0.01`); teardown runs in `finally` (tests 1 and 3).
- **The caller can tell every outcome apart.** Accepted (`validation.passed`), rejected (event set, validation failed, `repeats` False), repeat (event set, `repeats` True), budget stop (`stopped_by_budget` True, `event` None), warm-up failure (`stopped_by_budget` False, `event` None) — all distinguishable from the `Invention` alone.
- **The added `event` field on `Invention` is a justified deviation from the brief's sketch.** The break event's rounds and inventory are not otherwise on the Invention, and the brief's section 3 requires the replay to copy the invention's break event verbatim; the merged ledger (`#65`) likewise says the payload must rebuild "the Invention and the copied break event". Test 1 pins "verbatim" by comparing the recording's break event (minus `ts`) against a JSON round-trip of `invention.event`.
- **The Invention carries no state it should not.** No clients, no world, no plan — only result data. The mutable containers inside a frozen dataclass follow the brief's own sketch and the house style (`MatchResult` holds a `Validation`).
- **Nothing a public-repo reader should not see.** No private paths, names or machine details in the diff; test paths are repo-relative.

## Check

Review under check: `.superpowers/sdd/m3/invent-review.md`
Diff under review: `.superpowers/sdd/m3/review-invent-package.txt`
(base `3168b32`, commits `58e9618` + `15964de`, head `15964de`).

Method: read `src/pager_duel/match.py` and `tests/test_match.py` at head; two throwaway
probes under `/tmp/pager-duel/` (run, then deleted by full path); fast test suite re-run.
No repository file was edited.

### 1. `invent_break`'s warm-up-failure branch ships without a test — CONFIRMED (non-blocking, as reported)

The finding: `src/pager_duel/match.py` lines 672–677, the `if healthy.failed:` branch of
`invent_break`, has no test; all three `invent_break` tests use a client that passes
warm-up, so the branch's public outcome shape is unpinned.

Evidence:

- `rg -ln "invent_break" src tests` → exactly two files: `src/pager_duel/match.py`
  (the definition) and `tests/test_match.py`. The three call sites are lines 1168, 1213
  and 1246. All three build their world from `FakeClient(_healthy())` with
  `check_runner=_fake_rounds(client)`; `_fake_rounds` (test_match.py:76–86) passes every
  round while the frontend Service points at 8000, which `_healthy()` sets. So
  `healthy.failed` is always False and lines 672–677 are unreachable from any test.
  No production caller exists anywhere in `src/`, so nothing else reaches the branch
  either.
- Probe (drove `invent_break` with a check runner that never passes, an agent factory
  that raises if called, and a teardown that records): output was exactly
  `diff: []`, `alert: None`,
  `validation: Validation(passed=False, rules={}, repeats=False)`, `event: None`,
  `repeats: False`, `stopped_by_budget: False`, teardown ran (`['down']`), and the
  recording held only `['schema', 'match', 'health']` — the shape the reviewer described,
  correct today.

Severity check: the behavior is verified correct, no production caller can hit the branch
with a scripted plan or a page, and the full fast suite passes. A missing pinning test is
a refactor risk for task 7b, not a defect in what ships now. Non-blocking stands; the pin
should land with 7b or immediately after.

### 2. `invent_break` silently ignores `plan.break_name` — CONFIRMED (non-blocking, as reported)

The finding: `invent_break` (match.py:644–704) accepts any `MatchPlan`, never reads
`plan.break_name` and never calls `_load_break_if_scripted`, so a scripted plan is
neither loaded nor applied while the recording claims whatever `break_label` was passed.

Evidence:

- Read of match.py:644–704: the plan is used only for `checks_path`, `_clients`,
  `_World` and `_match_event`; `plan.break_name` appears nowhere in the function, and
  `_load_break_if_scripted` is called only from `play_match` (match.py:590).
- Probe: `dataclasses.replace(_plan(), break_name="no-such-script")` handed to
  `invent_break` completed with no error; the recording's match and break events both say
  `"free"`. The same plan handed to `play_match` was refused — it died in
  `_load_break_if_scripted` → `load_break` at match.py:157 with
  `FileNotFoundError: .../breaks/no-such-script.json`. (The probe expected `ValueError`
  and caught `FileNotFoundError` instead — a missing script surfaces as a file error,
  not a `ValueError`; the refusal itself is what the contrast needed, and it holds.)

Severity check: the only callers in the repo are the three tests, all of which use
`_free_plan()` (`break_name=None`), and the function's contract is "One free break".
There is no wiring today that can pass a scripted plan, so no dishonest recording is
possible in this diff; the exposure is a future wiring slip in 7b. Non-blocking stands;
the one-line guard (`plan.break_name is not None` → raise) belongs in 7b or as a
follow-up, and the follow-up should note that a bad script currently raises
`FileNotFoundError`, so a guard's error type should be chosen deliberately.

### Suite re-run

- `uv run pytest tests/test_match.py -q` → 35 passed in 4.23s.
- `uv run pytest --ignore=tests/cluster -q` → 450 passed, 9 skipped in 45.15s.

### Verdict

2 confirmed, 0 rejected. No blocking finding, and neither non-blocking finding blocks:
I tried to make each one wrong behavior today and could not — the warm-up branch
returns the documented shape, and the ignored `break_name` has no caller that could
set it. The reviewer's "no blocking findings" stands.

## Response

**Finding 1 — the warm-up-failure branch ships without a test (confirmed, non-blocking):
fixed.** Added `test_a_shop_that_never_warmed_up_invents_nothing` (commit `a1b8ab7`): it
drives `invent_break` with a check runner that never passes and an agent factory that
fails the test if the breaker is ever played, and pins the full outcome shape — no diff,
no alert, failed validation with no rules, no event, `stopped_by_budget` False, teardown
ran — plus the recording's event sequence (`schema match health`) and the failed health
event. The fix adds a test and changes no behavior, so no failing-first cycle applies.
Evidence: `uv run pytest
tests/test_match.py::test_a_shop_that_never_warmed_up_invents_nothing -q` → 1 passed;
full fast suite → 451 passed, 9 skipped; ruff and pyright clean.

**Finding 2 — `invent_break` silently ignores `plan.break_name` (confirmed, non-blocking):
not fixed here; the reason is written down.** The only caller will be the run engine
(task 7b), whose `cmd_run` validates plan entries before the cluster comes up (ledger
ruling R4) — the invented-vs-played distinction is made at that dispatch layer, and the
guard belongs with the other plan-entry validation there (rejecting `|` in labels and
model names, for one). A guard inside `invent_break` today would be unused code with no
caller (AGENTS.md: build only what the current task needs), and the check's probe showed
the error type matters — a missing script surfaces as `FileNotFoundError`, not
`ValueError` — so the dispatch layer should choose it deliberately. The finding is
carried into the 7b brief; if 7b lands without the guard, it stays open against that
work.