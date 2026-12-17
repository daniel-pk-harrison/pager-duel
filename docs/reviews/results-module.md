# Review record: results-module

PR for milestone 4, task 1 (`results.py` and `pager-duel results`), branch
`feat/results-module`, commit 32f4d2f, reviewed 2026-12-17 through the project
review loop: a fresh reviewer subagent, then a fresh checker subagent. Their
reports are copied below without editing; the Response records what was fixed.

## Review

Branch `feat/results-module`, commit `32f4d2f`, diff `.superpowers/sdd/m4/task-1-package.md`.
Reviewed against `docs/north-star.md`, the task brief and the repo at the commit.

### What was checked, and how

- **Spec compliance.** `Outcome`, `MatchSummary` (frozen, slots, the seven pinned field names),
  `summarize_recording`, `summarize_recordings`, `grid`, `wilson` (default z) and `render_tables`
  all exist with the pinned signatures and names. Classification order is verdict → refused break
  (`validation.passed is False`) → abandoned, exactly as pinned, including the strict `is False`.
  `id` is the file stem; `ts`/`break_name`/`breaker_model`/`oncall_model` come from the `match`
  event; `steps` is `len(steps)` summed over all `steps` events. `summarize_recording` raises
  `ValueError` naming the path when there is no `match` event; `summarize_recordings` walks
  `sorted(recordings_dir.rglob("*.jsonl"))`, skips those files, and sorts by `(ts, id)` descending.
  Grid value keys are the six pinned counts; `valid_breaks` = attempts − refused. The CLI parser,
  help text, `--recordings` default, `cmd_results`, and `_COMMANDS` registration match Step 4
  exactly, with no `_add_shared`. `render_tables` prints the match table (id, ts, break, breaker,
  on-call, outcome, steps) and the grid table with the on-call win rate over decided matches only,
  `—` for undecided pairs, per the ruling.
- **Correctness against the real recordings.** I extracted `match`, `break` and `verdict` events
  from all twelve committed files by hand: eleven matches (m1: won; m2 attempts 1–4 and 6: refused,
  attempt 5: lost; m3: won, lost, refused, refused) plus the probe, which has only schema and steps
  events. `uv run pager-duel results` from the repo root prints exactly those outcomes, eleven rows,
  five grid rows, one `—` (the claude-sonnet-5-5/qwen4-35b pair with only refusals), and counts
  beside every percentage.
- **Wilson edge behaviour, verified numerically.** With the brief's literal formula, `wilson(10, 10)`
  returns `hi = 0.9999999999999999`, so the brief's own pinned assertion `hi == 1.0` fails against
  the literal formula; `wilson(0, 100)` returns `lo = 3.47e-18`. The implementation's epsilon snap
  makes both endpoints exact where the true Wilson bounds are exactly 0 and 1. See Finding 1.
- **Repo rules.** Diff touches only the five files the task names (plus the expected plan ticks);
  `git diff 607b759 32f4d2f -- recordings/` is empty; nothing in the diff is on `gates/protected.txt`;
  the commit title matches the plan's Step 5 message and ends with `Assisted-by: Qwen4-35B-A3B`;
  no private paths or machine details in the new files.
- **Commands run, all green.** `uv run pytest tests/test_results.py tests/test_cli.py -q` →
  `85 passed in 2.14s`. `uv run pytest --ignore=tests/cluster -q` → `502 passed, 9 skipped in 46.69s`.
  `uv run python gates/run.py` → exit 0 (no_home_paths, recording_schema, recording_validation,
  strict_types). `ruff format --check` → `138 files already formatted`; `ruff check` → `All checks
  passed!`; `pyright` → `0 errors, 0 warnings, 0 informations`.
- **Test quality.** The tests are the brief's sketches, kept behavior-only: real recordings for won
  and refused, a synthetic file for abandoned, the probe for the `ValueError`, direct summaries for
  the grid cell, the endpoint assertions for Wilson, and the directory walk. The added
  `ValueError`-names-the-probe test pins a rule the brief states but the sketch did not test — good.
  The CLI tests cover exit 0, one row per pair, the word `refused`, and the empty directory. No test
  asserts internal calls.

### Findings

### 1. `wilson` deviates from the brief's pinned formula by an epsilon snap — nit, does not block

`src/pager_duel/results.py`, the `wilson` return: the brief pins
`(max(0.0, centre - half), min(1.0, centre + half))`, but the code snaps bounds within `1e-12` of an
endpoint to exactly `0.0`/`1.0`. This is a real deviation from the pinned text, but the brief's
formula and the brief's pinned endpoint test contradict each other: I computed the literal formula
and `wilson(10, 10)` gives `hi = 0.9999999999999999`, failing `assert hi == 1.0`; the mathematically
true Wilson bound there is exactly 1.0 (and 0.0 at zero wins), so the snap is closer to the truth
than the literal formula. The deviation is documented in a code comment, cannot move any bound by
more than `1e-12`, and keeps the interval inside `[0, 1]` (Review Focus item 5 holds). The checker
should confirm the deviation is accepted rather than "fixed" back into a failing test.

### 2. `summarize_recordings` parses every file twice — nit, does not block

`src/pager_duel/results.py`, `summarize_recordings`: it calls `read_events` once to test for a
`match` event, then `summarize_recording` calls `read_events` again on the same path. Twelve small
files make this invisible, and milestone 5's runs may hold a few hundred; each file is still small
JSONL, so this is a nicety, not a defect. Refactoring would risk the pinned two-function split
(task 2 imports both), so leaving it is defensible.

### 3. The CLI grid-row test parses output by splitting on `"grid\n"` — nit, does not block

`tests/test_cli.py`, `test_results_prints_a_row_per_model_pair`: `out.split("grid\n", 1)[1]` and
dropping lines starting with `breaker` works today (verified: 5 rows, 5 pairs) but silently misparses
if a recording id or break name ever contains the literal word `grid` on its own line, or a model
named `breaker...`. The risk is remote and the test asserts the behavior the brief pins (one row per
pair, `refused` present, exit 0). Not worth changing for its own sake.

No blocking findings.

APPROVE

## Check

Branch `feat/results-module`, commit `32f4d2f`. Findings from `.superpowers/sdd/m4/task-1-review.md`, tested against the code, the task brief and the committed recordings. No findings of my own; none added.

### 1. `wilson` deviates from the brief's pinned formula by an epsilon snap — nit, does not block

The deviation is real and every number the review cites checks out.

- The code (`src/pager_duel/results.py`, `wilson` return) snaps: `return (0.0 if lo < 1e-12 else lo, 1.0 if hi > 1 - 1e-12 else hi)` after the brief's `max(0.0, ...)` / `min(1.0, ...)` clamp.
- I computed the brief's literal formula by hand in a script (same z, d, centre, half): `wilson(10, 10)` gives `hi = 0.9999999999999999`, so the brief's own pinned assertion `assert hi == 1.0` (kept verbatim at `tests/test_results.py` line 62) fails against the literal formula. The implementation returns `hi = 1.0`.
- `wilson(0, 100)` under the literal formula gives `lo = 3.469446951953614e-18` (the review's "3.47e-18"); the implementation returns `0.0`. The other pinned cases agree between formula and implementation (`wilson(0, 10)` lo is already `0.0` via the clamp, `wilson(1, 2)` identical to 16 digits, `wilson(0, 0)` handled by the `total == 0` branch).
- The true Wilson bound at all-wins is mathematically exactly 1 (and 0 at zero wins): at p = 1, `centre + half = (1 + z²/2n + z·z/2n) / (1 + z²/n) = 1`. The snap is closer to the truth than the literal float arithmetic.
- The snap is documented in the code comment, moves a bound by less than `1e-12`, and keeps the interval inside `[0, 1]` (Review Focus item 5 holds — verified for `(0, 0)`, `(0, 100)`, `(10, 10)`, `(1, 2)`).

Forced or chosen: forced. The brief pins the formula and the endpoint test, and the two contradict each other at the all-wins endpoint (proven above), so no implementation can satisfy both. The implementer's choice — snap instead of changing the pinned assertion — keeps the brief's test verbatim and lands on the mathematically exact bound. The deviation should be accepted, not "fixed" back into a failing test.

CONFIRMED

### 2. `summarize_recordings` parses every file twice — nit, does not block

The double parse is real. `summarize_recordings` (`src/pager_duel/results.py`) calls `read_events(path)` once to test for a `match` event, then `summarize_recording(path)` calls `read_events(path)` again on the same file; `read_events` in `src/pager_duel/recording.py` opens and JSON-parses the file on every call with no caching.

Verified empirically by wrapping `read_events` with a counter and running `summarize_recordings(Path("recordings"))`: 12 files parsed, 11 summaries, every file parsed exactly 2 times.

CONFIRMED

### 3. The CLI grid-row test parses output by splitting on `"grid\n"` — nit, does not block

The test does what the finding says. `tests/test_cli.py`, `test_results_prints_a_row_per_model_pair`: `grid_section = out.split("grid\n", 1)[1]` and rows filtered by `not line.startswith("breaker")`.

Verified it works today: `cli.main(["results"])` exits 0; exactly one output line is the bare word `grid`; the split yields 5 row lines for 5 model pairs; `uv run pytest tests/test_results.py tests/test_cli.py -q` → `85 passed in 2.13s`. The brittleness premise is also accurate: an id or break name producing a bare `grid` line earlier in the output would split at the wrong place, and a breaker model name starting with `breaker` would have its grid row dropped by the filter — both hypothetical with the current committed recordings, and the finding itself rates the risk remote and does not block.

CONFIRMED

### Counts

3 confirmed, 0 rejected. No blocking findings; the review's APPROVE stands on its own terms.

## Response

The checker confirmed all three findings; all three are nits and none blocks the merge. One gets a fix, two are documented as left.

- **Finding 1 (Wilson epsilon snap):** accepted, and the plan now says so. The reviewer's own computation confirms the plan's literal formula contradicts its pinned endpoint test — `wilson(10, 10)` yields `0.9999999999999999` under IEEE floats while the true Wilson bound is exactly `1.0` — and the reviewer asked the checker to confirm the deviation is accepted rather than "fixed" back into a failing test. The fix therefore lands in the plan text: the Wilson paragraph in `docs/plans/m4.md` now pins the snap rule (bounds within `1e-12` of `0.0` or `1.0` snap to the endpoint) with its reason, so plan and code agree. No code change.
- **Finding 2 (`summarize_recordings` parses each file twice):** left, with the reason written down. The two-function split is the interface task 2's export pins and imports; folding the pre-check into `summarize_recording` would move skip logic into the export or change a pinned signature, for a cost the reviewer measured as invisible at twelve small files. The implementer's report names this exact spot as where to fold it if milestone 5's recordings make the export slow.
- **Finding 3 (CLI grid test splits on `"grid\n"`):** left, with the reason written down. The reviewer judged the misparse risk remote — it needs a recording id or break name containing the literal word `grid` on its own line, or a model named like the header — and the test asserts the behavior the plan pins: one row per pair, `refused` present, exit 0. Changing the test for remote robustness alone would add churn without changing what it proves.
