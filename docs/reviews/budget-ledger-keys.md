# Review record: budget-ledger-keys

Scope: milestone 3 task 3 — the spend ledger and the key ring:
`src/pager_duel/ledger.py`, `tests/test_ledger.py`, the `.runs/` line in
`.gitignore`, and the plan's task-3 ticks.
Range reviewed: 141292b..f276699, the single commit of branch
feat/budget-ledger-keys; the three response fixes were amended into
9ffcbf5 before this record was written, and the record's own commit
follows it.

A fresh reviewer read the diff package, the task-3 brief (the plan's task
text verbatim, with exact names, signatures, boundary values and the test
list, plus the binding constraints), the north star and AGENTS.md — not the
controller's reasoning — and inspected the repository source, running the
tests, the chain and the gates.
A second fresh agent reproduced each finding against the committed code with
scratch data, and marked it confirmed or rejected with evidence; it added no
findings of its own.
Both reports are copied verbatim below; each report's H1 and the blank line
after it is removed, and the reports' own section headings are demoted one
level (outside code fences) so this record's three mandated headings each
appear exactly once. The wording is unchanged.
The response is the controller's rulings.

## Review



Reviewed: `f276699` on `feat/budget-ledger-keys`, base `141292b`.
Files: `src/pager_duel/ledger.py` (new), `tests/test_ledger.py` (new), `.gitignore` (+1 line), `docs/plans/m3.md` (ticks).
Against: `.superpowers/sdd/m3/task-3-brief.md`, `docs/north-star.md`, `AGENTS.md`.

### Review

#### Findings

**F1 (non-blocking). `BudgetLedger.commit` accepts a negative cost — `src/pager_duel/ledger.py:43-45`.**
There is no refund API, which honours "spend is never refunded", but `commit(-5.0, model="m")` lowers `committed_usd()` and would raise `committed` back under the margin. Verified: a `-5.0` commit after `395.0` leaves `committed_usd() == -5.0`. The callers are this project's own code (tasks 4-7), not untrusted input, and the brief pins the signature without validation, so this does not block. A one-line `if cost_usd < 0: raise ValueError` in a later task would close the only path by which the joint number could go backwards.

**F2 (non-blocking). `KeyRing.current_key()` after the ring is exhausted raises a bare `IndexError` — `src/pager_duel/ledger.py:95-97`.**
After `note_failure()` raises `AllKeysFailed`, the index sits past the end, so a further `current_key()` call fails with `IndexError: list index out of range` instead of anything naming the situation. Verified by running the sequence. The contract is that the run stops on `AllKeysFailed`, so no in-repo caller can hit this today; noting it so task 4-7 does not catch the wrong thing.

**F3 (non-blocking). `BudgetLedger` does not create a missing parent directory — `src/pager_duel/ledger.py:20-28`.**
`sqlite3.connect` on a path whose parent does not exist raises `OperationalError: unable to open database file` (verified). The house pattern in `recording.append_event` (`src/pager_duel/recording.py:22`) does `path.parent.mkdir(parents=True, exist_ok=True)` first. The brief does not require it and the fixture's `tmp_path` exists, so this does not block; but the ledger is headed for `.runs/<run>/budget.db` and task 4 should either mkdir at the call site or the constructor should mkdir, or the first real run fails with a message that names nothing.

#### Decisions recorded by the implementer, judged on the code

- **`close()` added** (brief lists none): needed because `filterwarnings = error` in `pyproject.toml` escalates the unclosed-connection `ResourceWarning` at teardown. Justified; the fixture closes it.
- **Empty `KeyRing` raises `ValueError` at construction** (brief silent): fail-fast, tested. Agree.
- **`ts` as UTC ISO-8601, order from `rowid` not `ts`**: correct choice; equal timestamps cannot scramble `key_switches()` order.
- **`committed_usd` via `fetchall()[0][0]` instead of `fetchone()`**: fine; `COALESCE(SUM(usd), 0.0)` makes an empty table `0.0`, which the fresh-ledger test pins.

#### Spec compliance

Checked against the brief's Produces block, all present and exactly named:

- `SAFETY_MARGIN_USD = 10.0`, `KEYS_PATH = Path.home() / ".config" / "pager-duel" / "keys"` — match.
- `BudgetLedger(path: Path, cap_usd: float)` with `committed_usd`, `remaining_usd`, `fits`, `commit(cost_usd, *, model)`, `at_margin`, `note_key_switch(to_key_index)`, `key_switches() -> list[int]` — match, including the keyword-only `model`.
- Tables exactly `spend(ts, model, usd)` and `key_switches(ts, to_key_index)` — match, with `NOT NULL` on every column.
- `read_keys(path: Path = KEYS_PATH) -> list[str]` — strips, skips empties, preserves order; missing file and empty file both raise `ValueError` naming the path and saying the owner supplies the keys, one per line; no contents in either message (the only interpolation is `{path}`).
- `KeyRing(keys: Sequence[str], ledger: BudgetLedger)` with `current_key`, `note_failure` (records the switch, returns the next key) and module-level `AllKeysFailed(Exception)` — match.
- `.gitignore` gains `.runs/` under the local-state section — match.
- Every test the brief's Step 1 lists exists: accumulation/no refund, exact boundary (cap 400, committed 395, `fits(6.0)` False), three-key ring walking in order with `[1, 2]` recorded and `AllKeysFailed` after the last, `read_keys` blanks/whitespace and the missing-file error, and the raw-SQLite sentinel scan. Two tests beyond the list (fresh-ledger margin, empty-ring) are cheap and on-topic.

#### Boundary semantics

- `fits` is `remaining >= estimate` and `at_margin` is `committed >= cap - SAFETY_MARGIN_USD`, both inclusive, per the brief.
- At cap 400 / committed 395: `fits(6.0)` False, `fits(5.0)` True, `at_margin()` True — confirmed by the passing test and independently by a one-liner over a real file. The values 390.0 + 5.0 = 395.0 and 400.0 - 395.0 = 5.0 are exact in binary floating point, so the boundary does not depend on an epsilon.

#### Key hygiene

- No key material reaches any persisted or returned string: the ledger stores only `to_key_index`; `note_failure` never touches the ledger with the key; `AllKeysFailed` and the `read_keys` errors carry no contents.
- The sentinel test is real: the ring is built over `SENTINEL-KEY-*` strings, switches and a spend are committed, then the raw file bytes of the still-open database are scanned. Because the connection is autocommit, committed rows are on disk when `read_bytes()` runs, so the scan sees the true file content — it genuinely proves no key material landed.
- `rg` over the two new files found no `print`, no logging, and no home path (`/home/<name>`); the `no_home_paths` gate passed over all tracked files.
- No test reads the default `KEYS_PATH`; every `read_keys` call passes a `tmp_path` file.

#### SQLite discipline

- `sqlite3.connect(path, autocommit=True)`; every write is a plain `execute`. `rg -n "BEGIN"` over `ledger.py` hits only the comment explaining the rule; there is no `BEGIN` statement and no `commit()` call anywhere. Matches the plan constraint and the memory note about Python 3.15.0 here.

### Check

(none — no second-pass reviewer run yet; this file is the Review stage. F1-F3 await confirmation or rejection.)

### Response

(to be filled by the main session)

### Verified correct

Commands run in `[redacted]/dev/pager-duel` at `f276699`, working tree clean:

- `uv run pytest tests/test_ledger.py -q` — 9 passed in 0.14s.
- `uv run pytest --ignore=tests/cluster -q` — 390 passed, 9 skipped in 44.57s.
- `uv run ruff check .` — All checks passed! ; `uv run ruff format --check` on both new files — already formatted.
- `uv run pyright` — 0 errors, 0 warnings, 0 informations (strict).
- `uv run python gates/run.py` — all four gates pass (`no_home_paths`, `recording_schema`, `recording_validation`, `strict_types`). Both file-scanning gates iterate `git ls-files`, so they cover the new files.
- One-liner over real files in a temp dir: write-close-reopen keeps `committed_usd() == 395.0` and `key_switches() == [1]` (autocommit durability); boundary values as above; confirmed F1, F2, F3 behaviours.
- Commit `f276699` message ends with `Assisted-by: Qwen4-35B-A3B`; diff is 219 insertions across 4 files, under the 400-line target; only the five Task 3 checkboxes changed in `docs/plans/m3.md`.
- House style: module docstring, per-method docstrings, full annotations, `tmp_path` fixtures with try/finally teardown, no sleeps, no shared state, tests independent in any order — consistent with `recording.py` and `test_recording.py`.
- No PEP 695 site here: the module has no generics or type aliases to convert, so nothing was missed.
- The comment at `ledger.py:22-23` says "this machine's Python 3.15.0"; the plan's committed constraints use the identical phrasing, so this is the house's own wording, not a leaked machine detail.

## Check



Checked at `f276699`, working tree clean, against the review in `task-3-review.md`.
Each finding was reproduced with a scratch script over `tempfile` data run with `uv run python`, plus a read of the code.
The existing suite still passes: `uv run pytest tests/test_ledger.py -q` — 9 passed in 0.15s.

### Summary

| Finding | One line | Verdict |
|---|---|---|
| F1 | `commit` accepts a negative cost, lowering the joint number | CONFIRMED |
| F2 | `current_key()` after exhaustion raises a bare `IndexError` | CONFIRMED |
| F3 | The constructor does not create a missing parent directory | CONFIRMED |

All three are non-blocking as filed, and all three reproduce exactly as described.

### F1 — `commit` accepts a negative cost (`src/pager_duel/ledger.py:43-45`)

**Claim restated.** `commit(-5.0, model="m")` is stored unvalidated and lowers `committed_usd()`, the only path by which the joint spend number could go backwards.

**Reproduced.** Scratch script over a temp SQLite file, cap 400:

```text
after +390 +5: committed_usd = 395.0 at_margin = True
after -5.0:   committed_usd = 390.0 at_margin = True
negative row accepted, spend went backwards: True
```

The reviewer's two exact scenarios:

```text
lone -5.0 commit on fresh ledger: committed_usd = -5.0
at 390: at_margin = True
after -5.0: committed_usd = 385.0 at_margin = False
```

The lone `-5.0` commit on a fresh ledger leaves `committed_usd() == -5.0`, matching the review verbatim; a negative commit from the margin brings `at_margin()` back to False. The code confirms it: `commit` (ledger.py:43-45) inserts `cost_usd` with no check, and `committed_usd` is a plain `SUM(usd)`.

**Verdict: CONFIRMED.** The severity call (non-blocking) is also fair: the brief pins the signature without validation, the callers are in-repo, and no existing caller passes a negative cost.

### F2 — `current_key()` after the ring is exhausted raises a bare `IndexError` (`src/pager_duel/ledger.py:95-97`)

**Claim restated.** After `note_failure()` raises `AllKeysFailed`, the index sits past the end, so a further `current_key()` fails with a generic `IndexError` instead of anything naming the situation.

**Reproduced.** Scratch script, three-key ring driven to exhaustion:

```text
AllKeysFailed raised as documented: AllKeysFailed('Every hosted key failed.')
current_key() after exhaustion: IndexError - list index out of range
is IndexError: True
mentions keys or AllKeysFailed in message: False
```

The code confirms the mechanism: `note_failure` increments `self._index` (ledger.py:101) *before* the bounds check (ledger.py:102-103), so when `AllKeysFailed` fires, `_index == len(self._keys)`; `current_key` then indexes past the end with no guard.

**Verdict: CONFIRMED.** The contract that the run stops on `AllKeysFailed` does make this unreachable from in-repo callers today, so non-blocking is right; the note that tasks 4-7 must not catch the wrong thing is the actionable part.

### F3 — `BudgetLedger` does not create a missing parent directory (`src/pager_duel/ledger.py:20-28`)

**Claim restated.** `sqlite3.connect` on a path whose parent does not exist raises `OperationalError`, while the house pattern in `recording.append_event` creates the parent first.

**Reproduced.** Scratch script, both constructors over the same missing parent (`<tmp>/run-1/`):

```text
parent exists before: False
BudgetLedger raised: OperationalError - unable to open database file
append_event created parent: True and file: True
```

The code confirms the contrast: `BudgetLedger.__init__` (ledger.py:24) calls `sqlite3.connect(path, autocommit=True)` directly, while `recording.append_event` does `path.parent.mkdir(parents=True, exist_ok=True)` at recording.py:22. The brief does not require the mkdir and the test fixture's `tmp_path` exists, so the failure is latent; the review's warning that the ledger is headed for `.runs/<run>/budget.db` and the first real run would fail with a message that names nothing is the reason to fix it in task 4 one way or the other.

**Verdict: CONFIRMED.**

### What the findings did not cover

None observed within the scope of these three checks.

## Response



Controller's rulings, 2026-12-17. All three findings are CONFIRMED and
non-blocking; all three are fixed in this PR, each behind a test that failed
before the fix. The red output was captured and is cited below and in the
ledger.

- Finding 1 (confirmed): fixed. `BudgetLedger.commit` now refuses a
  negative cost with a `ValueError` naming the never-refunded rule —
  `test_a_negative_commit_is_refused_and_never_moves_the_total` failed
  before the fix (DID NOT RAISE; the checker showed a lone `-5.0` commit
  leaves `committed_usd()` at -5.0 and, from 390, drops it to 385.0 and
  flips `at_margin()` True to False) and passes after. The joint spend
  number can now only move forward.
- Finding 2 (confirmed): fixed. An exhausted `KeyRing` answers
  `current_key()` with the same named `AllKeysFailed` as `note_failure()`,
  never a bare `IndexError` —
  `test_current_key_after_every_key_failed_names_the_failure` failed before
  the fix (`IndexError: list index out of range`) and passes after.
- Finding 3 (confirmed): fixed. The constructor creates a missing parent
  directory, the way `recording.append_event` does —
  `test_a_ledger_creates_its_missing_parent_directory` failed before the
  fix (`sqlite3.OperationalError: unable to open database file`) and passes
  after. Task 4's `.runs/budget.db` ledger needs no call-site mkdir.

The fixes were amended into the task's single commit (f276699 → 9ffcbf5);
the review package and both reports were built against f276699, and the
intro above records the amendment. After the fixes: 12 ledger tests pass,
the full fast suite is 393 passed / 9 skipped, and the chain is green
(ruff clean, pyright strict 0 errors, four gates exit 0).

One deviation from the brief, noted, not flagged: `BudgetLedger.close()`
is not in the brief's Produces list. The implementer's report records the
reason (pytest teardown raised a ResourceWarning on the unclosed connection
under `filterwarnings = error`); the reviewer saw the method in the diff
and raised no finding on it.
