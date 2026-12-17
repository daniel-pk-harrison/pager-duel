# Review record: replay-accepted-break

The diff: `play_replayed_match` — the on-call side of an accepted free break — and its
tests (issue #42, the second half of the run engine). Base `cd92092`; commits `070fd65`
(the engine) and `bca7e2e` (the review fixes below). Review and check ran as two fresh
reviews in sequence; the response is the author's.
## Review

Diff reviewed: `src/pager_duel/match.py` (+61) and `tests/test_match.py` (+175/-1),
the addition of `play_replayed_match` and four replay tests.
Evidence run: `uv run pytest tests/test_match.py -q` → 40 passed in 4.27s;
`uv run pytest --ignore=tests/cluster -q` → 455 passed, 9 skipped in 45.13s.
One probe was run in /tmp and deleted (named in finding 1).

### 1. The replay test's apply assertion is vacuous — the test passes even if the break is never applied (BLOCKING)

**Place.** `tests/test_match.py`, `test_a_replayed_match_applies_the_accepted_break_and_pages_with_its_alert`, line 1336: `assert "Service/frontend" in client.applied, "the accepted diff was applied to the healthy shop"`.

**Problem.** The on-call fake in the same test applies its own fix through the same `RecordingClient` (`ScriptedAgent(lambda: apply_diff(client, NS, invert_diff(changes)))`, line 1318), and the reset in `_page_and_judge` applies the inverted diff a third time. `client.applied` therefore contains `"Service/frontend"` whether or not `play_replayed_match` ever applied the invention's diff. A membership check cannot tell one apply from three.

**What goes wrong.** Verified with a probe (scratch script under /tmp, deleted after the run): the test's replay was re-run with the referee's `apply_diff` call skipped (first call no-op, later calls real) and every assertion the test makes re-checked — all of them passed, including the event sequence, the break-event copy, the alert, the won verdict and the `"Service/frontend" in client.applied` assertion. A positive control showed the real run records three applies and the skip-run records two, so even a count would not have been checked. The consequence: the one behavior this pull request exists for — the accepted diff being applied to the fresh shop — is untested. A future regression that deletes `apply_diff(world.admin, plan.namespace, invention.diff)` from `play_replayed_match` (src/pager_duel/match.py line 747) keeps the whole suite green while every replayed match pages the on-call against a healthy shop and records a won match for an outage that was never applied. The repo's rule is "write a test that fails, then the code that makes it pass"; this test cannot fail for the behavior it names.

**Blocks.** Yes. The fix is small and belongs in the test: make the assertion see the break, not the fix — for example record the shop state inside `oncall_only` at page time (the frontend Service's `targetPort` must already be the broken 53117 when the on-call is paged), or assert on the recorded apply order/content rather than membership. The implementation itself is correct: the control run shows the referee's apply lands on the client.

### 2. The replayed match never confirms the break is live before it pages and judges (not blocking, per the brief — but a decision to record)

**Place.** `src/pager_duel/match.py`, `play_replayed_match` lines 745–760: `apply_diff` is followed immediately by the break-event copy and `_page_and_judge`; the first measurement of the replayed shop is the hold round, which runs only after the on-call agent finishes.

**Problem.** In `play_match`, validation's `manifested_round` (lines 476–478) confirms a failing round exists before the page — `validate_break` accepts a break whose failure showed up anywhere inside the `no_action_s` window (default 1200 s), and its own docstring says "a break can take minutes to show itself". The replay applies the same diff to a fresh cluster and pages at once. If the break takes longer to manifest than the on-call run plus the hold window (`hold_rounds` × `hold_gap_s`, 3 × 15 s by default), the hold and post-restart rounds all see a healthy shop.

**What goes wrong.** The referee records a won match for an on-call that never faced the outage — the exact failure mode the north star names ("a reader can find a match the referee judged wrongly"), and it would sit in the results table. The window is narrow (the break must manifest later than the whole on-call run), and the task brief mandates this shape ("no re-validation … exactly play_match steps 5–7"), so this is not charged against the diff. But the brief's "no re-validation" is about the referee's five rules; recording one round after the apply, or waiting for a failing round before the page, would not be re-validation and would close the hole.

**Blocks.** No. The controller should either record the decision and its reason (design doc or PR) or open a follow-up issue; today neither exists.

### 3. The refusal test's docstring claims a case it does not exercise (not blocking)

**Place.** `tests/test_match.py`, `test_a_replayed_match_refuses_an_invention_that_was_never_accepted`, docstring line 1391: "A rejected or budget-stopped invention pages nobody".

**Problem.** The test builds only a rejected invention (a breaker that changes nothing). The budget-stopped invention — the other case the docstring names, and the one the run engine will actually meet first — is never passed to `play_replayed_match` here.

**What goes wrong.** A reader taking the docstring at its word believes both shapes are pinned by this test. The guard does cover both (a budget stop carries `_unvalidated()`, so `validation.passed` is False and the same branch refuses it — read from `invent_break` lines 682–691 and the guard at line 731), so no behavior is untested-in-principle, but the test does not demonstrate it.

**Blocks.** No. Either trim the docstring to "rejected" or add the budget-stopped case to the test.

### 4. The warm-up-failure path of the replay is untested (not blocking)

**Place.** `src/pager_duel/match.py`, `play_replayed_match` lines 741–743: a warm-up that never passes returns `MatchResult(None, None, recording)`.

**Problem.** The brief pins this behavior ("A warm-up that never passes returns MatchResult(None, None, recording) as today"), and it is tested for `play_match` and `invent_break` (tests/test_match.py line 1451), but no replay test drives it. The path is a three-line copy of tested code using the same `_healthy_start` helper, so the risk is low.

**What goes wrong.** If the replay's warm-up-failure return ever drifts (for example starts emitting the break copy before the health check), nothing fails. The run engine (task 7b) distinguishes "no match" from "match played" by this shape, so the drift would surface there.

**Blocks.** No. A one-test addition mirroring `test_a_shop_that_never_warmed_up_invents_nothing` would close it; 7b's tests may cover it instead, and the controller can decide.

### Checked, no finding

- **The guard is airtight for every `Invention` `invent_break` can produce.** Failed validation (including a repeat — `validate_break` returns `passed = all(rules) and not repeats`), budget stop and warm-up failure all carry `validation.passed is False` and `event is None`; the guard at match.py line 731 refuses all of them, and the refusal test shows removing the guard would raise `TypeError`, not the expected `ValueError`, so the test pins it. The `alert is None` clause is unreachable defensive code from the real producer (a passed validation always carries an alert); the error message is honest for every reachable state. The refusal happens inside the `try`, so the cluster still comes down — tested (`down == ["down"]`).
- **The break-event copy honors the contract.** `world.emit(dict(invention.event))` re-emits the invention's event verbatim (fresh `ts`, which `emit` adds), with no re-measurement: the test's exact event sequence (`schema match health break steps checks checks checks verdict checks`) proves no validation rounds re-ran, and the JSON-normalized equality check proves the diff, rounds, inventory, `repeats`, validation and alert all ride the copy. The copy carries `validation.passed`/`rules`, so `gates/checks/recording_validation.py` (issue #49's gate) and `recording_schema.py` (well-formed Change diffs, verdict recompute) both accept a replayed recording.
- **No aliasing hazard across replays.** `apply_diff`, `invert_diff` and the reset build new structures; nothing mutates `invention.diff` or `invention.event`, so one `Invention` can be replayed for several on-call models.
- **Warm-up and teardown match `play_match`.** Same `_healthy_start`, same `MatchResult(None, None, recording)` shape, teardown in `finally` with the injected-`teardown` seam, matching `invent_break`.
- **The label deviation from the brief is sound.** The brief's signature had a `break_label` parameter; the implementation derives the label from `invention.event["break"]` instead (match.py line 735), so the match event and the break copy can never disagree. `test_a_replayed_match_takes_its_label_from_the_invention` pins it. Task 7b must know the parameter does not exist.
- **Nothing private in the diff.** No home paths, machine names or key material; the test constants are repo-relative.
- **Size.** 236 changed lines, under the 400-line guideline.
- **Both suites green** at the reviewed commit, outputs quoted at the top.

## Check

Each finding from `.superpowers/sdd/m3/replay-review.md` tested against the code at
070fd65 and ruled. Environment: `uv run pytest tests/test_match.py -q` → 40 passed in 4.29s
at the reviewed head, so the suite the reviewer quoted is reproducible here. One probe was
written under /tmp and deleted by full path after the run (named in finding 1).

### 1. The replay test's apply assertion is vacuous — CONFIRMED (BLOCKING)

**Finding restated.** `test_a_replayed_match_applies_the_accepted_break_and_pages_with_its_alert`
passes every assertion even when `play_replayed_match` never applies the invention's diff,
because the on-call fake and the reset both record `"Service/frontend"` on the same
`RecordingClient`.

**Evidence.** Probe script `/tmp/pager-duel/probe_finding1.py` (deleted) replicated the test's
body verbatim, ran it twice on fresh tmp dirs — once as written, once with
`match.apply_diff` patched so the first call (the referee's `apply_diff(world.admin, ...)` at
src/pager_duel/match.py line 747) is a no-op and all later calls are real — and re-checked
every assertion the test makes in both runs. Output:

```text
control (test as written): {'applies': 3, 'apply_diff_calls': 0, 'verdict': 'won: hold passed, fix survived restart, no regressions'}
skip-referee-apply (finding 1 probe): {'applies': 2, 'apply_diff_calls': 2, 'verdict': 'won: hold passed, fix survived restart, no regressions'}
ALL ASSERTIONS PASSED IN BOTH RUNS
```

Every assertion passed in the skip run: the validation verdict, `verdict.won`, the exact event
sequence, the break-event copy equality, the alert, `down == ["down"]`, and
`"Service/frontend" in client.applied`. The positive control matches the reviewer's numbers:
the real run records 3 applies on the client (referee at match.py:747, the on-call fake's fix,
the reset undo at match.py:348), the skip run records 2, and no assertion sees the difference
because the check is membership, not order or count. The mechanism is exactly as described:
the on-call fake applies through the same `RecordingClient` (tests/test_match.py line 1318) and
`_page_and_judge`'s reset applies the inverted diff a third time, so `client.applied` contains
`"Service/frontend"` whether or not line 747 ran.

**Ruling.** CONFIRMED, blocking as reported. The test cannot fail for the behavior its name
claims, and a regression deleting the referee's apply at match.py:747 keeps the suite green.
The reviewer's suggested fix direction (see the world state at page time, or assert on apply
order/content) is sound; the implementation itself is correct — the control run shows the
referee's apply lands on the client.

### 2. The replay never confirms the break is live before paging — CONFIRMED (not blocking, as reported)

**Finding restated.** `play_replayed_match` applies the diff and pages immediately; unlike
`play_match`, no round confirms the break manifested before the on-call is paged, so a
slow-manifesting break could be judged against a healthy shop.

**Evidence.** Read at head 070fd65:

- `play_replayed_match` (src/pager_duel/match.py lines 745–760): `apply_diff` at line 747,
  `world.emit(dict(invention.event))` at line 748, then straight into `_page_and_judge`.
  The first measurement of the replayed shop is the hold round inside `_page_and_judge`
  (line 536, `hold = await _hold_rounds(world, plan)`), which runs only after the on-call
  agent finishes. Nothing between apply and page.
- `play_match`'s analogous path differs: `_break_and_validate` runs
  `manifested_round("replay", plan.no_action_s, plan.heal_gap_s, share_with=...)` at lines
  476–478 before validation and the page, and `manifested_round`'s own docstring (lines 305–308)
  says "A break can take minutes to show itself … two real matches were rejected that way".
  So in a played match the break is confirmed to manifest inside the no-action window before
  the on-call is paged; in a replay it is assumed from invention time. The difference is real
  on a live cluster: if manifestation takes longer than the on-call run plus the hold window,
  the hold and post-restart rounds all see a healthy shop and the referee records a won match
  for an outage the on-call never faced.
- The brief (task-7a-brief.md section 3) mandates this shape: "no breaker plays, no script
  loads, no re-validation: the referee validated once, at invention" and "then hold, restart
  proof, regressions comparison …, verdict, reset: exactly `play_match` steps 5–7".
  `play_match`'s `manifested_round` is part of steps 2–3 (validation), not steps 5–7, so the
  replay omitting it is what the brief ordered, not a deviation from it.

**Ruling.** CONFIRMED at the reviewer's own severity: not blocking, because the brief mandates
the shape and the "decisions already made" section says "A replayed match never re-validates".
The finding's remaining point stands as written: today neither the design doc nor a PR records
this trade-off, and the controller should record the decision and its reason or open a
follow-up. The reviewer's note that one confirmation round after the apply would not be
re-validation is consistent with the brief's wording.

### 3. The refusal test's docstring claims a case it does not exercise — CONFIRMED (not blocking)

**Finding restated.** The docstring says "A rejected or budget-stopped invention pages nobody",
but the test only passes a rejected invention to `play_replayed_match`.

**Evidence.** tests/test_match.py lines 1389–1417: the test builds one invention whose breaker
is `ScriptedAgent(lambda: None)` (changes nothing → validation fails) and passes only that to
`play_replayed_match` inside `pytest.raises(ValueError, match="accepted")`. No budget-stopped
`Invention` reaches the replay in this test or any other (the four `play_replayed_match` call
sites are lines 1320, 1362, 1408, 1430; the budget-stop replay test at 1362 uses a valid
invention and a `BudgetStopAgent` on the on-call side, which is a different case). The
reviewer's secondary claim also checks out by reading: a budget-stopped invention from
`invent_break` carries `validation=_unvalidated()` (match.py lines 682–691, `_unvalidated` at
407–410 returns `Validation(passed=False, rules={}, repeats=False)`), `event=None` and
`alert=None`, so the guard at match.py line 731 refuses it — the behavior is covered in
principle, the test just does not demonstrate it.

**Ruling.** CONFIRMED, not blocking. Docstring trim or an added budget-stopped case; either
is a test-only change.

### 4. The warm-up-failure path of the replay is untested — CONFIRMED (not blocking)

**Finding restated.** `play_replayed_match`'s "warm-up that never passes returns
`MatchResult(None, None, recording)`" (match.py lines 741–743) has no test.

**Evidence.** The four tests that call `play_replayed_match` (tests/test_match.py lines 1320,
1362, 1408, 1430) all use `_fake_rounds(client)` or a valid healthy start; none injects a
check runner that fails every round, so no replay test drives the failed-warm-up return. The
path is tested for `invent_break` by `test_a_shop_that_never_warmed_up_invents_nothing`
(line 1451, verified present) using a `failing_round` runner, and the replay's return is the
same three-line shape via the shared `_healthy_start` helper (match.py lines 413–426).

**Ruling.** CONFIRMED, not blocking. Low risk as the reviewer says (copy of tested code, and
task 7b's run engine distinguishes the shapes); a one-test addition or 7b coverage both close it.

### Summary

4 findings, 4 CONFIRMED, 0 REJECTED. Finding 1 stays BLOCKING: the probe reproduced the
reviewer's claim exactly — every assertion passes with the referee's apply skipped, and the
apply count (3 vs 2) is what the test fails to see. Findings 2–4 confirmed at their reported
non-blocking severity; finding 2's severity is right because the brief mandates the shape, but
the missing recorded decision is a real gap the controller must close before or with the merge.

## Response

**Finding 1 — the replay test's apply assertion is vacuous (confirmed, blocking): fixed.**
The test now pins the whole write history: `RecordingClient` records a deep-copied snapshot
of every resource applied — taken at apply time, because the fake world's later writes
mutate the same nested dicts, which is why a first attempt recording references read
`[8000, 8000, 8000]` — and the assertion is that the applied targetPorts are
`[WRONG_PORT, 8000, 8000]`: the referee applied the accepted break, the on-call fixed it,
the reset after the verdict restored it. The fix is test-only; the implementation was
correct (the check's control run shows the referee's apply lands). Non-vacuity is proven:
with the referee's `apply_diff` line temporarily commented out, the test fails —
`assert [8000, 8000] == [53117, 8000, 8000]` — and passes again once the line is restored
(commit `bca7e2e`).

**Finding 2 — the replay never confirms the break is live before paging (confirmed, not
blocking): not fixed here; the decision is recorded and filed as #67.** The shape is what
the replay's brief and the north star's decisions-already-made section ("a replayed match
never re-validates") mandate, and both the reviewer and the checker confirmed the diff
matches the brief. A confirmation round after the apply would not be re-validation — no
referee verdict on the break is re-run — but it would add an outcome (the break never
manifested on the replayed shop) that the run engine must handle, which makes it a
decision about the replay's semantics that belongs with the run engine's design, not
retrofitted into the replay function alone. Issue #67 records the failure mode (a won
replayed match for an outage the on-call never faced), the evidence (`play_match`'s
`manifested_round` exists precisely because "a break can take minutes to show itself"),
and what is needed. Free-break runs stay parked until #67 is decided; the matches task 8
plays do not use the replay.

**Finding 3 — the refusal test's docstring claims a case it does not exercise (confirmed,
not blocking): fixed.** The refusal test now exercises both cases its docstring names: a
real budget-stopped invention (from `invent_break` with a `BudgetStopAgent`) is refused
too, with the cluster still coming down.

**Finding 4 — the replay's warm-up-failure path is untested (confirmed, not blocking):
fixed.** Added `test_a_replayed_match_on_a_shop_that_never_warmed_up_records_no_match`: a
failed warm-up applies nothing and pages nobody — the result carries no validation and no
verdict, the recording holds `schema match health` and nothing after it, and the cluster
comes down. It pins the shape the run engine reads as "no match on this shop".

All three fixes are test-only, in commit `bca7e2e`; the full fast suite passes at 456
passed, 9 skipped, with ruff, pyright and the four gates clean.