# Review record: free-break engine

## Review

Reviewed `git diff a459b8a..feat/run-engine` (commits `62315a8`, `19529fa`) against the task 7a brief,
the north star sections 4 and 6, design sections 12 and 13, and issue #42's requirements.
Read in full: `src/pager_duel/match.py`, `src/pager_duel/ledger.py`, `src/pager_duel/recording.py`,
`src/pager_duel/referee.py` (validate_break, judge, recompute_verdict), `src/pager_duel/snapshot.py`
(diff shape notes), both recording gates, and the new test regions of `tests/test_match.py`
and `tests/test_ledger.py`.

### What was checked and found sound

- **`play_match` behavior is preserved.**
The refactor is a line-by-line move: `_match_event`, `_healthy_start`, `_break_and_validate`,
`_page_and_judge` reproduce the old inline code in the same order with the same event shapes.
The only computation change is `alert = _alert(no_action)` becoming
`_alert(no_action) if validation.passed else None` (match.py:485); `_alert` is a pure string
builder with no side effects, and the failure path never used the value, so the recording is
unchanged.
The test diffs are purely additive (no deleted lines in either test file); `cli.py` is untouched
and still calls only `play_match`.
Spot-checked independently: `uv run pytest
"tests/test_match.py::test_a_replayed_match_applies_the_accepted_break_and_pages_with_its_alert" -q`
→ `1 passed in 0.52s`.
The report's full-suite run (450 passed, 9 skipped) was not re-run here, per this review's limits.

- **Validation runs once and never re-runs on replay.**
`play_replayed_match` (match.py:707) never calls `validate_break`, `manifested_round` or any
validation round; it applies `invention.diff` and emits the copied event.
`invent_break` runs steps 1–3 through the shared `_break_and_validate`.

- **A rejected or budget-stopped invention cannot page anybody.**
The guard at match.py:731 refuses unless `validation.passed` and `event is not None` and
`alert is None` is impossible; a failed validation and a budget stop both carry
`passed=False`, so both are refused before any agent runs.
`invent_break` never constructs an on-call agent factory call.
A repeat can never reach the guard as acceptable because `validate_break` fails validation
whenever `repeats` is true (referee.py:137).
Covered by `test_a_replayed_match_refuses_an_invention_that_was_never_accepted` and
`test_a_budget_stopped_breaker_stops_the_invention`.

- **The copied break event satisfies both gates.**
Probe: built a recording with the exact event shapes the code emits (schema, match, health,
break copy with passing validation and alert, on-call steps, verdict with full inputs) and ran
`recording_schema.check_recording` and `recording_validation.check_recording` on it:
`schema problems: []`, `validation problems: []`, and the recorded copy equals the source event
modulo the writer's `ts` after a JSON round trip.
The verdict gate's `recompute_verdict` reads only the verdict event's own inputs, which
`_page_and_judge` fills as before, so replayed recordings recompute cleanly.
Probe files deleted.

- **SQLite discipline is kept.**
`save_accepted_break` / `accepted_break` are plain parameterized statements on the existing
autocommit connection; no `BEGIN` anywhere in the diff; `CREATE TABLE IF NOT EXISTS` makes a
resumed run's existing `state.db` safe to reopen.

- **JSON round trip.**
`json.dumps` / `json.loads` in the ledger is tested with a nested diff list and a real alert;
the in-memory diff's tuples round-trip as lists, and `apply_diff` / `invert_diff` accept both
(snapshot.py:11–13, 135), so a resumed replay rebuilds correctly.

- **No path trusts a half-validated break.**
Every replay entry goes through the guard; the ledger stores opaque payloads and the docstring
ties them to the Invention rebuild; `seen_fingerprints` only counts break events with a passing
verdict, so an invention recording whose validation failed contributes nothing to later repeats.

### Finding 1 — the replay's `match` event and its break copy can disagree on the break label

Non-blocking.

`play_replayed_match` takes `break_label` as a separate parameter (match.py:711) and emits the
match event with it (match.py:738), but the break event is a verbatim copy of
`invention.event`, whose `"break"` field came from the invention's own `break_label`
(match.py:669, 731–747).
If task 7b ever passes a `break_label` that differs from the invention's, each replayed recording
is self-contradictory: the match event names one break and the break event inside it another.
The results pipeline and the website read these labels, so the recording would misattribute the
outage with no error anywhere.
The brief pins the signature, so this is not fixable inside 7a; it is a trap to record for 7b —
pass `invention.event["break"]` (or refuse a mismatch in 7b).

### Finding 2 — the ledger leaves a resume-ordering hazard that task 7b must get right, and nothing records it

Non-blocking.

The invention's completion mark (`mark_done` on the `matches` table) and the replay payload
(`accepted_breaks` table) are two plain autocommit statements in two tables with no atomicity —
atomicity is explicitly off the table on this Python (ledger.py:147–149).
If 7b marks the invention done *before* `save_accepted_break` and the run crashes in between,
the resumed run sees a done invention with no payload: there is nothing to replay for any
on-call model, and the honest repair (re-invent, paying the breaker again) is not what a
"done" status invites.
Saving the payload *before* `mark_done` inverts the hazard into a harmless re-invention with an
overwritten payload.
The ledger API is order-agnostic and correct as built; the brief did not ask for the ordering to
be pinned.
But neither `save_accepted_break`'s docstring (ledger.py:187–193) nor the report says which order
is safe, and 7b's implementer starts with no memory.
One sentence in the docstring or the 7b brief would remove the trap.

### Finding 3 — the stored payload carries no version stamp

Non-blocking.

`save_accepted_break` stores whatever dict it is given (ledger.py:187–198); the test payload and
the report's plan for 7b carry diff, alert, validation and (per decision 1) the event, with no
schema or format version beside them.
If the recording event format or the `Invention` shape changes before a run is resumed after an
overnight pause, the resumed run rebuilds an `Invention` from a stale-format payload.
The failure is fail-closed — the guard at match.py:731 raises rather than paging on a
mis-shaped invention — so nothing wrong can be recorded; the cost is only a confusing error far
from the cause.
Tagging the payload with a version key when 7b builds it would make the diagnosis cheap.
The brief did not require it.

### Things considered and dismissed

- The `Invention.event` field (report decision 1) is a justified deviation: without the emitted
  event the replayed recording cannot carry the rounds and inventory the brief requires, and the
  guard makes the `None` case unpageable.
- The replay guard sitting inside the `try` with teardown in `finally` matches `play_match`'s
  documented malformed-input contract; the caller owns the cluster lifecycle either way.
- `invent_break` ignoring a scripted `plan.break_name` is caller misuse, not a reachable path:
  the brief defines `invent_break` for free entries only, and `play_match` keeps the scripted path.
- The regression baseline measured with the break live (match.py:522) matches `play_match`'s
  existing semantics — "healthy before the page" means before the page, not before the break.

Findings: 3 (blocking: 0)

## Check

Checked `git diff a459b8a..feat/run-engine` (commits `62315a8`, `19529fa`) against
`.superpowers/sdd/m3/task-7a-review.md`. Each finding was verified against the code and
reproduced with a read-only probe (fake-world harness from `tests/test_match.py`, temp
directories only, no cluster, no network, no port 9932). No new findings are added here.

### Finding 1 — the replay's `match` event and its break copy can disagree on the break label

**Verdict: CONFIRMED** (non-blocking, latent — no caller exists yet).

Evidence:

- Code: `play_replayed_match` takes `break_label` as its own parameter (match.py:710) and
  emits the match event with it (match.py:738 via `_match_event`, whose `"break"` field is
  match.py:374), while the break event is a verbatim copy `world.emit(dict(invention.event))`
  (match.py:747); the copy's `"break"` field was set from the invention's own `break_label`
  in `_break_and_validate` (match.py:488). Nothing compares the two labels anywhere.
- Reproduction: a probe built an accepted invention under `break_label="free"`, then replayed
  with `break_label="other-label"`. The replay completed and the recording held
  `match event break: other-label` and `break event break: free` — the self-contradictory
  recording the review describes, with no error raised. Probe deleted.
- Scope check: `rg` over `src/` finds no caller of `play_replayed_match` or `invent_break`
  outside `match.py` itself (only the tests), so the mismatch is unreachable in 7a. It is a
  real trap for 7b, as the review says.
- One caveat on the review's severity wording: it says "the results pipeline and the website
  read these labels". There is no `site/` directory and no results module in this tree, so
  that downstream-impact claim is forward-looking and unverifiable here. The misattribution
  risk in the recording itself stands on the probe alone.
- The review's line citations are slightly off (the copy's label originates at match.py:488,
  not 669; 669 is `invent_break`'s match-event emit), but the cited mechanism is exactly right.

### Finding 2 — the ledger leaves a resume-ordering hazard that nothing records

**Verdict: CONFIRMED** (non-blocking; the API is correct as built, the documentation gap is real).

Evidence:

- Code: `RunLedger` connects with `autocommit=True` and a comment saying explicit
  transactions are off the table on this Python (ledger.py:147–149). `mark_done` writes the
  `matches` table (ledger.py:158–165) and `save_accepted_break` writes the `accepted_breaks`
  table (ledger.py:187–198) — two separate plain statements, no atomicity between them.
- The `save_accepted_break` docstring (ledger.py:187–193) says nothing about write order
  relative to `mark_done`.
- Reproduction of the hazard state: a probe marked the invention key `done` and then closed
  the ledger without saving the payload — exactly the crash window the review describes.
  Reopening shows `status: done` and `accepted_break: None`: a done invention with nothing
  to replay. Probe deleted.
- "Nothing records it" verified: the m3 plan's run-command section (docs/plans/m3.md,
  "The grid, in the plan's order" paragraph) does not mention `save_accepted_break` or
  invention completion ordering at all — it predates the engine and only describes
  `play_match`; `task-7a-report.md` mentions `save_accepted_break` twice (lines 38, 100),
  neither about ordering; the only "order" in the report is the replay's event order in a
  recording, not ledger write order. A 7b implementer starting fresh would find no guidance.
- The review's repair analysis is sound: saving the payload before `mark_done` makes a crash
  in the window a harmless re-invention with an overwritten payload (the save is an upsert,
  ledger.py:194–198).

### Finding 3 — the stored payload carries no version stamp

**Verdict: CONFIRMED** (non-blocking; the review's "fail-closed" gloss is partly overstated,
which does not change the finding).

Evidence:

- Code: `save_accepted_break` stores `json.dumps(payload)` of whatever dict it is given
  (ledger.py:194–198); no version, schema or format key is added or checked anywhere in
  `ledger.py` or `match.py`.
- The test payload in `tests/test_ledger.py` carries only `diff`, `alert` and `validation` —
  no version key. Probe: a payload round-tripped back byte-equal with
  `version key present: False`. Probe deleted.
- Nuance on the review's claim that a mis-shaped payload is "fail-closed — the guard at
  match.py:731 raises rather than paging": the guard (match.py:731–734) only refuses when
  `validation.passed` is false or `event`/`alert` is `None`. A stale-format payload that
  still carries those three fields with the right outer types passes the guard, and the
  mis-shaped copied event is emitted into the recording before `apply_diff` runs
  (match.py:746–747). What actually stops a wrong page in most stale-shape cases is
  `apply_diff`/the gates failing loudly afterwards, not the guard. The core finding — no
  version stamp, so a resumed run after a format change gets a confusing error — is exactly
  as stated, and the cost claim ("only a confusing error") holds in the common case.

### Spot-checks of the review's central safety claims

- **Validation never re-runs on replay — holds.** `play_replayed_match`
  (match.py:707–764) calls neither `validate_break`, `_break_and_validate` nor
  `manifested_round`; `rg` shows `validate_break` is invoked at exactly one place in
  `match.py` (line 481, inside `_break_and_validate`) and `manifested_round` at exactly one
  (line 476, same). The replay applies the stored diff and copies the stored event.
- **A rejected or budget-stopped invention cannot page anybody — holds.** The guard at
  match.py:731 refuses unless `validation.passed`, `event is not None` and `alert is not
  None`. A failed validation carries `alert=None` (match.py:499:
  `alert = _alert(no_action) if validation.passed else None`); a budget stop and a
  never-warmed-up shop both carry `_unvalidated()` (`passed=False`), `alert=None`,
  `event=None` (match.py:672–691). `invent_break` only ever builds the breaker agent, via
  `_break_and_validate`'s single `agent_factory("breaker", ...)` call. A repeat can never
  pass the guard: `validate_break` returns `passed=... and not repeats` (referee.py:136).
  The refusal path is tested by
  `test_a_replayed_match_refuses_an_invention_that_was_never_accepted`, which passes.
- **`play_match` unchanged for existing callers — holds.** The diff is a line-by-line move
  into `_match_event`, `_clients`, `_healthy_start`, `_break_and_validate` and
  `_page_and_judge` in the same order; the only computation change is the `alert` gating at
  match.py:499, and the old failure path computed `alert` and never used it (the event only
  carries it when validation passed, then returns before paging). The diff touches only
  `ledger.py`, `match.py` and the two test files; `cli.py` is untouched; both test diffs are
  purely additive. Evidence: `uv run pytest tests/test_match.py tests/test_ledger.py
  tests/test_cli.py -q` → `118 passed in 4.93s`, including every pre-existing test.
- **Copied break event satisfies the gates — consistent with the code.**
  `gates/checks/recording_schema.py` requires a break event to carry a diff list of shaped
  Changes and `gates/checks/recording_validation.py` requires a validation object with a
  boolean `passed` and boolean `rules`; the copy carries the invention's event verbatim,
  which was built with all of these and emitted through the same writer in the invention run.
  (I did not re-run the review's gate probe; the review's positive result is consistent with
  what both gates read.)

Checked: 3 (confirmed: 3, rejected: 0)

## Response

- **F1 (CONFIRMED, non-blocking) — fixed.** `play_replayed_match` no longer takes a `break_label`: the label is derived from the invention's own break event, so the match event and the break copy cannot tell two labels for one break. New test `test_a_replayed_match_takes_its_label_from_the_invention` (a replay of an invention labelled `free-7` records that label in both events) failed before the fix — `play_replayed_match` still required the `break_label` keyword argument, so the call raised `TypeError` — and passes after. Commit 8a74d3d.
- **F2 (CONFIRMED, non-blocking) — documented, not code-enforced.** `save_accepted_break`'s docstring now states the required order: save the payload before marking the invention done, and a resumed run that finds a done key with no payload must invent again, never trust the gap. The primitive cannot enforce ordering — the `matches` table cannot tell a break key from a match key — so the obligation lands on the caller: task 7b's brief mandates the resume path and a test for the done-key-with-no-payload state. Commit edb78a1.
- **F3 (CONFIRMED, non-blocking) — fixed.** The stored document is now `{"schema": ACCEPTED_BREAK_SCHEMA, "break": payload}` with `ACCEPTED_BREAK_SCHEMA = 1`, so a stale row fails closed at rebuild instead of poisoning a replay far from its cause. New test `test_an_accepted_break_is_stamped_with_its_schema` failed before the fix (`KeyError: 'schema'`) and passes after; the round-trip test now asserts the wrapped document. Commit edb78a1.

Full chain after the fixes: 452 passed, 9 skipped, all four gates pass.
