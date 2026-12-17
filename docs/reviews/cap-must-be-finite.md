# Review record: cap must be finite

## Review

Diff reviewed: commit `e5560ad` ("fix(cli): a non-finite cap is refused before the ledger"), 3 lines in `src/pager_duel/cli.py`, 17 in `tests/test_cli.py`. Brief: `.superpowers/sdd/m3/issue-cap-finite-body.md`.

### What was checked and found correct

- **Gate placement** (`src/pager_duel/cli.py:427-428`): the `math.isfinite` check sits after the `--cap is None` refusal, before the `args.cap <= 0` check and before `_budget_ledger`. Order matters and is right: `nan <= 0` is False, so a NaN would pass the old gate; `inf > 0` too. Both are now refused before any ledger, key-ring or cluster work — `cmd_match` calls `_model_gates` at `cli.py:466`, ahead of `KeyRing(read_keys(), ...)` and `cluster.cluster_up`.
- **`-inf` forms.** Probed argparse directly: `--cap -inf` exits 2 ("expected one argument") because `-inf` is not a negative-number literal; `--cap=-inf` parses to `-inf` and is refused by the new `isfinite` gate. Every spelling is refused somewhere.
- **Bonus coverage**: `--cap 1e999` parses to `inf` in Python and is now refused too.
- **Other cap entry points**: `_budget_ledger` has exactly one caller (`cli.py:432`). The plan-file path already refuses a non-finite `cap_usd` (`src/pager_duel/ledger.py:214-217`, merged in #62), and the CLI has no `run` subcommand yet (`add_parser` calls: cluster, match, replay-break, probe-breaker), so no bypass path exists today.
- **Test** (`tests/test_cli.py:341-350`): follows the existing before-cluster pattern, monkeypatches `_budget_ledger` to raise if opened, asserts `cluster_up` was never called, and matches `--cap` in the exit message (true for both the new finite message and the existing positive one). `BudgetLedger` import already present at `tests/test_cli.py:16`.
- **Ran**: `uv run pytest tests/test_cli.py -k cap -q` → "6 passed, 38 deselected". `uv run ruff check` and `ruff format --check` on both changed files → clean.

### Finding 1 (non-blocking): the test docstring's `-inf` claim is only true for one spelling

- **Place**: `tests/test_cli.py:346` — "(`-inf` never reaches the gate: argparse refuses it as an unknown option.)"
- **Problem**: argparse only refuses `-inf` as written `--cap -inf` (and even then the error is "expected one argument", not "unknown option"). The `=` form `--cap=-inf` parses cleanly to `-inf` and does reach the gate.
- **What goes wrong**: nothing in behavior — the new `math.isfinite` check refuses `-inf` when it arrives, so the property the docstring cares about (a negative infinite cap is refused) holds either way. The comment is just inaccurate about the mechanism for one input form, which could mislead a later reader into thinking the `=` form is untested or unhandled.
- **Blocking**: no. Suggested fix if touched: reword to say argparse refuses the space-separated form and the gate refuses `--cap=-inf`.

Findings: 1 (blocking: 0)

## Check

Checked each finding from `.superpowers/sdd/m3/issue-61-review.md` against commit
`e5560ad` ("fix(cli): a non-finite cap is refused before the ledger"), reproducing where possible.
No findings of my own are added. Probes were read-only scripts in `/tmp/pager-duel/`, deleted after use.

### Finding 1 (non-blocking): the test docstring's `-inf` claim is only true for one spelling

**Verdict: CONFIRMED** (the finding is accurate; the behavior it describes is safe).

Evidence:

- **The docstring text.** `tests/test_cli.py:339` (the review cites line 346; the docstring line is
  339 in the file on this branch) reads: "(`-inf` never reaches the gate: argparse refuses it as an
  unknown option.)" The claim is inaccurate in two ways, both reproduced.
- **argparse probe** (stdlib `argparse`, `--cap` declared `type=float` exactly as the real parser
  does at `src/pager_duel/cli.py:687-693`):
  - `["--cap", "-inf"]` → `SystemExit` code 2, message
    `error: argument --cap: expected one argument` — refused, but by "expected one argument",
    **not** "unknown option" as the docstring says.
  - `["--cap=-inf"]` → parses cleanly to `cap=-inf`, so it **does reach the gate**; the docstring's
    "never reaches the gate" is false for this spelling.
  - Also probed: `["--cap=-nan"]` → parses to `nan`, reaches the gate (refused by the new check).
- **End-to-end probe through the real CLI** (`pager_duel.cli.main`, with `cli.cluster.cluster_up`
  and `cli._budget_ledger` replaced by recorders/ raisers, run in-process):
  - `--cap=-inf` → `SystemExit`: `--cap must be a finite number of USD, not -inf` — the new
    `math.isfinite` gate at `src/pager_duel/cli.py:427-428` refuses it; the ledger raiser never
    fired and `cluster_up` was never called.
  - `--cap -inf` (space form) → argparse exit code 2 as above; no gate reached.
- So the property the docstring cares about (a negative infinite cap is refused) holds for every
  spelling — the comment is wrong about the mechanism and the "never reaches the gate" part only,
  matching the review's non-blocking assessment.

### Fix verification: a non-finite `--cap` is refused before the ledger is opened

**Verdict: CONFIRMED.**

- Gate order in `src/pager_duel/cli.py`: `isfinite` check (lines 427-428) sits after the
  `--cap is None` refusal, before the `args.cap <= 0` check and before `_budget_ledger(args.cap)`
  (line 432), which is the ledger's only construction point.
- Tests run:
  - `uv run pytest tests/test_cli.py -k cap -q` → `6 passed, 38 deselected in 0.54s`
  - `uv run pytest tests/test_cli.py::test_a_non_finite_cap_is_refused_before_the_cluster -q`
    → `2 passed in 0.50s` (the `inf` and `nan` parametrizations)
- The test monkeypatches `cli._budget_ledger` to raise if called and asserts `cluster_up` was never
  called, so it proves the refusal happens before both the ledger and the cluster.
- Independent of the test suite, the in-process CLI probe above showed `--cap=-inf` and `--cap nan`
  forms are refused with the `--cap`-matching message while the ledger stub never fires.

Checked: 1 (confirmed: 1, rejected: 0)

## Response

- **F1 (CONFIRMED, non-blocking) — fixed.** The docstring claimed `-inf` never reaches the gate; the check showed that is true only for the space-separated form (`--cap -inf` errors in argparse with "expected one argument"), while `--cap=-inf` parses and is refused by the new `math.isfinite` gate. Fixed in commit d58314c: the docstring now says exactly that, and the `=` form is added to the parametrized test (`equals-inf`) so the negative-infinite case is actually covered rather than asserted in a comment. Test-only change — no production behavior moved; the check had already verified the gate refuses `--cap=-inf` with the ledger and cluster untouched. Full chain after the change: 441 passed, 9 skipped, all gates pass.
