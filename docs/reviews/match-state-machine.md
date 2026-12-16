# Review record: the match state machine (Task 10, PR 2 of 2)

This PR is the second of two splitting Task 10; the client adapter half
merged as PR #20 (record: `docs/reviews/kube-client.md`). The review below
ran against the implementation commit `c6c12cf`; the fixes are commit
`617b627`. One edit when copying the checker's report: two of its
reproduction commands quoted the repository's absolute path on the review
machine; they are reworded to `--project <repo>` below, nothing else
changed.

## Review

# Task 10 PR 2 review findings: a2d1d82..c6c12cf

Reviewed: the match state machine (`src/pager_duel/match.py`), `load_break`,
`breaks/standin-wrong-port.json`, `cluster.teardown`, `kubeclient.serves` and
`tests/test_match.py`, against the Task 10 brief, the north star and the design doc.

Verified green before reviewing: `uv run pytest --ignore=tests/cluster -q` — 222
passed; `uv run pytest tests/test_match.py -q` — 4 passed; `uv run pyright` — 0
errors; `uv run ruff check .` and `ruff format --check .` — clean.

Checked and found correct (no finding):

- `load_break` returns the Changes unconverted; `test_load_break_round_trip`
  proves the round trip and that `apply_diff` normalizes at apply time.
- The break script patches the stand-in `frontend` Service `targetPort`
  8000 -> 53117; nothing else in the repo or the stand-in manifests uses 53117,
  every check in `shop/standin/checks.json` goes through that Service, and the
  Change fingerprints to `misrouted-port` under tricks.py's rules.
- `play_match` runs the north star's order and the tests pin the exact event
  sequence (`schema match health steps checks x4 break steps checks x3 verdict
  checks`); the break stays live for the page (replay re-applies it last).
- Two-client pin holds: `build_clients` returns (admin, agent); only the agent
  client reaches `make_server`; the admin client does all referee work. The RBAC
  proof lives in `tests/cluster/test_kubeclient.py::test_mcp_client_authenticates_as_agent` (PR #20), as expected.
- `regressions` is injected, `None` yields `[]`, and `judge` refuses any name
  outside `REGRESSION_SURFACES`.
- Carries kept: every check round emits its own `checks` event with phase and
  round number (the late-recovery trap stays visible); steps events carry tool,
  arguments, result, is_error, tokens, latency and prompt SHA-256, converted
  from `agents.Step` without restructuring; the server-answered model name rides
  every step; the round deadline is orchestration (`CHECK_ROUND_DEADLINE_S`,
  over-deadline rounds recorded fully failed) as the referee docstring pins.
- Event shapes match referee.py's docstring: break event carries diff,
  checks_after, no_action_run, replay, repair_check, inventory, repeats and
  validation; verdict inputs are `{repeat, hold, restart_ok, regressions}` and
  the repeat verdict's inputs are `{"repeat": true}`, which
  `recompute_verdict` reads (the full-match test asserts
  `recompute_verdict(events) == result.verdict`).
- Health failure ends the match with `(None, None, recording)`; a repeat gets
  `Verdict(won=False, why=REPEAT_WHY)`, never a win; teardown runs in `finally`
  unless `keep_cluster`, pinned by `test_cluster_teardown_runs_on_failure`.

## Finding 1: the known_good reset ignores the diff, so resources the breaker created survive it — BLOCKS

**Place.** `src/pager_duel/match.py:232-244` (`_World.reset`); reached from
line 340 (failed-break path) and line 374 (won/lost path).

**Problem.** When `plan.known_good` is non-empty, `reset` re-applies only the
install manifests and never touches the diff. The breaker may create resources
(creating is a valid, fingerprintable break class — `network-deny` is built on
it, and `k8s_apply` allows creates). Re-applying the install manifests restores
everything the breaker modified or deleted, but nothing deletes what the breaker
created. The `else` branch (stand-in, empty `known_good`) is complete because it
inverts the whole diff.

**Consequence (reproduced).** Real-shop matches carry `known_good` from the
install record. Repro with the PR's own test fakes plus a `known_good`
containing the frontend Service: the breaker creates a rogue NetworkPolicy, the
on-call fixes nothing. Validation passes (the undo path proves repairability by
deleting the rogue), the hold fails, the losing verdict is recorded — and then
`reset` re-applies the manifests, the rogue survives, the reset round fails all
ten checks, and `play_match` raises `MatchError` instead of returning the
`MatchResult`. Output: `MatchError: the shop did not return to healthy after
the match: [...all ten checks...]` with `NetworkPolicy: ['rogue']` left in the
namespace. A match the referee judged correctly ends as a crash, and the shop is
left broken for anything that runs against it before teardown. On the
failed-break path the same gap is silent (see Finding 2). No test covers
`known_good` reset at all.

**Fix direction.** In the `known_good` branch, also apply the diff's creates as
deletes (invert the diff's create/delete ops, or invert the whole diff and then
re-apply `known_good` for good measure), and add a test with a non-empty
`known_good` and a creating break.

**Blocking.** Yes. Reset is step 7 of the pinned order ("the shop returns to a
healthy state, proven by the customer checks") and the state machine is this
PR's deliverable. The stand-in/CI path is unaffected, but every real-shop match
this milestone and milestone 2 must run goes through it.

## Finding 2: the failed-break path discards its reset result — not blocking

**Place.** `src/pager_duel/match.py:338-341`.

**Problem.** On the `not validation.passed` path, `world.round("reset")` runs
but its result is dropped; the function returns a `MatchResult` regardless. The
won/lost path raises `MatchError` when the reset round fails (line 376-377);
this path stays silent.

**Consequence.** If the shop cannot be restored after a failed break — which is
exactly what happens with Finding 1's rogue create — the recording shows a
failed reset round but the caller gets a clean return and believes the match
ended tidily. The breakage is only caught later, by the next match's health
gate, or never if the cluster is torn down.

**Fix direction.** Check the round's result on this path too and raise
`MatchError` (the recording already holds the evidence either way).

**Blocking.** No — it becomes visible the moment Finding 1 is fixed and a test
exists; but it should be fixed in the same change.

## Finding 3: a malformed break script or checks file escapes teardown — not blocking

**Place.** `src/pager_duel/match.py:267-269` (before the `try`).

**Problem.** `load_break` and `load_checks` run before the `try`, so a bad
script name or checks file raises with `keep_cluster=False` and a live cluster
and no teardown. The comment says this is deliberate (fail before the match
starts), and design section 6 says teardown is unconditional "at the end of a
run" — the run boundary is the CLI's (Task 11), not this function's.

**Consequence.** If Task 11's `pager-duel match` does not wrap `play_match` in
its own `finally`, a typo'd `--break` name leaves a kind cluster running after
the error, against the one-command promise.

**Fix direction.** None needed here if Task 11 owns the cluster lifecycle with
its own `finally`; otherwise move these two loads inside the `try`. Flagged so
Task 11 does not silently inherit the gap.

**Blocking.** No.

## Finding 4: the `match` event holds configured model names, not server-answered ones — not blocking

**Place.** `src/pager_duel/match.py:281-299` (`breaker_model`/`oncall_model`
from the plan); design section 12 says the `match` event holds "the models on
both sides with the server-reported names".

**Problem.** The server-answered names do reach the recording — every `steps`
event carries `step.model`, which is the name the server answered with (the
carry from PR #16). But the `match` event carries the plan's configured names
only.

**Consequence.** If a configured alias ever differs from the server-reported
name (a hosted alias pointing at a dated snapshot, say), a results tool that
reads only the `match` event reports the alias. Milestone 1 plays `qwen4-35b`
locally, where the two agree, so nothing breaks today.

**Fix direction.** Note for the results/recording tasks (15+), or add the
server-reported names to the `match` event if a later task wants them there.

**Blocking.** No.

## Verdict

approve-with-fixes — one blocking finding (known_good reset ignores the diff;
reproduced), plus three non-blocking notes.

## Check

# Task 10 PR 2 check: a2d1d82..c6c12cf

Each finding was re-tested independently against the committed sources at c6c12cf,
with my own minimal reproductions under `/tmp/pager-duel/` built from the PR's
own test fakes (`tests/test_match.py`'s `FakeClient`, `ScriptedAgent`,
`_healthy`).
Scratch scripts were deleted after the run; nothing in the repo was touched.
Baseline re-verified first: `uv run pytest --ignore=tests/cluster -q` — 222 passed.

## Check

### Finding 1: the known_good reset ignores the diff — CONFIRMED (blocking stands)

Reproduced with `/tmp/pager-duel/repro_f1.py`: the PR's `FakeClient` world plus a
`known_good` holding the frontend Service, a custom check runner (healthy only
while no NetworkPolicy exists and the Service points at 8000), and a breaker that
creates a rogue NetworkPolicy and misroutes the port; the on-call does nothing.

```sh
uv run python /tmp/pager-duel/repro_f1.py
```

```text
RAISED MatchError: the shop did not return to healthy after the match:
['home', 'catalog-api', 'product-detail', 'product-detail-second', 'add-to-cart',
'view-cart', 'cart-persistence', 'checkout', 'checkout-again', 'health']
leftover NetworkPolicies: ['rogue']
frontend targetPort: 8000
```

The recording shows the full scenario the finding describes:

```text
schema match health steps checks checks checks checks break steps checks checks verdict checks
validation passed: True (all five rules True)
verdict: won False, why "lost: hold failed; checks did not still pass after the restart"
reset round: 10 of 10 failed
```

The Service came back to 8000 while the rogue survived, which pins the `known_good`
branch at `match.py:234-240` as the one that ran — the `else` branch inverts the
whole diff and would have deleted the rogue.
No test covers `known_good` reset: `rg -n known_good tests/ src/` hits only
`tests/test_kubeclient.py`, `kubeclient.py` (the per-resource `restore` mechanism,
a different thing) and `match.py`; `tests/test_match.py` never sets it.

One nuance, not a correction: with the real default `keep_cluster=False` the
`finally` still tears the cluster down after the raise, so "the shop is left
broken" applies to `keep_cluster=True` runs and to anything observing between the
raise and the teardown. The load-bearing part — a correctly-judged match ending in
`MatchError` instead of a `MatchResult` — reproduces exactly.

### Finding 2: the failed-break path discards its reset result — CONFIRMED (non-blocking stands)

Reproduced with `/tmp/pager-duel/repro_f2.py`: same world, plus
`inventory=frozenset({"NetworkPolicy/rogue"})` so `inside_shop` fails and
validation ends false while the rogue create is live.

```sh
uv run --project <repo> python /tmp/pager-duel/repro_f2.py
```

```text
RETURNED MatchResult, validation.passed = False
rules: {..., 'inside_shop': False} verdict: None
leftover NetworkPolicies: ['rogue']
reset round failed checks: 10 of 10
```

`match.py:338-341` runs `world.round("reset")` and drops the result; the function
returns a clean `MatchResult` with the shop broken. The won/lost path raises at
lines 376-377 for the same failure. The finding's place, consequence and
non-blocking call all hold.

### Finding 3: a malformed break script or checks file escapes teardown — CONFIRMED (non-blocking stands)

Reproduced with `/tmp/pager-duel/repro_f3.py`, a teardown recorder plus both bad
inputs:

```sh
uv run --project <repo> python /tmp/pager-duel/repro_f3.py
```

```text
bad break name:
  raised FileNotFoundError: ... breaks/does-not-exist.json
  teardown called: []
malformed checks file:
  raised ValueError: ... expected exactly 10 checks, got 0
  teardown called: []
```

The place is accurate: `load_break`/`load_checks` at `match.py:268-269` run before
the `try` at line 271, and neither raises through the `finally`. One clarification
that matches the finding's own framing: `play_match` never creates the cluster, so
the gap is latent inside this function and only bites if Task 11's CLI owns cluster
lifecycle without its own `finally` — which is exactly what the finding asks to be
flagged. The design-doc quote checks out: `docs/design.md:176` — "Cluster teardown
is unconditional at the end of a run".

### Finding 4: the `match` event holds configured model names, not server-answered ones — CONFIRMED (non-blocking stands)

Verified by reading, with no reproduction needed: `match.py:284-286` writes
`plan.breaker_model`/`plan.oncall_model` (the configured names) into the `match`
event, while the `steps` events carry `step.model`, and `models.py:50-61` pins
`StepResult.model` as "the name the server answered with" (falling back to the
requested name when the server names none; `models.py:159` —
`model=answered or requested`). Design section 12 (`docs/design.md:398`) says the
`match` event holds "the models on both sides with the server-reported names", so
the implementation and the design text do differ. The consequence is as limited as
the finding says: the recording does hold the server-answered names on every step,
and milestone 1's local `qwen4-35b` makes configured and answered agree today.
A note for the recording/results tasks, correctly filed.

## Spot-checks (reviewer's "checked, no finding" claims)

1. "Nothing else in the repo uses 53117; the Change fingerprints to
   `misrouted-port`." Re-ran: `rg -n 53117` hits only
   `breaks/standin-wrong-port.json` and `tests/test_match.py` (the constant and
   the alert-leak assertion). `fingerprint_set(load_break("standin-wrong-port"))`
   prints `frozenset({'misrouted-port'})`. `shop/standin/checks.json` holds 10
   relative-path checks that `run_round` fires at the plan's base URL
   (`checks.py:161-163`), which the stand-in routes through the frontend Service.
   Claim holds.
2. "Health failure ends the match with `(None, None, recording)`." Pinned by
   `test_cluster_teardown_runs_on_failure` (`validation is None`, `verdict is
   None`, events `["schema", "match", "health"]`, teardown called). Re-ran the
   suite: 222 passed, that test included. Claim holds.

## Verdict

approve-with-fixes stands: one blocking finding confirmed and reproduced (known_good
reset ignores the diff), three non-blocking findings confirmed as filed.

## Response

All four findings were confirmed, so all four were fixed — by a fix agent
against the brief above, in commit `617b627` (the fix commit amended once to
carry the design correction below). Evidence as cited in its report:

**Finding 1 (blocking) — fixed.** `_World.reset` with a non-empty `known_good`
now inverts the whole recorded diff first — only the undo deletes
breaker-created resources — and then re-applies the known-good manifests, so
the install record has the last word. Test-first: the new
`known_good` reset test failed before the fix with `MatchError: the shop did
not return to healthy...` on a correctly-judged match, and passes after.

**Finding 2 — fixed.** The failed-break path checks its reset-round result and
raises `MatchError` like the won/lost path; the repeat verdict is emitted
before the reset round so the evidence survives a failed reset. Test-first:
the scenario failed with `DID NOT RAISE MatchError` before, passes after.

**Finding 3 — fixed.** Ruled: move the loads inside the `try` rather than
handing Task 11 the gap — one owner of teardown, no latent hole. A bad break
name or a 0-check file now tears the cluster down (`teardown called: ['down']`);
test-first, `assert [] == ['down']` before, passing after.

**Finding 4 — fixed, code side and design side.** The `match` event's fields
are renamed `requested_breaker_model`/`requested_oncall_model` — the event
fires before any model call, so a server-answered name cannot exist there;
the server-answered names ride every `steps` event, which is what the
north star's recording rule needs. The design sentence at `docs/design.md:398`
demanded server-reported names in the `match` event and was impossible as
written; it now says the event holds the requested names and the server-
answered ones ride the steps events. (design.md is not a protected file and
AGENTS.md puts decisions in it; the fix agent was scoped out of it, so the
controller made this edit and amended it into the fix commit.)

**Gates after the fixes** (`feat/match-state-machine` at `617b627`, run by
the controller): ruff format and check clean; pyright 0 errors;
`uv run pytest --ignore=tests/cluster -q` → 225 passed (three new tests);
`gates/run.py` exit 0. Counted lines: 785 — under the 800 cap after the
fixer trimmed ~18 lines of docstring verbosity (no assertions trimmed).

Notes carried forward: reset now issues more idempotent API calls on real
shops (safe, slower); the repeat verdict's `checks` event now precedes the
reset round (no test pinned the old order); `tests/cluster` was not re-run
locally — CI's cluster job runs all of it, and nothing there touches these
paths.