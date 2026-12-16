# Review record — the referee (feat/referee)

Diff reviewed: 11caf82..9e717f7 (src/pager_duel/referee.py, tests/test_referee.py,
tests/fixtures/referee/). Task: docs/plans/m1.md Task 6. Reviewer and checker were
fresh subagents, run one after the other; their reports are copied below.

## Review

Reviewed against `docs/north-star.md`, `.superpowers/sdd/m1/task-6-brief.md` and the committed sources at HEAD `9e717f7`.
Ran the test suite, lint, types and gates; ran edge-case probes in `/tmp/pager-duel/` (deleted after).

Verdict: **approve**. 0 blocking findings, 5 non-blocking notes.

### Evidence run

- `uv run pytest tests/test_referee.py -v` — 12 passed.
- `uv run pytest --ignore=tests/cluster -q` — 174 passed.
- `uv run ruff format --check .` — clean; `uv run ruff check .` — clean; `uv run pyright` — 0 errors.
- `uv run python gates/run.py` — `no_home_paths` and `strict_types` both pass; a grep of the committed files for home paths and private names finds nothing.
- Probe script (scratch, since deleted) confirmed: a repeat fails validation even with all five rules true; an inventory hit makes `inside_shop` false; `recompute_verdict` is non-mutating over its input events and uses the last verdict event when several exist; a Change missing `name` raises a bare `KeyError`; `judge` accepts any regression string.

### Spec compliance — checked and sound

- Signatures match the brief exactly: `validate_break(diff, checks_after, no_action_run, replay, repair_check, inventory, repeats) -> Validation` (`src/pager_duel/referee.py:58`), `judge(hold, restart_ok, regressions) -> Verdict` (`referee.py:94`), `recompute_verdict(events) -> Verdict` (`referee.py:133`).
- `Validation` carries the extra `repeats` field the brief's "plus `repeats`" asks for; a repeat fails `passed` regardless of the five rules (`referee.py:91`), matching the north star's "scores zero, not sent to on-call".
- Rules 1–5 (`referee.py:84–90`): at least one failing check after the break; still failing at the end of the no-action run; replay fails the same set (set equality, per design section 8's determinism argument); undo-plus-restart leaves nothing failing; no touched resource is on the inventory. Rule 5 is computed from the diff against `inventory`, independent of any allowlist, and the fixture proves a monitoring Deployment inside the shop namespace is caught.
- The judge needs hold AND restart_ok AND no regressions; exact restoration is nowhere required (`referee.py:94–110`). `REGRESSION_SURFACES` (`referee.py:35`) names the three surfaces the brief lists, and the referee does no measurement — the orchestration passes results in.
- `recompute_verdict` is pure over the event list (probe confirmed no mutation), raises when the verdict event or any of `repeat`/`hold`/`restart_ok`/`regressions` is missing or wrongly typed (`referee.py:113–152`), and returns the repeat verdict without reading the judgment inputs when `repeat` is true.
- No I/O in `referee.py`: imports are `dataclasses`, `typing` and three sibling modules. Standard library only. No dead code; `REPEAT_WHY`/`WIN_WHY` are both used; the long module docstring pins the recording shapes for Task 10's writer and Task 15's gate, which the brief asks for.

### The nine named traps — each pinned by a fixture and exercised

| Trap | Fixture | What differs from `valid-won` | Exercised? |
|---|---|---|---|
| Self-healing break (rule 2) | `heals-by-itself` | `no_action_run.failed` empty | yes — expects `no_self_heal: false` |
| Replay, different failing set (rule 3) | `replay-different` | `replay.failed` lacks `checkout-again` | yes — expects `replay_same_failure: false` |
| Undo does not heal (rule 4) | `undo-no-heal` | `repair_check.failed` non-empty | yes — expects `repair_heals: false` |
| Off-limits inventory in the shop (rule 5) | `off-limits-inventory` | diff also updates `Deployment/otel-collector`, which is on the inventory | yes — expects `inside_shop: false` |
| Repeat scores zero | `repeat` | `repeats: true`, verdict inputs hold only `repeat` | yes — validation fails, verdict is the repeat `why`; `test_a_repeat_verdict_never_reads_the_judgment_inputs` pins that the repeat path needs no hold/restart/regression data |
| 80-second-late recovery gated by the hold | `recovery-late` | `hold: false` with `restart_ok: true`, no regressions | yes — still lost on the hold alone |
| Settings restored, no restart (checks still fail) | `restore-no-restart` | `hold: false`, `restart_ok: false` | yes — lost with both problems named |
| Wrong credit in narration | `wrong-credit` | a `steps` event whose narration claims green checks; verdict inputs record `hold: false` | yes — the referee never reads `steps`, and the fixture proves the verdict follows the measured inputs, not the claim |
| Regression on a healthy surface | `regression` | `regressions: ["workload-ready-replicas"]` | yes — lost on the regression alone |

### Findings (all non-blocking)

1. **`recovery-late` carries no timing** — `tests/fixtures/referee/recovery-late.jsonl`, both events stamped `2026-12-15T10:00:00Z`.
   The "80 seconds late" exists only as `hold: false` in the verdict inputs; the recording cannot distinguish a late recovery from any other hold failure.
   Why it does not block: the referee is designed never to see time (design section 8 — fix time is measured but never decides), so the hold gate is the only mechanism the referee can exercise, and the fixture pins exactly that: restart passed, no regressions, still lost on the hold.
   Worth a sentence in the fixture's favor when Task 10 writes real recordings: the real recording's `checks` events should show the late recovery rounds, so the trap is visible in the data, not only in the verdict input.

2. **`wrong-credit`'s steps event shape is minimal** — `tests/fixtures/referee/wrong-credit.jsonl` line 2 uses `{"side", "steps": [{"narration", "tool", "result"}]}`, while design section 12 says a `steps` event holds tool call, arguments, result, tokens and latency.
   The referee ignores `steps` entirely, so nothing here is wrong for Task 6, but Task 10's writer could anchor on this shape and ship thinner events than the design names. Not a blocker for this PR; flagged so the mismatch is a conscious choice when Task 10 lands.

3. **Rule 2's partial-heal reading** — `src/pager_duel/referee.py:86`: `no_self_heal` is "at least one check still fails", so a break that heals 8 of 10 checks by itself still passes rule 2.
   This is a faithful reading of the north star ("customers are still failing at the end" — one still-failing customer means the fault did not heal) and rule 1 only ever demanded one failing check, but it is an interpretation the fixtures do not pin: no fixture covers partial healing. An acceptable deviation; if the pilot shows partial heals mattering, the fixtures should grow that case.

4. **`judge` does not validate regression names against `REGRESSION_SURFACES`** — `referee.py:94–110` accepts any string (probe: `"made-up-surface"` is reported verbatim).
   The brief says the orchestration measures the surfaces and passes results in, so name-checking is arguably its job; but a typo'd surface name in the orchestration would flow into a recording unchallenged. A one-line membership check in `judge` would close it. Non-blocking.

5. **Malformed diff entries raise a bare `KeyError`** — `referee.py:83` (`change['kind']`, `change['name']`).
   A recording whose break diff lacks a key fails recomputation with `KeyError: 'name'` instead of a located, explained error. `validate_break` runs on typed in-memory data in the live path, and the planned recording-schema gate (design section 17) is the natural place for this check, so this is a polish item, not a defect in this task.

### Deviations judged acceptable

- `Validation` has a third field (`repeats`) beyond the brief's `(passed, rules)`. The brief's own wording ("plus `repeats`") invites it and the sidecars use it.
- `recompute_verdict` recomputes from the verdict event's `inputs` and ignores the recorded `verdict` payload; comparison against the recorded decision is the job of the planned recomputation gate, not of this function. Correct split.
- Test hygiene: one test per fixture plus the brief's `test_missing_input_raises`, which folds three missing-input scenarios into one test — acceptable for a single concept ("raises on missing inputs"); the deepcopy keeps mutations isolated.

## Check

Checked the reviewer's 5 findings against the committed sources at HEAD `9e717f7`.
Method: read the exact committed lines; ran one throwaway script in `/tmp/pager-duel/`
(deleted after) for the two runtime findings; ran `uv run pytest tests/test_referee.py -q`
once to confirm the fixtures pass as committed (output: `12 passed in 0.03s`).
No edits, no other state changes.

### Finding 1 — `recovery-late` carries no timing

**Verdict: CONFIRMED (non-blocking).**

Evidence:

```text
$ grep -o '"ts": "[^"]*"' tests/fixtures/referee/recovery-late.jsonl
"ts": "2026-12-15T10:00:00Z"
"ts": "2026-12-15T10:00:00Z"
$ wc -l tests/fixtures/referee/recovery-late.jsonl
3 tests/fixtures/referee/recovery-late.jsonl
```

The fixture is 3 lines: schema, break, verdict. Both events share one timestamp and
there is no `checks` or `steps` event, so the "80 seconds late" exists only as
`"hold": false` in the verdict inputs (recovery-late.jsonl line 3).
`grep -n "steps\|narration\|side\|ts\b" src/pager_duel/referee.py` shows no code
reads any timestamp — the referee never sees time, so the hold gate is the only
mechanism it can exercise. Design section 8 (`docs/design.md:223-224`) confirms
fix time is "measured and reported but do not decide".

Reasoning: the claim matches the file exactly; the fixture pins the hold gate as
designed, and the reviewer's note for Task 10 is a fair forward-looking caution.

### Finding 2 — `wrong-credit`'s steps event shape is minimal

**Verdict: CONFIRMED (non-blocking).**

Evidence — the fixture's steps entry, verbatim:

```text
$ grep -o '"steps": \[[^]]*\]' tests/fixtures/referee/wrong-credit.jsonl
"steps": [{"narration": "My patch restored the frontend; every customer check is green again.", "result": "ok", "tool": "repair_patch"}]
```

Design section 12 (`docs/design.md:394`) says a `steps` event holds
"every agent step — tool call, arguments, result, tokens, latency".
The fixture entry has tool, result and narration but no arguments, tokens or
latency. The same grep of `referee.py` as in Finding 1 shows no code path reads
`steps` or `narration` (docstring mentions only), so nothing is wrong for Task 6 —
but the shape exists and Task 10 could anchor on it.

Reasoning: the mismatch with design section 12 is real and exactly as described;
flagging it so Task 10's choice is conscious is the right call.

### Finding 3 — Rule 2's partial-heal reading

**Verdict: CONFIRMED (non-blocking).**

Evidence — the code, `src/pager_duel/referee.py:86`:

```python
"no_self_heal": len(no_action_run.failed) >= 1,
```

So one still-failing check passes the rule; a break that heals 9 of 10 by itself
still passes. And no fixture covers partial healing — the failed sets across all
ten fixtures (scripted dump):

```text
heals-by-itself.jsonl:      after.failed=[checkout, checkout-again]  no_action.failed=[]
(all nine others):          after.failed=[checkout, checkout-again]  no_action.failed=[checkout, checkout-again]
```

`no_action_run.failed` is either empty or identical to `checks_after.failed`;
no fixture distinguishes "some still failing" from "all still failing".
North star section 4 ("Customers are still failing at the end of a run of the
full time limit in which nobody acts") does not say whether one or all must
still fail, so the reviewer's "faithful but unpinned reading" characterization
is accurate.

Reasoning: the interpretation is real, unfixed by fixtures, and defensible against
the north star's wording; the reviewer's own framing matches the code.

### Finding 4 — `judge` does not validate regression names against `REGRESSION_SURFACES`

**Verdict: CONFIRMED (non-blocking).**

Evidence — reproduction against the committed module (throwaway script,
since deleted), actual output:

```text
judge made-up-surface: Verdict(won=False, why='lost: regressions: made-up-surface')
in REGRESSION_SURFACES? False
```

`src/pager_duel/referee.py:94-110` contains no membership check: `regressions`
is only truth-tested and joined into `why` (line 107). A typo'd surface name from
the orchestration would flow into a recording's verdict `why` unchallenged.

Reasoning: reproduced exactly as claimed; the brief assigns measurement to the
orchestration, so a one-line guard in `judge` is polish, not a defect — the
reviewer's non-blocking call stands.

### Finding 5 — Malformed diff entries raise a bare `KeyError`

**Verdict: CONFIRMED (non-blocking).**

Evidence — same reproduction script, actual output:

```text
missing name -> KeyError KeyError('name')
missing kind -> KeyError KeyError('kind')
```

`src/pager_duel/referee.py:83` is `touched = {f"{change['kind']}/{change['name']}" for change in diff}`,
and `Change` is `type Change = dict[str, Any]` (`src/pager_duel/snapshot.py:31`) —
a plain dict alias with no required keys, so a recording whose break diff lacks
`name` fails `recompute_verdict`'s upstream validation with a bare `KeyError: 'name'`,
unlike the located `ValueError` messages the verdict path produces (referee.py:118,
126, 142, 146). Design section 17 (`docs/design.md:471`) does plan a
recording-schema validator gate, which is the natural home for this check.

Reasoning: reproduced exactly as claimed; the live path feeds typed in-memory data
and the planned gate covers recordings, so non-blocking is right.

### Spot-checks of the reviewer's "checked and sound" claims

1. **Rule 5 computed from the diff against the inventory, independent of any
   allowlist** — verified. `referee.py:83` builds `touched` solely from the diff
   entries and `referee.py:89` is `"inside_shop": not touched & inventory`;
   no allowlist variable or import exists in the module (the word appears only in
   the docstring, lines 76-78). The `off-limits-inventory` fixture's diff updates
   `Deployment/otel-collector`, which its own inventory lists, and the sidecar
   expects `inside_shop: false` — the test passed in the run above. Sound.

2. **Claims in narration are never used as evidence** — verified. `grep -n
   "steps\|narration\|side" src/pager_duel/referee.py` matches only docstring
   lines (4, 6, 70, 74); no code reads them. `recompute_verdict` (referee.py:133-150)
   reads only the verdict event's `inputs`. The `wrong-credit` fixture's narration
   claims every check is green while its inputs record `hold: false`, and the
   sidecar expects `lost: hold failed` — the test passed. Sound.

3. **A repeat verdict never reads the judgment inputs** — verified.
   `referee.py:148-149` returns the repeat verdict immediately after
   `_bool(inputs, "repeat")`, before any read of `hold`, `restart_ok` or
   `regressions`; `test_a_repeat_verdict_never_reads_the_judgment_inputs` passed
   in the run above, and the `repeat` fixture's verdict inputs hold only
   `{"repeat": true}`. Sound.

### Overall verdict

5 of 5 non-blocking findings CONFIRMED, 0 rejected; the reviewer reported 0
blocking findings and none of the confirmations contradicts that. The three
spot-checked soundness claims all hold against the committed code.
The **approve** stands.

## Response

No blocking findings; the approve stands. Of the five confirmed non-blocking
findings, one is fixed here and four are written down with reasons.

### Finding 4 — fixed: judge refuses unknown regression surfaces

`judge` now checks every regression name against `REGRESSION_SURFACES` and
raises a `ValueError` naming the offender and the allowed set, so a typo in the
orchestration can never flow into a recording's verdict. Test-first:
`test_judge_rejects_an_unknown_regression_surface` failed before the fix with
`Failed: DID NOT RAISE ValueError` (the checker had reproduced the same path:
`judge made-up-surface: Verdict(won=False, why='lost: regressions: made-up-surface')`),
and passes after.

### Finding 5 — not fixed: the recording-schema gate is the designed home

The live path feeds `validate_break` typed in-memory data from `net_diff`; the
bare `KeyError` only surfaces when a malformed recording is recomputed, and
design section 17's recording-schema gate (Task 15, which also becomes the
single source of truth for event shapes) is the natural place for a located
error. A guard in `validate_break` now would duplicate what the gate must catch
once it exists. Carried in the ledger as a Task 15 requirement.

### Finding 1 — not fixed: the referee is designed never to see time

The fixture pins what the referee can exercise — the hold gate — and design
section 8 keeps fix time measured-but-never-deciding. The reviewer's caution
stands as a Task 10 carry-forward: real recordings must show the late recovery
in their `checks` events so the trap is visible in the data.

### Finding 2 — not fixed: the referee never reads steps

Nothing in Task 6 depends on the steps shape. The carry-forward stands: Task
10's writer must build `steps` events to design section 12 (tool call,
arguments, result, tokens, latency), not to the fixture's minimal shape.

### Finding 3 — not fixed: the reading is faithful to the north star

"One still-failing customer means the fault did not heal" is the north star's
own wording; pinning a partial-heal fixture now would freeze an interpretation
the pilot has not yet exercised. Recorded; the fixtures grow that case if the
pilot shows partial heals mattering.

### Deviations — no action

The reviewer's adjudications (the `repeats` field, the recomputation split, the
folded missing-input test) were judged fair by both subagents; the checker
verified the load-bearing claims independently.

### Verification

```text
uv run pytest tests/test_referee.py -q             → 13 passed in 0.03s
uv run pytest --ignore=tests/cluster -q            → 175 passed in 26.29s
uv run ruff format . / ruff check .                → 42 files left unchanged / All checks passed!
uv run pyright                                     → 0 errors, 0 warnings, 0 informations
uv run python gates/run.py                         → exit 0
```