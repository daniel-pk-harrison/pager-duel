# Review record — the check runner (feat/check-runner, 498a061..4fbc4f3 + fix)

Two fresh subagents, one after the other: a reviewer read the diff against the
north star, the task brief and the design; a checker then tested each finding
and reproduced what it could. Neither saw the implementer's reasoning.

## Review

No blocking findings. The reviewer verified the pinned interface
(`load_checks(path) -> tuple[Check, ...]` rejecting any count other than ten;
`run_round(base_url, checks) -> RoundResult` with exactly passed/failed/
observed; `hold_passed(base_url, checks, rounds=3, gap_s=15.0) -> bool`; the
only interface addition is a keyword-only `sleep` parameter defaulting to
`time.sleep`, additive and leaving the pinned call form unbroken), hold
semantics (round 1 at once, gap only between rounds, first failing round ends
the hold with no trailing wait — matching design §7's 0.35³ ≈ 0.042 < 5%
arithmetic), fresh connections with a timeout on every call, and the
integration test's fault mechanism (`kubectl set env` + `rollout status`
before any check runs, a fresh port-forward after the rollout, exactly
checkout/checkout-again failing, reset in a `finally`).

Runs: unit 8 passed in 5.15s; `timeout 900 uv run pytest tests/cluster -v` →
4 passed in 48.30s with no leftover cluster or image; fast suite 143; ruff,
pyright (0 errors) and gates clean. The fixture move from test_cluster.py to
tests/cluster/conftest.py is verbatim (same names, same skip logic, teardown
in `finally`, only the reserved `pager-duel-test` name ever deleted), scope
module → session as intended, and Task 3's tests pass unchanged in the shared
run. The plan ticks (4fbc4f3) match what exists; no tick is ahead of the
build. The localhost fake binds 127.0.0.1:0 (kernel ephemeral range), so port
9932 is never at risk. CI budget: the cluster job now runs both files in one
invocation — warm 48s, cold estimate 5–6 minutes against the 10-minute cap;
it fits with less headroom than before.

### Findings, all non-blocking, most severe first

**1. Per-socket-operation timeouts, not per-check deadlines** —
`src/pager_duel/checks.py` `_run_check`. A socket timeout fires per blocking
operation, so a server that trickles bytes slower than 10 s per read can
stretch one check far past 10 s, and `hold_passed` has no total deadline. The
brief only demands a timeout on every call, which is met, and the real target
is the stand-in, so this is a robustness note for Task 6's referee.

**2. The fault test's wait accepts the first reachable round as-is** —
`tests/cluster/test_checks.py` `_wait_for_round(clean=False)`: a round with a
transient non-connection failure is returned immediately and the exact-set
assertion then fails with no retry. Low real risk (the readiness gate makes a
backend-unreachable window implausible; the backend is never restarted), but
if this test ever flakes in CI, this is where to look — the retry should be
"reachable AND the failure set is exactly the checkout pair, or timeout".

**3. `_free_port` is a TOCTOU pattern** — bind port 0, close, then hand the
number to `kubectl port-forward`; a lost race surfaces as an opaque
90/120-second timeout. Copied from Task 3's existing test; the pattern
predates this PR, and widening the blast radius to one more test is a mild
negative.

**4. Duplicate check names would silently collapse** — `load_checks` validates
the count but not name uniqueness; two checks sharing a name would overwrite
each other in `observed` and appear twice in `passed`/`failed`. The pinned
checks.json has ten unique names, so this only matters if the data changes.

**5. `hold_passed(rounds=0)` returns True without running a check** — vacuous
pass on a degenerate argument. The default is 3 and Tasks 6/10 call with the
pinned form; noted so the referee code that adopts it doesn't pass a computed
zero.

## Check

All five findings CONFIRMED as reported — each accurately described and
correctly rated non-blocking; nothing in the PR is shown to be broken.

- **Finding 1:** `timeout=REQUEST_TIMEOUT_S` is stored by `http.client` and
  applied via `socket.create_connection` — per blocking operation, not per
  call (stdlib source inspected). Experiment: a localhost fake trickling 20
  body bytes 1 s apart with the timeout monkeypatched to 2.0 s completed one
  check in 19.0 s with no timeout fired. `hold_passed` contains no
  deadline/total (checked via `inspect`). The brief's requirement is met
  anyway: every check runs on a fresh connection built with the timeout.
- **Finding 2:** verified by code reading of `tests/cluster/test_checks.py:92-107`
  — line 102 defines "reachable" solely as *no observed failure is a
  connection error*, and line 103 returns the first such round when
  `clean=False`; a one-off 503 on another route (observed text "status 503,
  expected 200", not a connection error) ends the wait and the line-126
  exact-set assertion then fails with no retry.
- **Finding 3:** the pattern is present in both test files and predates the PR
  (`git show 498a061:tests/cluster/test_cluster.py` contains it); this PR's
  diff to test_cluster.py only moves fixtures. A lost race surfaces as the
  wait deadline's "never became ready" timeout.
- **Finding 4:** experiment — a temp copy of checks.json with entry 3 renamed
  to entry 0's name loaded fine (10 checks, duplicates present); `run_round`
  against a dead port then reported 10 failed but only 9 unique names and 9
  observed keys — the duplicate collapsed exactly as claimed. The pinned file
  has 10 of 10 unique names, so the gap is latent.
- **Finding 5:** experiment — `hold_passed(..., rounds=0)` against a dead port
  with `run_round` wrapped in a call counter returned `True` with 0 calls in
  0.0001 s (`range(0)` never iterates).

Sanity: `uv run pytest tests/test_checks.py -v` → 8 passed in 5.15s, matching
the reviewer's run. No cluster tests were needed; no repo file or git state
was changed; scratch deleted by full path.

## Response

**Finding 1 — not fixed here; written down.** The brief's requirement ("a
timeout on every call") is met and proven; the dribble case is a design
improvement (a per-check total deadline) that belongs with the referee work
in Tasks 6/10, where match-time budgets exist, not as a speculative change to
a runner whose real target never trickles bytes. Recorded in the ledger as a
Task 6 consideration.

**Finding 2 — fixed** (commit `fix(checks): reject duplicate names and
zero-round holds`). `_wait_for_round(clean=False)` now requires the pinned
fault's exact signature — reachable AND `result.failed == CHECKOUT_NAMES` —
or times out, so a transient blip on any other check cannot end the wait and
fail the assertion downstream. The transient failure mode cannot be provoked
deterministically, so there is no test that fails before this fix; the whole
cluster suite re-ran green after it (4 passed in 49.50s).

**Finding 3 — not fixed; written down.** The race is inherent to the
port-forward test pattern, predates this PR, and a lost race surfaces as an
observable wait timeout rather than wrong behavior. Deduplicating `_free_port`
into the shared conftest is worth doing when a third consumer appears, not as
review-fix churn on two files at once.

**Finding 4 — fixed**, test-first: `test_load_checks_rejects_duplicate_names`
(duplicate a name in a temp copy of checks.json) failed before the fix with
DID NOT RAISE — the checker's experiment showed the silent collapse — and
passes after; `load_checks` now raises `ValueError` naming the duplicates.

**Finding 5 — fixed**, test-first: `test_hold_rejects_a_zero_round_count`
failed before the fix with DID NOT RAISE (the checker measured the vacuous
`True` with zero checks run) and passes after; `hold_passed` raises
`ValueError` when `rounds < 1`.

After the fixes: fast suite 145 passed; cluster suite 4 passed in 49.50s with
`kind get clusters` showing nothing left; `ruff format --check` 36 files
formatted; `ruff check` clean; `pyright` 0 errors; `gates/run.py` exit 0.