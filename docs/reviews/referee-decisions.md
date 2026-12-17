# Review record: the referee decisions

Range: `feat/referee-decisions`, base `cf79c99`, head `612aa28` — commit
`231e749` (the owner's three validation decisions, issue #37, plus the
milestone-file decision, #38) and commit `612aa28` (the fixes this loop's
findings asked for).

Requirements: the brief at `.superpowers/sdd/m3/issue-37-brief.md` — the
owner's decisions verbatim from the #37 thread, the owner's #38 wording,
and the controller rulings that bind the implementation. The north star is
`docs/north-star.md`.

The review loop ran per AGENTS.md: one fresh reviewer subagent, then one
fresh checker subagent, one after the other, neither seeing the other's
work before it was written. Their reports are copied verbatim below; the
response is the controller's.

## Review

Reviewed against `.superpowers/sdd/m3/issue-37-brief.md` (owner decisions, controller
rulings 1-7, constraints) and `docs/north-star.md`. Read the full diff package, the
current source, and ran the checks.

## What was verified

- **Decision 1 (when a break counts).** `validate_break` now computes `checks_fail`
  and `no_self_heal` both from `no_action_run.failed`
  (`src/pager_duel/referee.py`, rules dict); `checks_after` loses the parameter, is
  still measured and recorded in the break event, and the referee module docstring
  says it is recorded but not consumed. Pinned by
  `test_rules_one_and_two_read_the_last_no_action_round` (tests/test_referee.py) and
  the late-manifesting match test (tests/test_match.py,
  `test_a_break_that_fails_only_at_the_end_of_the_window_validates`).
- **Alert decision.** `alert = _alert(no_action)` at the page; the break event carries
  `alert` only when validation passed (`src/pager_duel/match.py` break-event block),
  matching ruling 3 and its rationale (rejected breaks page nobody). Pinned by
  `test_the_page_alert_comes_from_the_no_action_round_and_rides_the_break`, including
  that the on-call steps event and the break event hold the same text and that
  nothing from the immediate round leaks into it.
- **Decision 2 (replay sharing).** `manifested_round` takes `share_with`; a failing
  round ends the window only when it intersects the set, window expiry returns the
  last round, every round is still emitted. The rule is
  `bool(set(replay.failed) & set(no_action_run.failed))` renamed
  `replay_shares_failure`, exactly as ruling 2 states. Pinned by the polling-past-a-
  disjoint-round test, the never-shares test (last round rides the break event, no
  alert key), and `test_rule_three_passes_on_one_shared_check_and_fails_when_disjoint`.
  Paging still happens only after replay and validation, as the decision requires.
- **Decision 3 (heal budget and failed reset).** `heal_s` default 600.0 with the
  owner's comment; rule 4 unchanged; both reset paths record the settled round, keep
  the reached result and return instead of raising. `MatchError` had no other raise
  site (grepped the whole repo): class deleted, `cli.py` catch arm trimmed to
  `(OSError, ValueError)`. Pinned on both paths by
  `test_a_failed_reset_is_recorded_and_the_result_kept` and
  `test_a_won_match_whose_reset_fails_keeps_its_verdict`.
- **Fixture semantics.** Every referee fixture input was read against its new
  expected file. `heals-by-itself` correctly flips `checks_fail` to false (failing
  immediately, healed by the window's end — the exact case decision 1 reclassifies);
  `replay-different` correctly flips to `passed: true` (shares `checkout` with the
  no-action round though the sets differ — the exact case decision 2 reclassifies);
  all others only rename the rule key.
- **Docs.** `docs/design.md` section 8 now states the shared evidence for rules 1-2,
  the sharing replay rule, the ten-minute heal, the alert riding the break, and the
  record-and-keep reset — all matching the code. The frozen-referee lines in
  `docs/plans/m2.md` and `docs/plans/m3.md` are updated to say the owner approved the
  #37 changes in this PR; the #38 milestone-file wording landed in m2 step 2 and m3
  step 5; the m2 ruling note keeps its (consistent) historical wording. Recordings,
  gates and everything else the brief said must stay are untouched (diff stat confirms).
- **Ruling 7 coverage.** All seven required tests exist and fail-before-code is
  plausible per their assertions (old code returns the first failing replay round,
  validates rule 1 off `checks_after`, and raises `MatchError`).
- **Checks run (this review):** `uv run pytest --ignore=tests/cluster -q` → 365 passed,
  9 skipped. `uv run ruff check .` → All checks passed. `uv run pyright` → 0 errors.
  `uv run python gates/run.py` → exit 0.

## Findings

No blocking findings. Three non-blocking notes:

1. **`src/pager_duel/cli.py` `cmd_replay_break` (~lines 421-460) still encodes the
   removed rule.** It compares the replay's failed set to the recording's
   `checks_after.failed` with set equality and exits 1 with "the break does not
   replay" otherwise. After this PR the referee accepts a break whose replay shares
   one check but differs in set, so this command (the m1 plan says validation and
   milestone runs use it) can now contradict the referee on exactly the breaks
   decision 2 admits. Not in the brief's scope list and the owner froze everything
   else, so this is for the controller to schedule, not a merge blocker.
   **Does not block.**
2. **Stale `replay_same_failure` key in two synthetic recordings.**
   `tests/test_cli.py:222` and `tests/test_match.py:926` (`_write_recording`) still
   build rule dicts with the old key name. Harmless — the rules dict is never read
   on those paths (fingerprints come from the diff, and the recording gate only
   requires the diff) — but the PR renamed the key everywhere else, so these are the
   two leftovers of the dead name. **Does not block.**
3. **Replay window can now poll its full 20 minutes with no possible outcome.**
   When the no-action round is healthy (a break that healed itself), `share_with` is
   empty, so no replay round can ever end the loop early and production matches pay
   the full `no_action_s` window even once a failing round is on record — the old
   code stopped at the first failing round. The behaviour matches ruling 2's letter
   and produces an honest replay record, so it is spec-conformant, but it is a
   wall-clock cost on every self-healing break that no requirement mentions; also
   the docstring's first line of `manifested_round` ("Rounds until one fails or the
   window runs out") no longer describes the shared-set case in one line, though the
   paragraph below it does. **Does not block.**

## Verdict

Every owner decision lands exactly as stated, the tests pin the new behaviour on
both the referee and the match level, the doc edits match the code, and nothing the
brief protected was changed. **Nothing blocks the merge.**

## Check

Checker: fresh subagent, 2026-12-16. Read `.superpowers/sdd/m3/issue-37-review.md`,
`.superpowers/sdd/m3/review-37-package.txt`, `docs/north-star.md` and
`.superpowers/sdd/m3/issue-37-brief.md`. Reproduced each finding against the code at
HEAD (231e749) with scratch scripts in a throwaway `/tmp` directory (deleted after)
and the repo's own tests. No repo file was edited.

Baseline before checking: `uv run pytest tests/test_referee.py tests/test_match.py tests/test_cli.py -q`
→ `71 passed in 4.34s`.

## Finding 1 — `cmd_replay_break` still encodes the removed rule

**Verdict: CONFIRMED (non-blocking, as filed).**

Evidence:

- Read `src/pager_duel/cli.py:422-458` (`cmd_replay_break`): it takes
  `expected = set(breaks[-1]["checks_after"]["failed"])` (the immediate round — a
  field validation no longer reads) and compares with set equality:
  `if set(replayed.failed) == expected: ... return 0` else
  `"the replay failed a different set: the break does not replay"` and `return 1`.
  The referee's rule 3 is now `bool(set(replay.failed) & set(no_action_run.failed))`
  (`src/pager_duel/referee.py`), a one-check intersection against the no-action round.
- Reproduced the contradiction with a scratch script calling the real `validate_break`
  on the exact case decision 2 admits — no-action fails `{checkout}`, replay fails
  `{checkout, cart}` — and applying `cmd_replay_break`'s comparison to the same data:

  ```text
  referee validation.passed: True | rule 3: True
  cmd_replay_break expected set: ['checkout'] replay set: ['cart', 'checkout']
  cmd_replay_break outcome: does not replay (exit 1)
  ```

  The referee accepts the break; the command rejects it. The behavior described exists.
- The finding's scope claim holds: `docs/plans/m1.md:209` describes
  `pager-duel replay-break <recording>` as "validation and milestone runs use it",
  and `docs/plans/m3.md:190` keeps it in the `run --plan` command set, so the
  contradiction is reachable from documented workflows.
- Not runnable end-to-end here (it needs a live stand-in cluster), but the comparison
  is two lines and was exercised directly against the real referee function.

## Finding 2 — stale `replay_same_failure` key in two synthetic recordings

**Verdict: CONFIRMED (non-blocking, as filed).**

Evidence:

- `rg -n "replay_same_failure"` over the repo (excluding recordings and the review
  package) returns exactly the two cited sites:
  - `tests/test_match.py:926` — inside `_write_recording`, the hand-built rules dict
    still carries `"replay_same_failure": passed`.
  - `tests/test_cli.py:222` — the hand-written break event in
    `test_the_breaker_agent_gets_the_seeded_fingerprints_and_the_plan_limits` still
    carries `"replay_same_failure": True`.
- The "harmless" claim also holds. The only reader of a recording's validation in
  `src/` is `seen_fingerprints` (`src/pager_duel/match.py:108-133`), which reads only
  `validation.get("passed")` and fingerprints the `diff`; nothing reads the rules
  dict's keys. `gates/checks/recording_schema.py` contains no mention of `rules`
  (grep returns only an unrelated AGENTS.md comment at line 28), so the recording
  gate does not pin the key either. The tests using these helpers pass (baseline run
  above: 71 passed).
- The finding's premise is right that the key was renamed everywhere else: all eleven
  `tests/fixtures/referee/*.expected.json` files carry `replay_shares_failure`, and
  `referee.py`/`test_referee.py`/`test_match.py` assertions use the new name. These
  two are the leftovers of the dead name, as stated.

## Finding 3 — replay window polls its full 20 minutes with no possible outcome when the no-action round is healthy

**Verdict: CONFIRMED (non-blocking, as filed).**

Evidence, from the code and a simulated-clock run of the real `manifested_round`:

- `src/pager_duel/match.py:434-436`: the replay is called with
  `share_with=frozenset(no_action.failed)`. When the no-action round is healthy (the
  self-healing case decision 1 reclassifies), that is an empty set.
- `src/pager_duel/match.py:300`: `if result.failed and (share_with is None or bool(set(result.failed) & share_with)): return result`
  — with a non-None empty `share_with`, the intersection is always empty, so no
  failing round can ever end the loop early; only the deadline check at :302 exits.
  The window passed in is `plan.no_action_s`, default 1200.0 (match.py:75).
- The old code (diff package, match.py hunk) returned at `if result.failed or ...` —
  the first failing round ended the window. So the described regression in
  wall-clock behavior is real: failing rounds are now recorded but ignored for the
  exit decision whenever the no-action round was healthy.
- Reachability: the replay runs before validation (match.py:434, validation at :439),
  so it executes even for a break that will be rejected. And with an empty
  `no_action.failed`, rule 3 (`bool(set(replay.failed) & set())`) is always False —
  the full window can never turn into a pass, exactly the "no possible outcome" the
  finding describes.
- Reproduced without waiting 20 minutes: a scratch script ran the real
  `_World.manifested_round` with a runner whose every round fails five checks, a
  simulated clock advancing 5 s per round, and the production window `plan.no_action_s`
  = 1200.0 s:

  ```text
  empty share_with: rounds=240 simulated_wall_clock_s=1200 last_round_failed=['c0', 'c1', 'c2', 'c3', 'c4']
  share_with=None:  rounds=1 simulated_wall_clock_s=5 returned_on_first_failing_round=True
  ```

  With the empty set (the self-healing case) the loop polls the full simulated 1200 s
  and returns the last failing round; with no sharing requirement it stops at the
  first failing round. The cost is real.
- The docstring claim checks out too: `src/pager_duel/match.py:281` still opens with
  "Rounds until one fails or the window runs out", which no longer describes the
  sharing case in one line (a failing round that shares nothing does not end the
  window); the paragraph at :290-292 does describe it.
- Spec-conformance also as filed: ruling 2's letter ("keeps checking until a round
  shares a check or the window runs out") and decision 2's wording support the
  behavior; no requirement addresses the cost on self-healing breaks.

## Observation (out of scope, not a finding)

The frozen historical recordings under `recordings/m1/` and `recordings/m2/` also
carry the old `replay_same_failure` key in their break events; that is expected,
since the brief forbids rewriting them and the recording gate does not check rule
keys.

No other observations.

## Response

No blocking findings, so nothing forced a change. All three confirmed
findings are answered here; two took code, one took a ruling.

**Finding 1 — `cmd_replay_break` still encoded the removed rule: fixed,
commit `612aa28`.** The contradiction this PR introduced (the referee
accepts a sharing replay the diagnostic rejects) had to be fixed in the
PR that raised it: the command is reachable from the documented workflows
(`docs/plans/m1.md:209`, `docs/plans/m3.md:190`), and leaving it saying
"the break does not replay" for a break the referee validates would put
two answers side by side. The sharing test is now one pure helper,
`referee.shares_a_failure`, consumed by both the referee's rule 3 and the
diagnostic, which reads the recorded `no_action_run` instead of
`checks_after`. The test-first evidence:
`tests/test_referee.py::test_shares_a_failure_is_one_common_check_or_none`
failed before the helper existed with
`ImportError: cannot import name 'shares_a_failure' from 'pager_duel.referee'`
and passes after; the diagnostic itself needs a live shop, so its
comparison is pinned through the shared helper, the same function the
referee uses.

**Finding 2 — stale `replay_same_failure` in two synthetic recordings:
no change, on purpose.** The two hand-built rule dicts in the tests
(`tests/test_match.py` `_write_recording`, `tests/test_cli.py:222`)
simulate recordings that already exist on disk — like the frozen files
under `recordings/`, which the brief forbids rewriting and which legitimately
carry the key they were recorded with. The only reader of a recording's
rules (`seen_fingerprints`) reads `validation.passed` alone, and the
recording gate does not check rule keys, so keeping the old name in the
simulated history is what proves the reader is independent of the key
name. Renaming them would erase that proof for no gain.

**Finding 3 — the replay window can poll its full 20 minutes with no
possible outcome: ruling, plus the stale docstring fixed in `612aa28`.**
The cost is real and the checker reproduced it, but it changes no result:
when the no-action round is healthy, rules 1 and 2 already fail and
validation cannot pass whatever the replay measures, so the extra window
is wall clock, not verdict — bounded by the 20-minute window itself and
inside the per-attempt `timeout 7200` budget the milestone 2 replay runs
under. The letter of the owner's decision 2 ("keep checking until a round
shares a check or the window runs out") is what the code does, and the
round-by-round record of that window is honest evidence of why the break
was rejected. Short-circuiting it would be behavior the owner did not ask
for; if the cost ever bites a real attempt, the recordings will show it
and the fix can be made with data. The misleading first line of
`manifested_round`'s docstring, which described only the no-sharing case,
is corrected to describe both exits.

One item from the implementer's report that no finding covered:
`tests/cluster/test_match.py:143` asserts the recorded replay and
`checks_after` fail the same checks. Cluster tests need Docker and were
not run by anyone in this loop. The assertion still holds by reasoning:
on the deterministic stand-in shop the break fails the same checks in
every round, so the sharing replay ends at the first round with the same
set. If a future cluster run disagrees, that test is the place to look.

Final chain at `612aa28`: `uv run ruff format .` (107 files unchanged),
`uv run ruff check .` (All checks passed), `uv run pyright` (0 errors, 0
warnings), `uv run pytest --ignore=tests/cluster -q` (366 passed, 9
skipped, exit 0), `uv run python gates/run.py` (exit 0).
