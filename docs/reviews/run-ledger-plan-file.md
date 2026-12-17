# Review record: the run ledger and the plan file

The review loop for milestone 3, task 6 (`feat(ledger): the run ledger and the plan file`,
branch `feat/run-ledger-plan-file`, base 51a3583, head d603afd), recorded per AGENTS.md: a
fresh reviewer examined the diff against the task brief and the north star, a second fresh
subagent tested each finding and marked it confirmed or rejected, and the response below is the
controller's — what was fixed, with the test that failed before each fix, and what was filed
elsewhere.

Both findings were confirmed; the reviewer judged neither blocking and the checker agreed. Both
were fixed here anyway, each with a test that failed before the fix. The reviewer's and
checker's reports are copied below with their headings demoted one level, so this record's three
mandated headings each appear exactly once; wording is unchanged. Private paths are redacted.

## Review

Reviewer: fresh subagent. Artifact: commit `9e8b2c4` on `feat/run-ledger-plan-file`, base `51a3583`.
Scope checked: the brief (`task-6-brief.md`), the north star, the full diff (`ledger.py`, `tests/test_ledger.py`, plan ticks), the implementer's report, and live probes of the committed code.

### Findings

2 findings, none blocking.

#### 1. Non-finite `cap_usd` is accepted — minor, does not block

- **Place**: `src/pager_duel/ledger.py`, `_number_field` (the negative check at the end of the function).
- **Problem**: the validator rejects `bool` and negatives, but YAML's non-finite floats pass: `cap_usd: .nan` parses to `nan` and `cap_usd: .inf` parses to `inf`, both accepted (probed live — see output below). `nan < 0` and `inf < 0` are both False, so the negative check never fires.
- **What goes wrong**: the implementer's own decision 2 rejects a negative cap as a typo that should fail at parse time; a non-finite cap is the same class of defect and slips through. `.inf` is a one-line bypass of the shared-cap stop (`BudgetLedger.at_margin` and `fits` are never true against `inf`), and `.nan` fails closed at runtime (`fits` is always False) but only as a confusing mid-run stall instead of a parse-time error naming the key and file.
- **Why not blocking**: the plan file is written by the operator, who already holds the keys and the cap authority; `.nan` fails safe; the brief is silent on non-finite values. A one-line `math.isfinite` guard in `_number_field` plus one test closes it whenever the implementer chooses.

#### 2. `parse_run_plan` docstring overstates unreadable-file handling — minor, does not block

- **Place**: `src/pager_duel/ledger.py`, `parse_run_plan` docstring ("an unreadable file and invalid YAML are all a `ValueError` naming the key and the file"); the `except FileNotFoundError` block.
- **Problem**: only `FileNotFoundError` is converted to `ValueError`. A plan path that is a directory raises `IsADirectoryError`, a permission problem raises `PermissionError` — both `OSError`, not `ValueError` (probed live: passing a directory gave `IsADirectoryError: [Errno 21] Is a directory`).
- **What goes wrong**: nothing at runtime — the brief requires only the missing-file case, which works — but the docstring promises more than the code delivers, and this repo's writing rule is that comments must not overstate. Either widen the `except` to `OSError` or drop "unreadable file" from the docstring.
- **Why not blocking**: brief compliance is met (missing file errors with the file named, tested by `test_a_missing_plan_file_errors_naming_the_file`).

### Verified correct

All checks run from a clean tree at `9e8b2c4`.

- **`RunLedger` spec**: constructor mkdirs the parent (probed: `RunLedger(tmp/"sub"/"state.db")` worked with `sub/` absent); `sqlite3.connect(path, autocommit=True)`; plain statements only, no explicit `BEGIN` — same discipline as `BudgetLedger`; `close()` present; `ts` column via `_now()`.
- **Status semantics, probed live**: fresh key `"pending"` / `recording_of` `None`; `mark_done` -> `"done"` with recording; `mark_interrupted` -> `"interrupted"` with recording nulled; `mark_done` after `mark_interrupted` -> `"done"` with the new recording; `mark_interrupted` after `mark_done` -> `"interrupted"`, recording nulled; marks survive close and reopen. Matches the brief and both overwrite directions.
- **`match_key`**: exactly `f"{break_label}|{breaker_model}|{oncall_model}"`; stability test present and passing.
- **`RunPlan`**: frozen slots dataclass, exactly the brief's eight fields in the brief's order and types, no defaults.
- **`parse_run_plan` errors**: missing file -> `ValueError` naming the file (tested); invalid YAML -> `ValueError` naming the file (tested); top level not a mapping -> `ValueError` naming the file (probed: empty document returns `None` from `safe_load` and hits this path); missing/malformed key -> `ValueError` naming key and file; `shop` must be `real`/`standin`; `cluster` rule `pager-duel` or `pager-duel-<something>`; `bool` rejected for numbers (explicit guard, tested by `test_a_boolean_cap_is_not_a_number`) and for strings/lists automatically (probed: `true` in `breaker_models` rejected).
- **Breaks-directory existence is not checked here** — only entry type, per the brief (probed: `"disk-full"`-style entries and non-existent names parse; `42` errors naming `breaks`).
- **YAML safety**: `yaml.safe_load` only, the repo's sole loader call; `grep` over `src/` and `tests/` shows every other YAML call in the repo is also `safe_load`/`safe_load_all`. `pyyaml>=6.0.5,<7` confirmed in `pyproject.toml` line 13 before the task relied on it.
- **Cluster rule agrees with the cli**: `cli.require_cluster_name` (cli.py:138-143) uses the identical predicate `name != DEFAULT_CLUSTER and not name.startswith(f"{DEFAULT_CLUSTER}-")` with `DEFAULT_CLUSTER = "pager-duel"` in both modules; no import from `cli` (dependency one-way, per the brief); the duplication carries a comment saying the two must agree. No drift today. (`cli` raises `SystemExit`, `ledger` raises `ValueError` — the brief mandates `ValueError` here, so that difference is correct.)
- **Implementer decisions judged**: int `cap_usd` coerced to float (brief required, pinned by `isinstance(plan.cap_usd, float)` test) — right. Negative cap rejected — right, though see finding 1. Empty lists allowed — reasonable; the key is present and well-formed, and grid-emptiness is task 7's concern. Unknown extra keys ignored — reasonable and minimal; nothing downstream reads them. `mark_interrupted` nulls a prior recording at write time — correct defense for the replay contract; `recording_of` also filters `status = 'done'`. No sentinel test for `RunLedger` — sound: the sentinel proves no key material lands in the db, and `RunLedger` stores no key material.
- **Test quality**: all six of the brief's step-1 cases proven (status transitions over `tmp_path`, `match_key` stability, valid-plan round-trip, missing `cap_usd` naming key, unknown `shop`, non-string `breaks` entry). 30 tests in the file, 18 new. No `sleep` anywhere in the file (`rg` returned nothing); every test is isolated on `tmp_path`; ledgers closed in `finally`.
- **Committed files**: diff touches only `docs/plans/m3.md`, `src/pager_duel/ledger.py`, `tests/test_ledger.py`; no private paths, names or machine details; `.superpowers/` is gitignored so the brief and report stay out of the repo. 367 insertions / 7 deletions — under the 400-line preference. Plan checkboxes ticked in the same commit. Commit title matches the brief: `feat(ledger): the run ledger and the plan file`.

### Commands run and real results

- `uv run pytest tests/test_ledger.py -q` — `30 passed in 0.28s` (second run `30 passed in 0.30s`).
- `uv run pytest --ignore=tests/cluster -q` — `436 passed, 9 skipped in 44.88s`.
- `uv run ruff check .` — `All checks passed!`; `uv run ruff format --check .` — `120 files already formatted`.
- `uv run pyright` — `0 errors, 0 warnings, 0 informations`.
- `uv run python gates/run.py` — exit 0: `no_home_paths`, `recording_schema`, `recording_validation`, `strict_types`.
- Live probes (scratch dir under `/tmp`, deleted after): nan/inf cap acceptance (both accepted — finding 1); directory as plan path (`IsADirectoryError`, not `ValueError` — finding 2); empty lists, unknown extra key, bool-in-list rejection, `RunLedger` overwrite both ways, pending default, reopen persistence, `match_key` format — all as the report claims.

## Check

Checker: fresh subagent, no memory of the review session.
Range: base `51a3583`..head `9e8b2c4` on `feat/run-ledger-plan-file` (HEAD verified at `9e8b2c4`, tree clean).
Inputs: `task-6-review.md`, `review-task-6-package.txt`, `task-6-brief.md`, `docs/north-star.md`, `AGENTS.md`, plus `docs/plans/m3.md` task 7 and `src/pager_duel/cli.py` for the cap-flow question.
Two findings tested; none added.
Probes ran from scripts under `/tmp/pager-duel/check-task6/` and were deleted one full path at a time afterwards; no cluster, network, port-9932 or key-file access.

### Finding 1 — non-finite `cap_usd` is accepted

**Place and claim.** `src/pager_duel/ledger.py`, `_number_field` (lines 206–213).
The reviewer claims YAML's non-finite floats (`.nan`, `.inf`) pass the validator because `nan < 0` and `inf < 0` are both False; that `.inf` bypasses the shared-cap stop, and `.nan` fails closed as a confusing mid-run stall.

**Test.**
Code read of `_number_field`: it guards `bool` and non-numbers, then only `number < 0` — no finiteness check anywhere in the function or its callers.
Probe 1 (script deleted after use): wrote plan files with `cap_usd: .inf`, `.nan`, `.NaN` and called `parse_run_plan`; built `BudgetLedger` with `cap_usd=inf` and `cap_usd=nan` and called `fits(2.5)` and `at_margin()`; separately parsed `--cap inf|nan|Infinity` through an argparse `type=float` argument with the `cap <= 0` gate copied from `cli.py:426-427`.

**Evidence.**

```text
yaml.safe_load('.inf'/'.Inf'/'.INF') -> inf        (all non-finite)
yaml.safe_load('.nan'/'.NaN'/'.NAN') -> nan        (all non-finite)
cap_usd: .inf -> ACCEPTED, plan.cap_usd = inf, negative-check fired: False
cap_usd: .nan -> ACCEPTED, plan.cap_usd = nan, negative-check fired: False
cap_usd: .NaN -> ACCEPTED, plan.cap_usd = nan, negative-check fired: False
BudgetLedger cap=inf: fits(2.5)=True  at_margin()=False  remaining=inf
BudgetLedger cap=nan: fits(2.5)=False at_margin()=False  remaining=nan
argparse --cap inf|nan|Infinity -> parsed, passes the 'cap <= 0' gate: True
```

The acceptance and both runtime behaviors reproduce exactly as claimed.
One wording correction: the review says `fits` "is never true against `inf`"; in fact `fits` is always **true** against an inf cap (`remaining = inf >= any estimate`).
The conclusion is unchanged — always-true `fits` never blocks a reservation and always-false `at_margin` never fires the margin stop, so nothing stops an inf-capped run.
The `.nan` fail-closed claim reproduces: `fits` always false means no reservation ever passes (`cmd_match` today exits with "cap cannot hold the reservation"; task 7 pauses the run).
Context the review did not cite: the already-merged `cmd_match` surface accepts non-finite caps too — `--cap` is `type=float` (`cli.py:685-689`) and its only gate is `args.cap <= 0` (`cli.py:426-427`), which `inf` and `nan` pass.
This diff introduces no new permissiveness; `parse_run_plan` is strictly stricter than the cli path (it rejects bools and negatives).

**Verdict: CONFIRMED** (with the `fits` direction corrected above; substance holds).

**Blocking or not: not blocking.**
The brief pins "every missing or malformed key is a `ValueError`" but delegates the malformation definition to the implementer ("Decide and document in your report: … what counts as malformed"); it says nothing about finiteness, and the implementer's documented decisions cover bool and negative.
The north star's cap guarantee ("the program stops itself before the cap", "never passes its spending cap") is exercised against the cap the run **declares**: the plan file is written by the run's authority (owner-started hosted runs, north star §9; "Hosted models are off unless a run turns them on and states its cap", §10), and task 7 passes that declared cap to the same ledger behind cmd_match's same gate (plan, task 7: "the plan states the cap; the flag turns hosted on, the same gate as `cmd_match`").
An operator-declared `cap_usd: .inf` is the authority declaring unlimited spend — the same class as a finite `cap_usd: 10000`, which no finding treats as a task-6 defect; the $400 figure is enforced by which cap the run declares and who starts it, not by the parser second-guessing the declaration.
`.nan` fails closed (no hosted call is ever admitted), and the pre-existing `--cap inf` acceptance shows non-finiteness was never pinned on this surface before this diff.
A one-line `math.isfinite` guard plus a test is worth doing, but no pinned north-star or brief behavior is violated on a reachable path.
Agrees with the reviewer's non-blocking call.

### Finding 2 — `parse_run_plan` docstring overstates unreadable-file handling

**Place and claim.** `src/pager_duel/ledger.py`, `parse_run_plan` docstring (lines 229–231: "an unreadable file and invalid YAML are all a `ValueError` naming the key and the file") and the `except FileNotFoundError` at lines 233–236.
The reviewer claims only `FileNotFoundError` is converted: a directory path raises `IsADirectoryError` and a permission problem raises `PermissionError`, neither a `ValueError`.

**Test.**
Probe 2 (script deleted after use): called `parse_run_plan` on a missing path, on a directory, and on a file chmod `0o000` (ran as uid 1000, non-root, so the permission probe is real).
`rg -n "except|read_text" src/pager_duel/ledger.py`: the only handlers in `parse_run_plan` are `FileNotFoundError` (line 235) and `yaml.YAMLError` (line 239).
Baseline: `uv run pytest tests/test_ledger.py -q` -> `30 passed in 0.27s`, including the brief-pinned missing-file test.

**Evidence.**

```text
missing file:     ValueError -> The plan file /tmp/.../nope.yaml does not exist.
directory path:   IsADirectoryError (ValueError? False) -> [Errno 21] Is a directory
unreadable file:  PermissionError  (ValueError? False) -> [Errno 13] Permission denied
rg: 235:    except FileNotFoundError:
239:    except yaml.YAMLError:
```

All three claims reproduce: the docstring promises more than the code delivers, and the brief-pinned case (missing file, `ValueError` naming the file) works and is tested.

**Verdict: CONFIRMED.**

**Blocking or not: not blocking.**
The brief pins only the missing-file case ("a missing file likewise — name the file"); directory and permission errors are unpinned, and nothing downstream depends on them being `ValueError` yet — task 7 (not written) validates before any cluster exists, and both OSErrors name the path and fail loudly.
The defect is a docstring that overstates, against this repo's writing rules; the fix is widening the `except` to `OSError` or trimming "unreadable file" from the docstring, either without behavior change to any pinned path.
Agrees with the reviewer's non-blocking call.

### Summary

| # | Finding | Verdict | Blocking | Basis |
|---|---|---|---|---|
| 1 | Non-finite `cap_usd` (`.inf`/`.nan`) accepted by `_number_field` | CONFIRMED (review's "`fits` never true" wording corrected: `fits` is always true against `inf`; bypass conclusion unchanged) | No | Brief delegates the malformed definition to the implementer and is silent on finiteness; the cap is operator-declared authority input, `.nan` fails closed, and the merged `--cap` path already accepts `inf`/`nan` — no pinned behavior violated |
| 2 | Docstring promises `ValueError` for unreadable files; only `FileNotFoundError` is converted | CONFIRMED | No | Brief pins only the missing-file case, which works and is tested; the gap is a docstring overstatement, fixable without touching pinned behavior |

Neither finding blocks the merge per the project's rule.

## Response

Both findings were confirmed by the checker and judged non-blocking: the plan file is
operator-written, and the brief delegates what counts as malformed to the implementer. Both
were fixed here anyway — the first touches the cap guarantee the north star pins, and both are
a two-line change with a test each.

## F1 — a non-finite cap was accepted (confirmed, fixed)

`_number_field` accepted `.inf` and `.nan` for `cap_usd`: an infinite cap makes the ledger's
margin check never fire and its fits check always pass (a one-line bypass of the shared-cap
stop), and a NaN stalls every comparison. The checker reproduced the bypass live and noted the
same class already exists on the merged CLI `--cap` path.

Fix: `math.isfinite` now guards `_number_field`, so a non-finite cap is malformed like a
negative one. Red test, failing output before the fix:

```text
$ uv run pytest tests/test_ledger.py::test_a_non_finite_cap_is_not_a_number -q
E   Failed: DID NOT RAISE ValueError
```

After the fix the test passes for both `.inf` and `.nan`.

The CLI `--cap` hole the checker noted is merged task-4 code, outside this task's diff:
filed as issue #61 ("cli: --cap inf and --cap nan bypass the spend cap") to be fixed in its
own pull request before the next hosted match is played, per the standing rule for self-filed
issues that could change how a match is gated.

## F2 — an unreadable plan file escaped as a raw OSError (confirmed, fixed)

The docstring promised an unreadable file is a `ValueError`, but only `FileNotFoundError` was
converted: a directory path raises `IsADirectoryError` and a permission-denied file raises
`PermissionError` (both reproduced by the checker). The brief pinned only the missing-file
case, so this is a docstring-over-truth bug rather than a spec violation — but the fix makes
the code match the promise.

Fix: `parse_run_plan` converts every `OSError` from the read into a `ValueError` naming the
file. Red test, failing output before the fix:

```text
$ uv run pytest tests/test_ledger.py::test_a_plan_path_that_is_a_directory_errors_naming_the_file -q
E   IsADirectoryError: [Errno 21] Is a directory: '.../plan.yaml'
```

After the fix the test passes: the directory path errors as a `ValueError` naming the file.

## The implementer's recorded decisions

All stand, per the reviewer and the checker: negative `cap_usd` rejected as malformed (now
extended to non-finite, F1); empty lists allowed; unknown extra plan keys ignored;
`mark_interrupted` nulls a prior recording at write time; no sentinel test for `RunLedger`
(it holds no key material); an empty `breaks` list parses by design — any "grid must not be
empty" check belongs to task 7's `cmd_run`, noted in the ledger; and `DEFAULT_CLUSTER`
restated in `ledger.py` (the cli import is forbidden) — the reviewer verified the two rules
agree, and the comment above the constant says they must.

## Verification at the amended head

`uv run pytest tests/test_ledger.py -q` → `32 passed` (30 at the reviewed head plus the two
new red-first tests); `uv run pytest --ignore=tests/cluster -q` → `438 passed, 9 skipped`;
`uv run ruff format .`/`ruff check .` clean; `uv run pyright` → `0 errors, 0 warnings`; all
four gates pass.

## Diff size

The amended head is 389 insertions / 7 deletions over three files: under the 400-line guide.
This record under `docs/reviews/` does not count toward the pull request's size.
