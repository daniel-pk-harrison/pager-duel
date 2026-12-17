# Review record: plan-identity

The plan-identity guard for `pager-duel run` (branch fix/run-plan-identity, against main at
471cce3), fixing issue #71: a run's free-break labels are positional, so an edited plan
remaps the ledger's keys under a resume. One fresh reviewer judged the diff; a second fresh
agent tested every finding, reproducing the blocking one end-to-end with a pre-fix-shaped
ledger. The response below records the fail-closed fix and its failing test.

## Review


Reviewed: `git diff main...HEAD` (commit bb934cd), the north star, issue #71, and the touched
code in `src/pager_duel/cli.py`, `src/pager_duel/ledger.py` and `tests/test_cli.py`.
Verified: `uv run pytest tests/test_cli.py -q` → 72 passed; ruff check, ruff format --check and
pyright all clean on the touched files.


### 1. A run paused before this fix adopts an edited plan silently — the guard's None-branch is the exact bug it exists to stop

- **Place:** `src/pager_duel/cli.py`, `_guard_plan_identity`; `src/pager_duel/ledger.py`, `RunLedger.plan_hash`.
- **Problem:** When the ledger holds no plan row, `plan_hash()` returns `None` and the guard stores
  the current plan's hash and carries on. That branch cannot tell a fresh run (no matches yet, hash
  genuinely absent) from a run the *pre-fix* version started: such a ledger has rows in `matches`
  (or `accepted_breaks`) but no plan row, and the plan it actually started with is unknown.
- **What goes wrong:** The overnight run paused under the current `main` has a ledger with an
  interrupted match and no plan row. The operator upgrades to this fix, edits the plan file
  (reorders `breaker_models`, exactly issue #71's scenario), and resumes. `plan_hash()` is `None`,
  the guard stores the *edited* plan's hash as the run's identity, and the resumed run replays the
  old accepted break under remapped `free-<j>` keys with no error — the silent remap the issue
  reports, surviving the fix. Reproduced: building a pre-fix-shaped ledger (matches table with one
  interrupted row, no plan table) and opening it with the fixed `RunLedger` prints
  `plan_hash on legacy ledger: None` next to `matches present: interrupted`, so the guard takes
  the store-and-continue branch.
- **Fix shape (small):** in `_guard_plan_identity`, when the stored hash is `None`, check whether
  the ledger already holds any match or accepted-break row; if it does, this run predates plan
  identity — refuse with a `ValueError` naming the run id and telling the operator to start a new
  run with `--run-id`. A fresh ledger never reaches that branch, because the guard stores the hash
  before the first match is marked, so the check cannot fire wrongly. This matches the codebase's
  own precedent for old-shape rows: `ACCEPTED_BREAK_SCHEMA`'s comment says a row from an older
  shape "fails closed instead of poisoning a replay".
- **Blocking:** yes. Without it the guard does not fire in issue #71's own scenario for every run
  paused across this merge.

### 2. The guard's docstring says the hash is stored "with the run's first match"; it is stored before any match runs

- **Place:** `src/pager_duel/cli.py`, `_guard_plan_identity` docstring (line ~1089).
- **Problem:** `store_plan_hash` runs when `cmd_run` opens the ledger, before the first entry is
  played, so a run that crashes before finishing any match still has a stored hash. The docstring
  tells a first-time reader the opposite.
- **What goes wrong:** A reader debugging a crashed pre-first-match run, or reasoning about when a
  ledger gains its identity (as finding 1's fix must), is misled about ledger state. Pure
  documentation inaccuracy; no behavior depends on it.
- **Blocking:** no. One word of the docstring, e.g. "stored when the run starts".

### Checked and found sound

- Guard placement: inside `cmd_run`'s try, after the ledger opens and before `_hosted_budget` and
  every cluster call; the `ValueError` prints `error: ...` on stderr and exits 1, matching the
  command's validation-error contract. The refusal message names the plan file, the run id
  (`{run_id!r}`) and the `--run-id` remedy the issue demands.
- The new test pins refusal (exit 1), the run id in the message, and no cluster / no match played
  (`len(calls) == after_first`); the first run's exit 0 proves the store fired, since the refusal
  depends on it. The unchanged-plan resume path is pinned by the existing resume tests
  (`test_resume_reuses_the_accepted_break_and_skips_the_done_replay` and the "second run resumes
  cleanly" test), which now pass through the guard.
- Byte-level hashing rejects semantically-neutral edits (a comment, re-indentation) too, forcing a
  new run id — but issue #71 names the design ("store a hash of the plan file"), so the
  implementation matches the demanded contract; not a finding.
- SQLite discipline: plain statements on the autocommit connection, no explicit `BEGIN`; the new
  `CREATE TABLE IF NOT EXISTS` and `INSERT OR IGNORE ... (id, ...)` follow the file's existing
  pattern. `plan` is not a reserved word in SQLite.
- Two different plan files with the same stem share a default run id's ledger; the guard refuses
  the second one's plan. Correct under the issue's rule.

RESULT: 2 findings, 1 blocking

## Check


Checked `git diff main...HEAD` (commit bb934cd) against the two findings in
`plan-identity-review.md`, on the current working tree. Baseline: `uv run pytest tests/test_cli.py -q`
→ 72 passed. Repro tests live in `/tmp/pager-duel/test_legacy_repro.py` (scratch, deleted after
the run; both passed against the untouched repo code).

### Finding 1 — a run paused before this fix adopts an edited plan silently (`_guard_plan_identity` None-branch)

**Verdict: CONFIRMED (blocking).**

Reproduced end to end. Main's `RunLedger` (merge-base 471cce3) creates only the `matches` and
`accepted_breaks` tables (`git show main:src/pager_duel/ledger.py` — no `plan` table), so every
run paused under main leaves a ledger with match rows and no plan row. The check built exactly
that shape (2 match rows `free-0|qwen4-35b` and `free-0|qwen4-35b|qwen4-35b`, 1 accepted-break
row, no plan table) and resumed it through `cli.main(["run", ...])` with an edited plan (breaker
models reordered, so `free-0` now names a different breaker — issue #71's remap):

```
exit code: 0
--- stderr ---            (empty)
invented on resume: ['free-0']
replays on resume: 1
plan table after resume: [('0b81efdb…',)]
edited plan sha256:      0b81efdb…
```

The guard took the store-and-continue branch (`src/pager_duel/cli.py:1093-1095`: `plan_hash()`
returns `None` on a ledger with no plan row, so the *edited* plan's hash is stored as the run's
identity), printed nothing, and the run invented and replayed matches under the old run id —
while the ledger still holds the pre-edit run's done rows. The refusal path only exists when a
plan row is already present, which a pre-fix ledger never has; the new test
(`tests/test_cli.py`, `test_a_plan_edited_mid_run_is_refused_naming_the_run`) only exercises
ledgers created by the fixed code. So for every run paused across this merge, the guard does not
fire in issue #71's own scenario, exactly as the finding states.

One nuance, not a rejection: the finding's phrase "replays the old accepted break under remapped
`free-<j>` keys" overstates the collision mechanics. `_refuse_duplicate_breaks`
(`src/pager_duel/cli.py:676-682`) rejects a repeated `breaks` entry, so a plan holds at most one
`free` entry, and a remapped edit produces fresh keys (the old rows are orphaned) rather than
replaying a stored break under a shifted label. The blocking substance is unaffected: the guard's
contract — "a changed plan is a new run", refused with an error naming the run id — is silently
void for pre-fix ledgers, and the run proceeds against the edited plan with no error.

### Finding 2 — the guard's docstring says the hash is stored "with the run's first match"; it is stored before any match runs

**Verdict: CONFIRMED (non-blocking, documentation only).**

The store runs at `src/pager_duel/cli.py:1175`, immediately after the ledger opens, before
`_hosted_budget` (line 1176) and the entry loop (lines 1178-1179) — so no match has played yet.
Empirically: a run whose plan has `breaks: []` exits 0 having played zero matches and made zero
cluster calls, yet the ledger holds a plan row with the plan file's hash:

```
empty-breaks run: exit 0 | matches: 0 | cluster_up calls: 0
plan rows: [('9865bd01…',)] | plan file sha: 9865bd01…
```

The docstring at `src/pager_duel/cli.py:1089` ("stored with the run's first match") therefore
misstates when the hash lands; a run that crashes before its first match still has one stored.
Note `RunLedger.plan_hash`'s own docstring (`src/pager_duel/ledger.py:237`, "stored when it
started") agrees with the code and contradicts the guard's docstring. No behavior depends on it.

RESULT: 2 confirmed, 0 rejected

## Response

The check confirmed both findings, including the blocking one, with an end-to-end
reproduction: a legacy-shaped ledger (match rows, no plan row) resumed with an edited plan
exited 0 and stored the edited plan's hash as the run's identity.

- **Finding 1 (a pre-fix ledger adopts an edited plan) — fixed, failing test first.**
  `RunLedger` gains `started()`: whether the ledger holds any match or accepted-break mark.
  `_guard_plan_identity`'s no-hash branch now refuses when the run has started — the plan it
  began with is unknowable, so a resume would adopt the current file blindly; the error names
  the run id and gives the remedies (start a new run with `--run-id`, or finish the old one by
  hand). A fresh ledger never reaches the branch, because the guard stores the hash before the
  first match. `test_a_run_from_before_the_guard_refuses_a_resume` failed before the fix with
  `AssertionError: assert 0 == 1` — the run resumed and exited 0, exactly the silent adoption
  the issue reports — and passes after. The existing no-payload gap test now seeds the plan's
  hash beside its done mark, the way a real first run leaves it, so it keeps testing the gap
  branch rather than the legacy one.
- **Finding 2 (the docstring claimed the hash rides the first match) — fixed.** The docstring
  now says the hash is stored when the run starts, before its first match, and describes the
  legacy-ledger refusal.
- Unit tests for the ledger's new surface ride along in `tests/test_ledger.py`: the hash
  round-trips, the first store wins (a later store never rewrites the run's identity), and
  `started()` flips on the first mark.

Suite after the fixes: `uv run pytest --ignore=tests/cluster -q` → 488 passed, 9 skipped
(was 485).
