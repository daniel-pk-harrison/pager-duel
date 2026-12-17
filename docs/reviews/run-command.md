# Review record: run-command

The test suite and docs sync for the `pager-duel run` command (branch feat/run-command,
against main at 3e3036b, the mechanism merged in pull request #70). One fresh reviewer
judged the diff against the north star, issue #42's done-when and the task brief; a second
fresh agent then tested every finding against the code, using a line tracer over the suite
to verify the "no test enters this branch" claims. Six findings, none blocking; the response
below records what each fix changed and the one piece filed as issue #72.

## Review


Scope: the test suite and docs sync for `pager-duel run` (mechanism merged in 3e3036b).
Judged against the north star, issue #42's done-when, the 7b brief's Tests list and
`docs/plans/m3.md` task 7. Verified by running `uv run pytest tests/test_cli.py -q`
(66 passed) and `uv run pytest --ignore=tests/cluster -q` (479 passed, 9 skipped).

### Findings

### 1. The run-level budget gates have no test at all — not BLOCKING

- Place: `tests/test_cli.py` (the whole run section); mechanism at `src/pager_duel/cli.py`
  `_hosted_budget` (lines 1095–1118), `_fits_reservation` calls in `_run_one_match`
  (line 887) and `_get_invention` (line 936).
- Problem: every run test uses local-only models, so `budget` is always `None` and no test
  ever enters `_hosted_budget` or `_fits_reservation` with a hosted side. The up-front
  whole-run reservation SystemExit, the per-match and per-invention "reservation no longer
  fits" pauses (exit 0), and the KeyRing-over-`read_keys()`-before-`cluster_up` wiring are
  unpinned. Plan review focus #7 pins "a cap the ledger cannot cover must fail before the
  cluster exists" to T4 *and T7*; only the T4 (`cmd_match`) side is tested.
- What goes wrong: `run` exists to play overnight with no watcher. A regression that skips
  a `fits` check would let an unattended hosted run pass the $400 cap — the north star's
  "never passes its spending cap" — with a green suite. The mechanism merged with zero
  tests of its own (#70), so this suite is the only thing that will ever pin it. A test is
  cheap here: `_tmp_budget_ledger` and the `read_keys` monkeypatches already exist in this
  file.
- Why not blocking: #42's done-when and the brief's Tests list are fully met, and the
  behaviour exists in reviewed code; this is a judgment call the Check stage may reject
  against the brief's Tests list.

### 2. The composed recording names and the existence check are unpinned — not BLOCKING

- Place: `tests/test_cli.py` `test_the_grid_invents_one_break_and_replays_it_for_every_oncall_model`
  and `test_a_scripted_entry_plays_once_per_oncall_model`; mechanism at `cli.py`
  `_run_recordings` (lines 760–784), `_existing_recording`, and the check in `cmd_run`
  (lines 1141–1148).
- Problem: this PR's own plan text claims recordings are "named from one timestamp per run
  (`<stamp>-<label>.jsonl` for the invention, `<stamp>-<label>-<oncall>.jsonl` for each
  replay)" and that "every composed name is checked for existence before any cluster" —
  but no test asserts a composed name at all. The grid test asserts only that
  `recording_of(key)` is not None for each on-call, and the scripted test's fake returns
  `Path("composed.jsonl")`. Brief ruling R4 and addition 5's dispatch guard (the invention
  plan's `break_name is None`) are likewise unasserted.
- What goes wrong: a bug in `_run_recordings` that drops the on-call suffix, or passes one
  path where the per-on-call list belongs, would have both on-call matches appending their
  events into a single recording file — the website replay and results recomputation break
  for every free break — while the whole suite stays green. The docs are accurate; only
  the pin is missing.
- Why not blocking: not in the brief's Tests list, not a done-when item.

### 3. Three of the brief's grid branches have no run-level test — not BLOCKING

- Place: `src/pager_duel/cli.py` `_get_invention` lines 974–977 (invention stopped by
  budget → mark interrupted, pause, exit 0), lines 978–983 (warm-up failure, event None →
  mark interrupted, continue to the next entry), lines 932–935 (done invention whose stored
  validation failed → "did not validate", entry skipped on resume).
- Problem: the budget-stop test only exercises the replay path (`fake_replay` returns
  `stopped_by_budget=True`); `fake_invent` never does. No test drives the
  event-None warm-up branch or the resume-of-a-rejected-invention branch. The brief's grid
  section lists all three as behaviour.
- What goes wrong: if the invention's budget-stop branch were changed to `mark_done`, a
  resumed run would skip a break that was never validated and never stored, silently
  dropping the entry from the grid forever; if the warm-up branch marked done, the same
  silent drop. Both would merge green.
- Why not blocking: the engine-level counterparts are tested in `tests/test_match.py`, and
  none is on the brief's Tests list.

### 4. Vacuous equality assertions in the done-when test — not BLOCKING

- Place: `tests/test_cli.py` `test_the_grid_invents_one_break_and_replays_it_for_every_oncall_model`,
  lines asserting `replayed.diff == made[0].diff`, `replayed.alert == made[0].alert`,
  `replayed.event == made[0].event`.
- Problem: `replays[0][1]["invention"]` and `made[0]` are the same object — the fake's
  return value passes through `_play_one` and `_get_invention` untouched — which the
  preceding `is` assertion already proves. The three equality lines can never fail
  independently; they read as stronger than they are.
- What goes wrong: nothing today; the risk is maintenance — someone strengthens or
  "fixes" the identity assertion believing the equality lines carry the guarantee, or the
  lines survive a refactor that broke the real check. The done-when itself is properly
  pinned (identity here, application-and-alert in
  `tests/test_match.py::test_a_replayed_match_applies_the_accepted_break_and_pages_with_its_alert`).

### 5. The scripted test does not pin `recorder_dir`, and the scripted pre-name guards nothing real — not BLOCKING

- Place: `tests/test_cli.py` `test_a_scripted_entry_plays_once_per_oncall_model`;
  mechanism at `cli.py` `_run_recordings` (scripted branch, lines 778–783) and
  `match.play_match` (line 587).
- Problem: the fake captures `kwargs` but the test asserts only plan fields, never
  `recorder_dir == plan.recordings_dir` as the brief's grid requires. Meanwhile the
  pre-composed name for a scripted entry (`<run-stamp>-<label>.jsonl`) is never the name
  `play_match` writes (`<play-time-stamp>-<label>.jsonl`), so the existence check for
  scripted entries checks a file that will never be written; two scripted matches for two
  on-call models also share one pre-name.
- What goes wrong: if `cmd_run` passed the wrong `recorder_dir`, scripted recordings would
  land outside the plan's directory and the milestone/results tooling would not find them,
  with the suite green. The existence-check mismatch is benign today (matches are minutes
  apart, so play-time stamps never collide) but the check gives false assurance for
  scripted entries.

### 6. The plan's `seen` files are not pinned into the fingerprint seed — not BLOCKING

- Place: `tests/test_cli.py` `test_the_fingerprints_seed_from_the_runs_recordings_directory`
  (writes `seen: []`); mechanism at `cli.py` `_match_plan` lines 862–865.
- Problem: the test pins the seed from the run's recordings directory only. The plan text
  (updated in this PR) and the brief say the seed is the run's recordings directory *plus*
  the plan's `seen` files; the `seen` half is asserted nowhere in the run tests.
- What goes wrong: a regression that drops `ctx.run_plan.seen` from the seed list would let
  a resumed run re-page an on-call model against a break that `--seen`-style history says
  is a repeat, and the suite stays green.

### Checked and found sound

- #42's done-when #1 and #2 are each pinned by a real test that drives `cmd_run` with the
  real `RunLedger` under `tmp_path` (the resume tests round-trip the payload through SQLite
  and JSON, so `len(made) == 1` plus the rebuilt Invention's fields is a genuine pin, not a
  fake's echo).
- All fourteen items of the brief's Tests list are present and passing; the `cmd_match`
  tests are untouched and green.
- No state leaks or order dependence: every run test uses its own `tmp_path`, the run
  ledger and budget paths derive from the monkeypatched `REPO_ROOT`, and monkeypatch
  fixtures unwind.
- The docs sync matches the code: plan task 7's free-entry semantics, run-id default and
  recording naming, design §13's run-ledger contents and §11's "the recording is the
  trace" claim all agree with `cli.py`, `ledger.py` and `match.steps_event`
  (model, `prompt_sha256`, tokens, latency are on every recorded step).
- The four review-fix tests (lifecycle `RuntimeError`, duplicate break entry, `cap_usd`
  gate, run-id error) each assert exit code, message content and no-cluster, and none is
  tautological.
- `except SystemExit, ValueError:` at `cli.py:1116` is valid Python 3.14+ (PEP 758),
  confirmed by parsing under this repo's 3.15.0.

RESULT: 6 findings, 0 blocking

## Check


Each finding tested against the working tree (branch feat/run-command).
Method: read the mechanism (`src/pager_duel/cli.py`, `src/pager_duel/match.py`) and the
suite (`tests/test_cli.py`); ran `uv run pytest tests/test_cli.py -q` (66 passed) and
`uv run pytest --ignore=tests/cluster -q` (479 passed, 9 skipped), matching the review's
baseline. For the "no test enters this branch" claims, ran the whole of `tests/test_cli.py`
under a stdlib `sys.settrace` line tracer (scratch pytest plugin under /tmp, deleted after)
recording every executed line of `cli.py`. Line numbers below are the tracer's; the guard
lines the branches test (887, 936, 974, 978, 932, 1102–1104, 1143–1146) were all executed,
so the branches exist and run tests reach them — what is missing is any test driving the
claimed outcomes.

### Finding 1 — the run-level budget gates have no test

CONFIRMED.

- Tracer over the whole `tests/test_cli.py` run: `_hosted_budget`'s body, cli.py:1105–1118
  (reservation sum, `budget.fits`, the SystemExit, `KeyRing(read_keys(), budget)`), never
  executed; only the no-hosted-side early return (1102–1104) runs. The `_fits_reservation`
  pause branches — cli.py:888–889 in `_run_one_match` and 937–938 in `_get_invention` —
  never executed; the `fits` guard lines 887 and 936 did.
- The only run tests naming a hosted model exit at the earlier `_run_entries` gates:
  `test_a_hosted_model_in_the_plan_is_refused_before_the_cluster` (no `--hosted`,
  cli.py:709–712) and `test_a_cap_usd_of_zero_is_refused_naming_the_plan_key` (cap gate,
  cli.py:714–715), both SystemExit before `_hosted_budget` at cli.py:1157.
- Grep of the run section (tests/test_cli.py line 869 onward): no `_budget_ledger` or
  `read_keys` monkeypatch anywhere; those patches exist only in the `cmd_match` tests
  (tests/test_cli.py:403–635). Every played run test uses qwen4-35b and/or gpt-oss-120b,
  both `hosted=False` (models.py:89–90), so `budget` is `None` and `_fits_reservation`
  returns at its `reservation == 0` short-circuit.
- Reachability: a plan with a claude side, `--hosted` and a positive `cap_usd` passes the
  `_run_entries` gates and enters cli.py:1102 onward, so the gap is real, not dead code.
  A regression deleting the fits check or the up-front SystemExit would keep the suite green.

### Finding 2 — composed recording names and the existence check are unpinned

CONFIRMED.

- The only recording assertions in the run section: `ledger.recording_of(key) is not None`
  (grid test) and `ledger.recording_of(key) == "composed.jsonl"` (scripted test — the
  fake's own return value, tests/test_cli.py section line ~417). No test inspects the
  `recording` kwarg's name or asserts a `<stamp>-<label>.jsonl` / `<stamp>-<label>-<oncall>.jsonl`
  composed name from `_run_recordings` (cli.py:760–784).
- The dispatch guard (invention plan's `break_name is None`): grep of the run section shows
  `break_name` asserted only for the scripted plans; the invention plan's `break_name`
  (cli.py:855) is never asserted.
- The existence check's error branch is also unpinned at runtime: tracer shows cmd_run
  1143–1146 executed but 1147–1148 (the "already exists" error and return 1) never executed
  by any test.
- The scenario is reachable: the names are composed per entry per on-call at cli.py:770–776;
  a bug dropping the on-call suffix would pass every current assertion.

### Finding 3 — three grid branches have no run-level test

CONFIRMED.

- Tracer over the whole `tests/test_cli.py` run:
  - invention `stopped_by_budget` (cli.py:975–977): never executed. The guard line 974 is.
    The budget-stop test's `fake_invent` returns `_accepted_invention` (stopped_by_budget
    defaults False, tests/test_cli.py section line ~234); only `fake_replay` returns
    `stopped_by_budget=True`.
  - warm-up failure, event None (cli.py:981–983): never executed. Guard line 978 is. No
    fake returns an Invention with `event=None` (`_accepted_invention` always sets one).
  - resume-of-a-rejected-invention "did not validate" (cli.py:934–935): never executed.
    Guard line 932 and the accepted-payload line 933 are (the resume tests). The rejected
    test covers only the fresh path (cli.py:988–992, one invocation); no test seeds a done
    break_key with a stored rejected payload and re-runs. `test_a_done_invention_with_no_payload_invents_again`
    covers the no-payload gap, a different branch.
- All three branches exist and are reached to their guard lines, so the finding describes
  missing pins on live code, not dead code.

### Finding 4 — vacuous equality assertions in the done-when test

CONFIRMED.

- The pass-through is exact: `fake_invent` appends the Invention to `made` and returns the
  same object; `_play_one` returns `asyncio.run(play(...))` untouched (cli.py:529);
  `_get_invention` returns it as `invented` (cli.py:993); `_run_entry` hands it to
  `_run_replay_match` (cli.py:1061–1068); the play closure passes it as `invention=` to
  `match.play_replayed_match` (cli.py:1036–1046), where the fake captures it in kwargs.
  So `replays[0][1]["invention"]` and `made[0]` are the same object — which the test's own
  passing `is` assertion demonstrates for the two replays.
- Therefore `replayed.diff == made[0].diff`, `replayed.alert == made[0].alert` and
  `replayed.event == made[0].event` are self-comparisons of one object's attributes and
  cannot fail independently of the `is` line. Nothing is wrong today; the lines carry no
  guarantee, as the finding says.

### Finding 5 — scripted test does not pin recorder_dir; the scripted pre-name guards nothing

CONFIRMED.

- `test_a_scripted_entry_plays_once_per_oncall_model` asserts only `plan.oncall_model`,
  `plan.break_name`, `plan.breaker_model` and the ledger's status/`recording_of`
  (the fake's `composed.jsonl`). The fake's kwargs — which carry `recorder_dir`, passed at
  cli.py:1011 — are never asserted.
- Name mismatch confirmed: the scripted pre-name is composed from the run-start stamp,
  one name for the whole entry (cli.py:778–783 — a single-element `per_oncall` list shared
  by every on-call model), while `play_match` composes its own name at play time,
  `recorder_dir / f"{now:%Y%m%dT%H%M%SZ}-{break_label}.jsonl"` (match.py:586–587). The two
  coincide only if a match starts within the same second the run began, so the existence
  check for scripted entries tests a file `play_match` will not write — false assurance,
  and two on-call matches indeed share one pre-name. The finding's "benign today" note
  matches: matches take minutes, so play-time stamps never collide in practice.

### Finding 6 — the plan's `seen` files are not pinned into the fingerprint seed

CONFIRMED.

- The seed is `[*ctx.run_plan.seen, *sorted(recordings_dir.glob("*.jsonl"))]`
  (cli.py:862–865); both halves are live code.
- Every run plan is written with `seen: []` hardcoded: `_write_run_plan` (tests/test_cli.py
  run-section line ~29) and the run-id test's inline plan (section line ~585). No run test
  gives the plan a seen file or asserts one contributes to `fingerprints_seen`, so dropping
  `ctx.run_plan.seen` from the seed list would fail no test.
- The seen half is pinned elsewhere but not for the run: cmd_match's `--seen` at
  tests/test_cli.py:286–288 and `parse_run_plan`'s seen parsing at tests/test_ledger.py:252.
  Neither exercises the run-level wiring the finding names.

RESULT: 6 confirmed, 0 rejected

## Response

The check confirmed all six findings; none blocked. Five are fixed in this pull request,
one half-fixed with the rest filed as an issue. No fix changed behavior — the mechanism
merged in #70 already carried the code under test — so no failing-test-first evidence was
owed; each new test was run against the mechanism as it stands and pins behavior that exists.

- **Finding 1 (budget gates untested) — fixed.** Three tests now drive the hosted paths:
  `test_a_run_whose_cap_cannot_hold_the_reservation_exits_before_the_cluster` (the
  whole-run reservation SystemExit, before any cluster),
  `test_a_match_whose_reservation_no_longer_fits_pauses_the_run` (a mid-run commit that
  leaves the cap unable to hold the next match's reservation pauses the run, exit 0, the
  paused match untouched in the ledger). The invention-side sibling (`cli.py:936`) cannot
  fire in-process — the up-front check already guarantees the whole reservation fits, which
  subsumes the breaker side, and nothing commits between the two — so the reachable gate is
  the per-match one, and that is what the test pins; the sibling stays a guard against
  spending committed by a concurrent match between the two checks. The KeyRing-over-
  `read_keys()` wiring is exercised by the per-match test, which passes a synthetic key ring.
- **Finding 2 (composed names and the existence check unpinned) — fixed.** The grid test
  now asserts the invention's recording is `<stamp>-free-0.jsonl` and each replay's is
  `<stamp>-free-0-<oncall>.jsonl` — distinct per on-call, never one shared file — and the
  invention plan's `break_name is None` dispatch guard.
  `test_an_existing_recording_name_stops_the_run_before_the_cluster` pins the pre-cluster
  existence check with a fixed clock: a name already on disk refuses the run, exit 1, no
  cluster.
- **Finding 3 (three grid branches untested) — fixed.**
  `test_an_invention_stopped_by_budget_pauses_the_run` (the invention's own budget stop is
  marked interrupted, never done; no replay plays),
  `test_a_shop_that_never_warmed_up_leaves_the_entry_to_a_later_run` (event None marks the
  entry interrupted and the run carries on to the next entry, which plays), and the
  rejected-invention test now runs twice: the second run reuses the stored rejected verdict
  ("did not validate", no replay, no second invention) instead of trusting the done key.
- **Finding 4 (vacuous equality assertions) — fixed.** The three self-comparison lines and
  the now-unused `made` list are gone from the done-when test; the `is` assertion that
  actually carries the guarantee stays, and the composed-name assertions (finding 2) now
  carry the rest.
- **Finding 5 (scripted recorder_dir unpinned; scripted pre-name guards nothing) — half
  fixed, half filed.** The scripted test now asserts every `play_match` call receives
  `recorder_dir` equal to the plan's recordings directory. The pre-name mismatch itself is
  a behavior change in `cli.py` (`_run_recordings`' scripted branch composes a run-start
  name that `play_match` never writes), so it does not belong in this tests-and-docs pull
  request at its size ceiling: filed as issue #72 for its own pull request, failing test
  first. It is benign today — matches take minutes, so play-time stamps never collide.
- **Finding 6 (`seen` files unpinned into the seed) — fixed.**
  `test_the_fingerprints_seed_from_the_runs_recordings_directory_and_seen_files` now gives
  the plan a seen file with a second passing break and asserts both fingerprints seed the
  repeat rule, pinning the `[*run_plan.seen, *recordings_dir.glob(...)]` wiring whole.

Suite after the fixes: `uv run pytest tests/test_cli.py -q` → 71 passed (was 66);
`uv run pytest --ignore=tests/cluster -q` → 484 passed, 9 skipped (was 479).
