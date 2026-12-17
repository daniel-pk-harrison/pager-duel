# Review record: site-export

Milestone 4, Task 2: the site export (`src/pager_duel/site.py`) and the `pager-duel site export` command.
Two fresh subagents ran the review loop: one reviewed the diff, one checked each finding against the tree.
The Response records what the controller fixed and why.

## Review


Scope: `src/pager_duel/site.py`, the `site`/`export` CLI wiring, `tests/test_site.py`,
`tests/test_cli.py`, the `.gitignore` addition, and the plan ticks. Diff read from
`.superpowers/sdd/m4/task-2-package.md`; the tree read directly at `3e719fb`.

### What was checked, and how

- **Spec compliance, item by item**, against the brief's exact shapes:
  - `index.json`: `{"version": 1, "matches": [{id, ts, break, breaker_model, oncall_model,
    outcome, steps}]}`, newest first in `summarize_recordings` order. Verified against a real
    export: keys, order and newest-first `ts` all match.
  - `matches/<id>.json`: `{"id", "events"}` with the recording's events parsed in file order.
    Verified byte-for-byte: for all 11 summaries, the exported `events` equal
    `recording.read_events` of the source file (`read_events` returns `list[dict]`, so this is
    the parsed events, not a re-stringification).
  - `results.json`: `{"version": 1, "rows": [...]}` with the pinned 11 keys per row in the
    pinned order, one row per grid key, sorted by `(breaker, oncall)`, `win_rate`/`win_rate_low`/
    `win_rate_high` = `null` when `won + lost == 0`, `round(x, 4)` otherwise. Verified against a
    real export by recomputing every row independently from task 1's `grid` and `wilson`:
    counts, rates and bounds all agree, including the two refused-only/undecided rows carrying
    `null` and the `round(wilson(0,1)) == 0.7935` bound.
  - `json.dumps(..., indent=2)` + trailing newline: confirmed by inspecting the file bytes
    (file ends `}\n`), single `_write_json` helper.
  - `export` returns every written path sorted: `return sorted(written)`. Present.
  - CLI: nested `site` subcommand with `add_subparsers(dest="site_command", required=True)`,
    `export` with `--recordings` defaulting to `Path("recordings")` and `--out` defaulting to
    `Path("site/public/data")`; `cmd_site` dispatches via `_SITE_COMMANDS` mirroring
    `_CLUSTER_COMMANDS`; `"site"` registered in `_COMMANDS`. All present at
    `src/pager_duel/cli.py:1277-1287, 1441-1448, 1469-1478`.
  - `.gitignore`: `site/public/data/` added under the `# Website` section, line 11.
  - Both commits end with `Assisted-by: Qwen4-35B-A3B` (checked with `git log`).
- **Real export**: `uv run pager-duel site export --out /tmp/pager-duel/review-export-1`
  wrote 13 files (index + results + 11 matches); the probe was skipped; `git status
  recordings/` after the run is clean, so nothing was written inside `recordings/`.
- **Stem→path mapping**: `site.py` builds `{path.stem: path}` from
  `sorted(recordings_dir.rglob("*.jsonl"))`. All twelve stems are unique today (m1, m2, m3 and
  the probe's top-level file), so every summary resolves to its own file. See finding 1.
- **Test runs** (from the repo root): `uv run pytest tests/test_site.py tests/test_cli.py -q`
  → `86 passed in 2.40s`. The site tests write only to `tmp_path`; the CLI default test asserts
  on `build_parser()` defaults without writing into the repo; nothing depends on a stale
  `site/public/data/` (it does not exist here).
- **Scope and repo rules**: the diff touches exactly the six files the brief lists (plan ticks
  are expected). No protected file appears in the diff (`gates/protected.txt` compared). No
  private paths, home paths or machine details in any new or changed line (grepped for
  `/home/`, `/mnt/`, the owner's username: no hits).

### Findings

1. **Nit — `src/pager_duel/site.py:270` (stem→path map can silently collapse duplicate stems).**
   `paths = {path.stem: path for path in sorted(recordings_dir.rglob("*.jsonl"))}` keeps only the
   last file when two recordings under different subdirectories share a stem, while
   `summarize_recordings` would emit two summaries with the same `id`. The export would then write
   the same events file under `matches/<id>.json` twice — a wrong match file with no error. No
   collision exists today and task 1's walk test already asserts ids are unique, so nothing goes
   wrong in practice. If it ever mattered, a duplicate-stem check or a `(dir, stem)` key would fix
   it. Non-blocking.

2. **Nit — `tests/test_site.py` results test cannot distinguish the decided-only denominator on
   today's data.** `test_results_rows_carry_counts_and_wilson_bounds` picks the
   `scripted`/`claude-sonnet-5-5` row (attempts == won+lost == 1) and asserts bounds, not exact
   values. An export that computed `win_rate = won / attempts` instead of `won / (won + lost)`
   would still pass every assertion on the current recordings: the other decided row is 0/1 vs
   0/6 = 0.0 either way, and the undecided rows are `null` either way because the assertion
   allows `None`. The implementation itself is correct (uses `decided`, and the refused-only rows
   do carry `null`), and the brief pinned this exact test — but a synthetic fixture with one
   decided and one undecided row, or an exact-value assertion on the real rows, would make a wrong
   denominator fail. Non-blocking.

3. **Nit — the determinism test compares only `index.json` and `results.json`.** The brief pinned
   that comparison, and the match files are deterministic by construction (same read order, same
   `json.dumps`), but comparing the match files too would close the last gap. Non-blocking; noted
   only because the brief's determinism claim says "same bytes" for the whole export.

No blocking findings. The implementation matches every pinned interface and shape, the numbers
recompute correctly against task 1's `grid` and `wilson`, the export is read-only over
`recordings/`, the tests pass from the repo root, and the repo rules (trailers, protected files,
no private paths, no out-of-scope changes) all hold.

Verdict: APPROVE

## Check


Method: read `src/pager_duel/site.py`, `tests/test_site.py`, `tests/test_results.py` at
`3e719fb`; ran a real export with `uv run pager-duel site export --out /tmp/pager-duel/check-export-2/data`
(wrote 13 files, nothing under `recordings/`); ran `uv run pytest tests/test_site.py -q`
(5 passed in 0.25s); listed the recording files and grepped the tests for every
`win_rate` assertion. No changes to the working tree.

### Finding 1 — stem→path map can silently collapse duplicate stems

The cited code is present at `src/pager_duel/site.py:29`
(`paths = {path.stem: path for path in sorted(recordings_dir.rglob("*.jsonl"))}`; the
review's ":270" is the diff-package line, the snippet matches verbatim). A dict
comprehension does keep only the last path for a duplicate stem, `summarize_recordings`
would emit two summaries sharing that `id` (id is the stem), and both would write to the
same `matches/<id>.json` with no error. The stated non-occurrence holds: `find recordings
-name '*.jsonl'` shows all twelve stems unique (duplicate-stem count: 0), and
`tests/test_results.py:99` asserts `len(ids) == len(set(ids))`, so a future collision
fails task 1's walk test before shipping. The finding's mechanics and its scope
(no collision today, non-blocking) are both accurate as written.

CONFIRMED

### Finding 2 — the results test cannot distinguish the decided-only denominator on today's data

Reproduced from a real export's `results.json`. The test selects exactly one row
(`scripted`/`claude-sonnet-5-5`), where `attempts == won + lost == 1`, so
`won / attempts` and `won / (won + lost)` are both 1.0 there and every assertion in
`test_results_rows_carry_counts_and_wilson_bounds` (sum identity, `None or 0..1`,
`low <= rate <= high`) passes under either denominator. The other rows do not help:
`qwen4-35b`/`qwen4-35b` is won 0 of 1 decided vs 6 attempts (0.0 either way) and
`claude-sonnet-5-5`/`qwen4-35b` is undecided — the test never inspects it, and its
assertion would accept any value in range anyway. A grep for `win_rate` across `tests/`
and `src/` shows `tests/test_site.py` is the only place `win_rate` is asserted at all,
so a `won / attempts` mutant of `site.py` would pass the whole suite on current
recordings. The implementation itself is correct (`site.py:53,61` use `decided`).
Premise accurate, non-blocking as stated.

CONFIRMED

### Finding 3 — the determinism test compares only `index.json` and `results.json`

Confirmed by reading `tests/test_site.py:51-56`: `test_export_is_deterministic` loops
over `("index.json", "results.json")` only and never compares the 11 `matches/*.json`
files, while the plan's Task 2 spec says the export is deterministic — "same
recordings, same bytes" — without limiting that to the two top-level files. The
reviewer's mitigating note is also accurate: match files are deterministic by
construction (same `sorted(rglob)` read order via `summarize_recordings`, same
`_write_json`), so this is a coverage gap, not a live defect.

CONFIRMED

Counts: 3 confirmed, 0 rejected.

## Response

The checker confirmed all three findings; all three are nits and none blocks the merge. All three are fixed rather than documented: each is cheap, and each guards a number that reaches the site.

- **Finding 1 (the stem→path map silently collapses duplicate stems):** fixed test-first. `test_duplicate_recording_stems_are_refused` builds two synthetic recordings sharing a stem under different subdirectories and asserts the export raises `ValueError`. Before the guard it failed at its `pytest.raises` assertion — the export did not raise, it silently kept one file — and the guard in `site.py` now raises, naming both paths. After: `uv run pytest tests/test_site.py -q` → `7 passed`.
- **Finding 2 (the results test cannot distinguish the decided denominator on today's data):** fixed by adding `test_a_decided_row_uses_the_decided_denominator`: one won and two refused recordings for the same pair — attempts 3, decided 1 — so the win rate must be exactly `1.0`; an export computing `won / attempts` would produce `0.3333`. The shipped implementation was already correct (the reviewer verified it uses the decided count), so the new test passes against it immediately: it is a regression pin on the ruling, not a fix to broken behavior, and the test-failed-first rule does not apply.
- **Finding 3 (the determinism test compares only the two index files):** fixed — the test now asserts every written path matches structurally (same relative name under each output directory) and byte-for-byte across two exports, closing the gap the brief's "same bytes" claim left open.

Full chain after the fixes: `ruff format`/`ruff check` clean, `pyright` 0 errors, `uv run pytest --ignore=tests/cluster -q` → 512 passed, 9 skipped, `gates/run.py` exit 0.
