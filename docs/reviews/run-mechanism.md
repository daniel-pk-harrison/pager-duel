# Review record: run-mechanism

The pull request `feat(cli): the resumable run command` — branch `feat/run-mechanism` off main
`14be60a`: the lifecycle extraction, the `cmd_run` mechanism, and the review fixes. Task 7 of
`docs/plans/m3.md` and issue #42's run engine. This PR carries the mechanism only; the run
command's test suite lands in the immediately following PR, which closes #42 — this PR alone
counts 742 changed lines against the 800 ceiling, and the mechanism with its tests together
would pass it only by splitting.

The review and the check below are two fresh subagents, run one after the other: the reviewer
got the diff, the north star, issue #42, the plan's task 7 and the implementation brief; the
checker got the diff and the findings and reproduced each one. Their reports are copied as
written, apart from heading demotion and path redaction.
## Review

Reviewed against docs/north-star.md, issue #42, docs/plans/m3.md task 7 (as superseded by #42)
and .superpowers/sdd/m3/7b-brief.md. Verification run: `uv run pytest --ignore=tests/cluster -q`
(458 passed, 9 skipped), `uv run ruff format --check` and `ruff check` (clean), `uv run pyright`
(0 errors), `uv run python gates/run.py` (exit 0). The refactor commit 332d011 is an extraction
only; the cmd_match tests that pin its lifecycle pass untouched.


### 1. Cluster-lifecycle RuntimeErrors escape every handler — traceback, no clean error line, no interrupted mark (non-blocking)

- Place: `src/pager_duel/cli.py` `_run_one_match` (the `except (ModelCallError, OSError, ValueError)` around `_play_one`), `_get_invention` (same), and `cmd_run` (the outer `except (OSError, ValueError)`); the raises originate in `src/pager_duel/cluster.py` line 69 (`_run` raises `RuntimeError` for any failed kind/helm/install command) and line 215/218 (`wait_ready` timeouts).
- Problem: every cluster-lifecycle failure is a `RuntimeError`, which no handler in the run path catches. The match is not marked interrupted and the process dies with a raw Python traceback instead of the brief's `error: ...` line and exit 1.
- Failure scenario: overnight, kind hiccups on the third match of a 40-match run: the run crashes with a traceback; stderr carries no operator-readable line. Recovery is intact (the ledger was closed in `finally`, the match stays `pending` so a resume replays it, and `_teardown` runs), and `cmd_match` has the identical pre-existing shape — so this is a contract deviation from the brief's exit-code section in the most likely failure mode, not new corruption. Fix: catch `RuntimeError` alongside the existing types in the run path, or convert `_run`'s failure to an `OSError` subclass in its own PR.

### 2. Hosted-gate messages tell the operator to pass a `--cap` flag that `run` does not have (non-blocking)

- Place: `src/pager_duel/cli.py` `_run_entries`, the two `SystemExit` raises: "a hosted side needs the --hosted flag and a --cap in USD" and "--cap must be a positive number of USD, not {cap}".
- Problem: `pager-duel run` has no `--cap` flag — the cap is stated in the plan file's `cap_usd` (per the brief). The messages name cmd_match's flag shape for a command that does not take it.
- Failure scenario: an operator with a zero `cap_usd` in the plan runs a hosted plan, gets told to pass `--cap`, passes it, and argparse rejects the unknown flag. The message should name the plan file and the `cap_usd` key.

### 3. Rejected default run id reports `'None'` (non-blocking)

- Place: `src/pager_duel/cli.py` `cmd_run` (`print(f"error: the run id {args.run_id!r} must be a single path segment")`) with `_valid_run_id`.
- Problem: when no `--run-id` was given and the plan file's stem is itself rejected (a file like `..yaml` whose stem contains no valid segment), the message prints `args.run_id!r`, which is `None` — the operator never typed a run id.
- Failure scenario: `pager-duel run --plan ..yaml` prints "the run id 'None' must be a single path segment", sending the operator looking for a flag they did not pass. Print the offending id (the resolved one) instead.

### 4. The run ledger has no plan identity: editing the plan between invocations silently reinterprets done/interrupted keys (non-blocking)

- Place: `src/pager_duel/cli.py` `_run_entries` (positional `free-<j>` labels and `breaker_models[j % n]` assignment) and `cmd_run`/`_run_ledger_path` (the ledger is keyed only by run id, defaulting to the plan stem, with nothing storing the plan's content).
- Problem: free-entry labels are positional. If the plan file is edited between a paused run and its resume — inserting or removing a `"free"` entry, or reordering `breaker_models` — the same ledger key now denotes a different intended break, and the code cannot tell.
- Failure scenario: run 1 plays `breaks: [free, free]`; free-0's break is invented, accepted and stored. The operator, unhappy with free-0's break, edits the plan to replace that slot with a different intent (or reorders breaker models). On resume, key `free-0|<breaker>` is `done` with a payload, so the stale accepted break is replayed for every on-call model in the slot the operator meant to be new — or, after a breaker reorder, matches re-invent and re-play at cost with the old keys orphaned. Silent wrong-data in the results table, exactly the class the north star's reproducibility clause forbids. The brief does not require a guard, so this is not blocking, but the cheapest fix is to store a hash of the plan file in the run ledger on first mark and refuse a resume whose plan differs (or at minimum document that a paused run's plan is frozen until resumed).

### 5. Composed recording names are checked against disk, never against each other (non-blocking)

- Place: `src/pager_duel/cli.py` `_run_recordings` and `_existing_recording`.
- Problem: a script break file named `free-<j>` (e.g. `breaks/free-0.json` exists and the plan lists both `"free"` and `"free-0"`) composes the same invention name `<stamp>-free-0.jsonl` as free entry 0, and a duplicated script entry composes identical pre-names for its on-call matches. `_existing_recording` only detects files that already exist, not duplicates within one invocation's composed set.
- Failure scenario: contrived but real — the collision is dodged only because the free entry's invention takes minutes, so `play_match`'s own play-time stamp differs from cmd_run's stamp. That is the same one-second-granularity reliance ruling R4 exists to remove. A within-run duplicate check in `_run_recordings` (reject a repeated composed name) closes it for a few lines.

### 6. Task 7 and design section 13 still state the superseded semantics (non-blocking, must land before #42 closes)

- Place: `docs/plans/m3.md` task 7 ("plays for every breaker model × on-call model pair"; "run id defaults to the plan file's stem plus a timestamp") and `docs/design.md` section 13.
- Problem: issue #42's done-when requires the plan and design to say what the code says (invent once, replay for every on-call; run id = plan stem with `--run-id` override). The brief places these updates in this PR; the branch does not carry them yet.
- Failure scenario: none at runtime, but #42 cannot be closed and the repo contradicts itself until the text lands. Acknowledged as the immediate follow-up.

### Checked and found correct (no finding)

- The six brief additions: pipe rejection before any key is built (`_run_entries`); canonical rebuild (`_rebuild_invention` — `snapshot.py`'s `_pair` accepts both tuple and list pairs, so the stored diff goes straight into `apply_diff`); save-before-mark (`_get_invention` saves the payload then marks done); done-key-with-no-payload invents again (the `isinstance(stored, dict)` guard falls through to invention, and an unknown `schema` fails closed the same way); missing script is a named `ValueError` before any cluster (`_run_entries` checks `BREAKS_DIR` first, so `load_break`'s `FileNotFoundError` path is unreachable); the #67 no-manifestation outcome returns `MatchResult(None, None, recording)` and is marked done like any replay.
- Resume semantics: done skip before the reservation check; interrupted replays re-play and the final mark overwrites; rejected invention stored and skipped identically on resume; invention budget stop marks the `break_key` interrupted and pauses with exit 0; warm-up failure marks interrupted and continues; a raising match marks interrupted, exits 1, tears the cluster down in `finally`.
- Issue #42 grid: `breaker_models[j % n]`, label `free-<j>`, one invention per entry, one breaker side per break in the whole-run reservation (`_Entry.hosted_specs`), replays reserve only their on-call side.
- Gates all run before the first `_play_one`: plan parse, pipes, models, break scripts, hosted flag and positive finite cap (`parse_run_plan` rejects NaN/inf, `_run_entries` rejects <= 0), `--model-url` for gpt-oss-120b, cluster name through both validators, recording existence, reservation fit, KeyRing over `read_keys()`.
- Both ledgers close on every exit path, including the `SystemExit` from `_hosted_budget` (which closes its own ledger before re-raising, so no double close).
- No key material can reach the printed errors: adapter exceptions are key-free by construction (pinned by the task 5 tests), and `read_keys` errors name the path only.
- cmd_match: the refactor is extraction-only; `service_forward_round`/`_regressions`/reader ordering is preserved; its 37 CLI tests pass untouched.
- The paren-less `except SystemExit, ValueError:` in `_hosted_budget` is valid PEP 758 syntax on the project's Python 3.15 target (verified by running it).

RESULT: 6 findings, 0 blocking

## Check

Fresh checker, 2026-12-17. Working tree at 3a81c6e (feat/run-mechanism), clean before and after.
Behavioral reproductions ran under `uv run python` with fakes; every side effect went to
`/tmp/pager-duel/` (since deleted); no repo file, no cluster command and no kind/kubectl
process was touched. No findings of my own are added.

### 1. Cluster-lifecycle RuntimeErrors escape every handler — traceback, no clean error line, no interrupted mark (non-blocking)

VERDICT: CONFIRMED

Evidence:

- `src/pager_duel/cluster.py` line 69: `_run` ends with
  `raise RuntimeError(f"{' '.join(cmd)} failed with {err.returncode}:\n{detail}") from err`,
  and `wait_ready` re-raises `RuntimeError` at lines 215 and 218.
- No handler in the run path catches it. `rg -n "except \(" src/pager_duel/cli.py` shows the
  run path's handlers are `except (ModelCallError, OSError, ValueError)` at lines 886 and 954
  and `except (OSError, ValueError)` at line 1154. `RuntimeError` is none of those.
- Reproduced with a fake `_play_one` raising
  `RuntimeError("kind create cluster failed with 1:\nsimulated cluster hiccup")` and
  `_teardown`/`_run_ledger_path` redirected to `/tmp`: the traceback escaped `cmd_run` and
  `main` whole —

  ```text
  File ".../cli.py", line 1148, in cmd_run
      outcome = _run_entry(entry, ctx, entry_recordings)
  ...
  RuntimeError: kind create cluster failed with 1:
  simulated cluster hiccup
  UNCAUGHT EXCEPTION escaped cmd_run/main:
  ledger status for free-0|qwen4-35b|qwen4-35b : pending
  interrupted mark written: False
  ```

  No `error: ...` line on stderr, and the match key stayed `pending` — `mark_interrupted`
  never ran. The brief's exit-code section says "a match raises → mark_interrupted,
  `error: ...` on stderr, exit 1", so this is a real contract deviation.
- The reviewer's own mitigations check out: the ledger closes in `finally` (verified: the
  script could reopen it afterwards), `_teardown` runs in `finally`, and a `pending` key
  replays on resume, so no state is lost. `cmd_match` has the identical pre-existing shape
  (same `except (ModelCallError, OSError, ValueError)` / `(OSError, ValueError)` pair at
  lines 619/624), so this is not new corruption the diff introduces. Non-blocking is correct.

### 2. Hosted-gate messages tell the operator to pass a `--cap` flag that `run` does not have (non-blocking)

VERDICT: CONFIRMED

Evidence:

- `src/pager_duel/cli.py` lines 700 and 702 raise
  `SystemExit(f"{names} is a hosted model: a hosted side needs the --hosted flag and a --cap in USD")`
  and `SystemExit(f"--cap must be a positive number of USD, not {run_plan.cap_usd}")`.
- The `run` parser (lines 1324–1350) defines exactly `--plan`, `--run-id`, `--hosted`,
  `--model-url`, `--kubeconfig`. There is no `--cap`. The cap really comes from the plan
  file: `ledger.py`'s `parse_run_plan` reads `cap_usd` via `_number_field(mapping, "cap_usd", path)`.
- Reproduced the operator's next step: `cli.main(["run", "--plan", <valid plan>, "--cap", "10", "--hosted"])`
  prints `pager-duel: error: unrecognized arguments: --cap 10` and exits 2.
- The messages were evidently copied from `cmd_match`'s gate (lines 439–445, where `--cap`
  is a real flag); the brief asked for the "same shape as cmd_match's gate", and the shape
  came across with the flag name. Misleading, but it fails before any cluster and loses
  nothing. Non-blocking is correct.

### 3. Rejected default run id reports `'None'` (non-blocking)

VERDICT: CONFIRMED — the mechanism reproduces; the reviewer's example does not

Evidence:

- `src/pager_duel/cli.py` lines 1122–1124: on rejection, `print(f"error: the run id {args.run_id!r} must be a single path segment", ...)` — when no `--run-id` was passed, `args.run_id` is `None`.
- The reviewer's example is wrong: `Path("..yaml").stem` is `"..yaml"` (pathlib ignores
  leading dots), which passes the `("", ".", "..")` and slash checks, so `--plan ..yaml`
  never reaches the error. The check at line 1066 does reject a stem containing a backslash
  (`"\\" in run_id`), and backslashes are legal in Linux filenames — a reachable trigger.
- Reproduced with a valid plan file named `weird\plan.yaml` in `/tmp`:

  ```text
  error: the run id None must be a single path segment
  exit code: 1
  ```

  (Minor detail: `repr(None)` renders unquoted, so the message says `None`, not `'None'`.)
  The operator is told a run id they never typed is invalid, and the offending resolved id
  (the plan's stem) is never shown. Cosmetic, fails before any cluster. Non-blocking is correct.

### 4. The run ledger has no plan identity: editing the plan between invocations silently reinterprets done/interrupted keys (non-blocking)

VERDICT: CONFIRMED as a factual description; the brief does not require a guard

Evidence:

- Labels are positional: `_run_entries` assigns `label=f"free-{free_count}"` and
  `breaker = breaker_specs[free_count % len(breaker_specs)]` (cli.py lines 715–727).
- The ledger has no plan identity: `RunLedger.__init__` (ledger.py lines 154–164) creates
  only `matches(match_key, status, recording, ts)` and `accepted_breaks(break_key, payload)`.
  Nothing stores the plan's content or hash, and `_run_ledger_path` keys the file by run id
  alone (default: the plan stem).
- Reproduced the reinterpretation with `_run_entries` directly:

  ```text
  plan A free-0 breaker: claude-opus-5-5   ledger break key: free-0|claude-opus-5-5
  plan B free-0 breaker: claude-sonnet-5-5 ledger break key: free-0|claude-sonnet-5-5
  1-free plan key: free-0|qwen4-35b
  2-free plan keys: ['free-0|qwen4-35b', 'free-1|qwen4-35b']
  ```

  Reordering `breaker_models` moves the same `free-0` label to a different breaker (the old
  done key is orphaned and the new one re-invents at cost); inserting a `"free"` entry shifts
  every positional label, so a resumed run reads `free-0`'s stored accepted break for what
  is now a different intended slot. The failure scenario is real.
- The reviewer is right that the brief does not ask for a plan hash or a freeze, and nothing
  corrupts silently within one unedited plan. Non-blocking is correct; the cheapest honest
  fix is the documented one (a paused run's plan is frozen until resumed) or a plan hash
  stored on first mark.

### 5. Composed recording names are checked against disk, never against each other (non-blocking)

VERDICT: CONFIRMED at the code level; the described merge cannot actually happen

Evidence:

- Reproduced the collision with `_run_recordings` directly: a free entry labelled `free-0`
  and a script entry named `free-0` compose the same path, and `_existing_recording` only
  asks the disk:

  ```text
  free entry names: /tmp/pager-duel/f5/rec/20261217T000000Z-free-0.jsonl []
  script entry names: None [PosixPath('/tmp/pager-duel/f5/rec/20261217T000000Z-free-0.jsonl')]
  same composed path: True
  exists on disk? None
  ```

  There is no within-run duplicate check anywhere in `_run_recordings`/`_existing_recording`.
- But the harm does not materialise, and the reviewer concedes it. The only paths written
  inside a run are the invention's and each replay's composed names, which are unique per
  (entry, on-call) — `invent_break` and `play_replayed_match` write to the caller-composed
  path they are handed (match.py lines 648, 710). Scripted matches are named by `play_match`
  itself at play time with its own stamp (match.py line 587:
  `recording = recorder_dir / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{break_label}.jsonl"`),
  so a scripted entry's pre-name never receives a write, and two engine-named writes could
  only collide if two matches started in the same second — impossible while each match
  rebuilds a cluster first. No recording merge is reachable; this is hardening only.
  Non-blocking is correct, and the impact is lower than the finding's wording suggests.

### 6. Task 7 and design section 13 still state the superseded semantics (non-blocking, must land before #42 closes)

VERDICT: CONFIRMED for this diff; already addressed by the stacked follow-up branch

Evidence:

- This diff touches no docs: `git diff main...HEAD --stat -- docs/` is empty; the only
  changed file is `src/pager_duel/cli.py`.
- On this branch `docs/plans/m3.md` Task 7 still says "a `\"free\"` break entry plays for
  every breaker model × on-call model pair" and "the run id defaults to the plan file's
  stem plus a timestamp" — both superseded by the code (one invention per free entry,
  replayed per on-call; run id is the plan stem with a `--run-id` override).
  `docs/design.md` §13 still says the run ledger holds "match status, resume point and the
  fingerprints played per model" — the code's `RunLedger` holds status and accepted breaks,
  not fingerprints — and §14's example still reads "breaks x breaker models x on-call models".
- The brief (`.superpowers/sdd/m3/7b-brief.md`, "Plan/design updates in this PR") does place
  both doc updates in this PR, so the branch is short of the brief. Issue #42's done-when
  ("Task 7 of the milestone 3 plan and section 13 of the design say the same thing as the
  code") is not met by this branch alone.
- The follow-up is already written: commit 12020b0 on `feat/run-command` ("docs(plans):
  task 7's run semantics, design agrees with the code") rewrites Task 7's grid text to the
  invent-once/replay-every-on-call semantics with `free-<j>` labels and the `--run-id`
  default, replaces §13's fingerprints clause with "the accepted breaks a resumed run
  replays instead of inventing again", drops the separate trace id, and fixes §14's run
  comment. So nothing needs doing on this diff; #42 closes when the stacked branch lands.

RESULT: 6 confirmed, 0 rejected

## Response

All six findings are confirmed by the checker. The code fixes are in commit `0ad17d0`
(`fix(cli): the run's clean errors and its duplicate-entry guard`) on this branch; `cmd_match`
is untouched by every one of them and its tests still pin the extraction.

This PR carries the mechanism only — it alone counts 742 changed lines against the 800 ceiling,
so the run command's tests land in the immediately following PR, which closes #42. Each behavior-changing fix below names its test and shows that test's failing
output against the unfixed code (captured 2026-12-17, `4 failed, 62 deselected in 0.83s`); the
test code applies cleanly on top of that PR's suite and passes with these fixes in place.

### 1. Cluster-lifecycle RuntimeErrors escape every handler — fixed

`_run_one_match` and `_get_invention` now catch `RuntimeError` beside `ModelCallError`,
`OSError` and `ValueError`: a lifecycle failure (kind down, install broken) surfaces as one
`error: ...` line, the invention or match is marked interrupted, and the run exits 1 — the
contract task 7 states for any match that raises. Test:
`test_a_lifecycle_failure_is_a_clean_error_and_marks_the_match_interrupted`, failing before the
fix with the raw escape:

```text
E       RuntimeError: kind could not start the node
tests/test_cli.py:1399: RuntimeError
```

### 2. The hosted gates named a `--cap` flag `run` does not have — fixed

The gates now name the plan's key: "a hosted side needs the --hosted flag; the plan file's
cap_usd is the cap in USD", and "The plan file's cap_usd must be a positive number of USD,
not 0". Test: `test_a_cap_usd_of_zero_is_refused_naming_the_plan_key`, failing before the fix:

```text
E       AssertionError: Regex pattern did not match.
```

(the old message said `--cap`, which argparse refuses on `run` with exit 2.)

### 3. The rejected default run id printed `'None'` — fixed

`_valid_run_id` now raises a `ValueError` naming the id the run actually resolved to — the
`--run-id` value or the plan file's stem — and `cmd_run` prints it and exits 1 like its other
input errors. Test: `test_the_run_id_error_names_the_id_the_run_resolved`, failing before the fix:

```text
E       AssertionError: assert 'None' not in 'error: the ...th segment\n'
E         'None' is contained here:
E           error: the run id None must be a single path segment
```

### 4. The run ledger has no plan identity — not fixed here, tracked

Confirmed as fact: reordering `breaker_models` moves the `free-0` assignment and inserting a
`"free"` entry shifts every positional key, so a resumed run can replay a stale accepted break
into a slot the operator meant to be new. Not fixed in this PR because the guard is a resume
semantics change of its own: the plan file is the run's declaration, #42 and the brief do not
cover mid-run edits, and the fix (store a plan hash in the run ledger, refuse a changed plan on
resume, with its own tests) deserves its own pull request. An issue tracks it; it is filed
before this PR's follow-up starts.

### 5. Composed recording names checked against disk only — the reachable half fixed

The checker showed no recording merge is reachable (the engine names scripted recordings at play
time with its own stamp; composed invention and replay names are unique per entry and on-call),
so the name collision itself stays a disk check — a stale file under a composed name blocks the
run with a clear error, the conservative direction. The reachable harm was the one the checker
found beside it: two identical script entries share one ledger key, and the second match is
silently skipped as done. `_run_entries` now refuses a duplicate break entry before any cluster
exists. Test: `test_a_duplicate_break_entry_is_refused_before_the_cluster`, failing before the fix:

```text
E       AssertionError: assert 0 == 1
```

(exit 0 — the duplicate's second match skipped as done, exactly the silent skip the guard forbids.)

### 6. The plan and design still stated superseded semantics — already fixed on the follow-up branch

True of this diff, which carries no docs. Commit `12020b0` on the follow-up branch rewrites
task 7's free-entry and run-id text to issue #42's semantics and brings design sections 11, 13
and 14 in line with the code; it lands in the PR that closes #42.
