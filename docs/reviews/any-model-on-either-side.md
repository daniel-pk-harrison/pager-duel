# Review record: any model on either side

The review loop for milestone 3, task 4 (`feat(match): any model on either side, gated by the
cap`, branch `feat/any-model-on-either-side`, base d3f3ed8, head 512f650), recorded per
AGENTS.md: a fresh reviewer examined the diff against the task brief and the north star, a
second fresh subagent tested each finding and marked it confirmed or rejected, and the response
below is the controller's — what was fixed, with the test that failed before each fix, and what
was left, with why.

The reviewer's and checker's reports are copied below with their headings demoted one level, so
this record's three mandated headings each appear exactly once; wording is unchanged. Private
paths are redacted.

## Review

Reviewed: `a9bbee0` on `feat/any-model-on-either-side`, base `d3f3ed8` (main).
Files: `src/pager_duel/models.py`, `src/pager_duel/cli.py`, `tests/test_cli.py`, `tests/test_models.py`, `docs/plans/m3.md` ticks.
Against: `.superpowers/sdd/m3/task-4-brief.md`, `docs/north-star.md`, `AGENTS.md`.

### Review

#### Findings

**F1 (minor, non-blocking). Stale milestone-1 wording in probe-breaker's refusals.**
`src/pager_duel/cli.py` `require_local_model` (lines 99-111) and the `probe-breaker --model` help (line 692).
The brief keeps probe-breaker's local-only gate, and the gate behaves correctly. But the messages still say
"hosted models arrive in milestone 3", "Milestone 1 accepts only qwen4-35b" and "(the second local model
arrives in milestone 3)" — after this change milestone 3 is the current milestone and both models do play,
via `match`. What goes wrong: a user who tries `probe-breaker --model gpt-oss-120b` is told the model has
not arrived yet, when the truth is that the probe is local-only. Wording only; no behavior pinned by the
brief changes if it were reworded except the two existing tests' `match="milestone 3"` patterns. Fix or
defer at the implementer's call; does not block.

**F2 (minor, non-blocking). The reservation ledger is left unclosed on some post-gate exits.**
`src/pager_duel/cli.py` `cmd_match`. Once `_model_gates` opens the ledger (only for a hosted run that
passed every gate), three exits never call `ledger.close()`: an invalid cluster name (`require_cluster_name`
raises `SystemExit` at line 436, after the gate at line 435), a malformed break script or any
`OSError`/`ValueError` from the pre-play body (return 1 at line 515), and the `play_match` failure path
(return 1 at line 506, the report's decision 5). The refusal path inside `_model_gates` does close (line
425), so the handling is inconsistent. What goes wrong: at most a `ResourceWarning` when the connection is
GC'd; committed spend is durable regardless (autocommit) and the process exits right after. Task 5 reworks
the spend report and should close the ledger in a `finally`. Does not block.

**F3 (observation for task 5, non-blocking). A missing or empty key file surfaces only after the cluster is up.**
`src/pager_duel/cli.py` `_adapter_for` (line 127) calls `read_keys()[0]` when the factory builds a hosted
agent, which happens inside `play_match` — after `cluster_up` and after the warm-up rounds. The failure is
clean (`error: No key file...`, exit 1, teardown runs), and neither the brief's Produces block nor the
Review Focus lines list the key file among the must-fail-before-cluster inputs (unknown model, missing break
script, cap the ledger cannot cover), so this is not a spec break. What goes wrong: a hosted run with no key
file burns a full cluster bring-up and warm-up before failing. Lazy adapter construction is also what keeps
every test away from the real key file (report decision 7), which is the right call for task 4. Task 5
introduces the `KeyRing` and owns key failover; it should consider a key-presence pre-check in `_model_gates`
with a test seam. Does not block.

#### Recorded departures, judged

1. **`require_local_model` kept (brief says "is deleted").** Acceptable. The same brief sentence requires
   "probe-breaker keeps its own local-only gate", and this function is that gate; deleting it would mean
   duplicating its body for no behavior change. The docstring now names probe-breaker as its caller, the
   `--on-call` path no longer calls it, and the probe refusal tests still pin the behavior. This serves the
   pinned behavior; the leftover is wording only (F1).
2. **`--breaker-model` parser default `None`, effective default `qwen4-35b`.** Acceptable and necessary.
   With a literal default, "passing it with `--break`" would be undetectable and the required `SystemExit`
   impossible. `_model_gates` resolves the effective default (line 400-402) and the help text states it.
3. **Spend line on the success path only.** Acceptable: the brief says "after a hosted match". The open
   connection on failure exits is F2, minor.
4. **`seen_fingerprints` seeded with the resolved breaker name** (line 450) instead of always `qwen4-35b`.
   Acceptable: correct per-model dedup, the plan's stated intent ("the repeat rule is per model"). In
   scripted mode the value is unchanged (`SCRIPTED_BREAKER`), and in free mode with the default breaker it
   is unchanged (`qwen4-35b`), so no existing behavior shifts.
5. **`--hosted`/`--cap` without a hosted side allowed and ignored.** Acceptable: the brief gates only what
   a hosted side requires.

#### Verified correct

- **Registry.** `models.ModelSpec` is a frozen-slots dataclass with `name: str`, `hosted: bool`;
  `KNOWN_MODELS` is the exact 4-tuple in the brief's order; `resolve_model` raises `ValueError` listing the
  known names (`src/pager_duel/models.py`). `tests/test_models.py` covers all four names, the tuple, and the
  unknown-name error.
- **Gates all run before `cluster_up`.** `_model_gates` is the first statement of `cmd_match` (line 435);
  `cluster_up` is at line 453. Every refusal test stubs `cluster_up` with a recorder and asserts `calls == []`,
  proving the property rather than assuming it.
- **The gate set.** `--breaker-model` with `--break` exits naming both flags (lines 395-399); hosted name
  without `--hosted` exits (414-416); `--hosted` without `--cap` exits (417-418); `--cap` of 0 or negative
  exits (419-420); unknown model exits with the listing (403-407); `gpt-oss-120b` without `--model-url`
  exits naming the flag (409-410). All exercised by the brief's test list, all present.
- **Reservation math.** `RESERVATION_USD` = 1.60 per Opus side, 0.80 per Sonnet side (line 68), exactly
  twice the design section 12 per-side estimates; summed over the hosted sides (line 421, so a both-hosted
  free match reserves 2.40); checked with `BudgetLedger.fits` over `_budget_ledger(cap)`; the refusal prints
  the reservation and the remaining (426-428). The ledger path is `.runs/budget.db` under the repo root from
  the module-level `_budget_ledger(cap)` helper the tests monkeypatch (114-116). `fits` boundary checked
  directly: remaining 0.80 fits 0.80, refuses 0.81.
- **Adapters.** Hosted side builds `HostedAnthropicAdapter(read_keys()[0], name)` (line 127), exactly as
  pinned; `gpt-oss-120b` builds `LocalOpenAIAdapter(model_url, name)`; the standard local model keeps the
  shared server. `OncallAgent` in both factories gets `max_steps=plan.oncall_max_steps` and
  `wall_clock_s=plan.wall_clock_s` (250-256, 275-281), and `OncallAgent.__init__` accepts both.
- **Spend line.** `hosted spend committed: $X of $Y cap` from the ledger after a hosted match (527-530),
  matching the brief's format.
- **Key hygiene.** No key-like string in the diff (`git diff d3f3ed8..a9bbee0 | grep -iE "sk-ant|api_key"`,
  only the synthetic `sk-ant-test-key-not-real` from task 1's tests). The adapter carries the key only in
  the `x-api-key` header and never embeds it in an exception (`models.py` 534, 546-559). No test reads
  `KEYS_PATH`: the plan-capture tests stub `play_match` and the factories build adapters lazily, so
  `read_keys` is never reached. `.superpowers/` (including the report) is git-ignored; the `no_home_paths`
  gate passes.
- **Unchanged scope.** The diff touches no referee, prompt, tool or cluster-lifecycle code; `cmd_match`'s
  lifecycle and teardown are as before. The scripted factory's signature change has exactly one call site.
- **Test quality.** The brief's step-1 test list is complete (twelve cases, including both plan-capture
  tests with `oncall_model`/`breaker_model`/`break_name is None` assertions and the both-factories limits
  test capturing constructor kwargs against the plan's own values, in the file's existing style). No sleeps,
  no network, no cluster; ledgers live under `tmp_path`; after the full suite there is no `.runs/` at the
  repo root.
- **Commit and plan.** Title matches the brief's step 6 exactly, with the `Assisted-by: Qwen4-35B-A3B`
  trailer; the six task-4 checkboxes are ticked in `docs/plans/m3.md`; the diff is 393+/34- over 5 files —
  over the soft 400 but far under CI's 800, and mostly tests.

#### Commands run (real output summaries)

```
uv run pytest tests/test_cli.py tests/test_models.py -q   → 60 passed in 8.94s
uv run pytest --ignore=tests/cluster -q                   → 405 passed, 9 skipped in 44.88s
uv run ruff check .                                       → All checks passed!
uv run pyright                                            → 0 errors, 0 warnings, 0 informations
uv run python gates/run.py                                → no_home_paths, recording_schema,
                                                            recording_validation, strict_types; exit 0
fits-boundary probe (temp ledger, cap 400, committed 399.20) → fits(0.80)=True, fits(0.81)=False
cli.main probe: free match with --breaker-model scripted  → SystemExit listing the four known names,
                                                            raised at the gate, before any cluster call
ls .runs (after the full suite)                           → no such directory
git status                                                → clean; HEAD a9bbee0 on
                                                            feat/any-model-on-either-side
```

No cluster, Docker, kubectl, kind, port-9932 or network command was run; the key file under
`~/.config/pager-duel/` was never opened.

### Verdict

3 findings, none blocking: F1 stale probe-breaker wording, F2 unclosed ledger on some post-gate exits,
F3 key-file failure surfacing after cluster bring-up (task 5 territory). The spec is met: every pinned name,
signature, default, gate and the reservation math are present and proven by tests that stub the cluster.
The recorded departures all serve the brief. Clear to merge.

## Check

Checked the three findings in `task-4-review.md` against `a9bbee0` (base `d3f3ed8`) on `feat/any-model-on-either-side`.
Repo state at check time: HEAD `a9bbee0`, `git status --porcelain` empty, no `.runs/` at the repo root.
No cluster, Docker, kubectl, kind, port-9932 or network command was run; `~/.config/pager-duel/` was never opened.
Probes ran from a scratch directory under `/tmp/pager-duel/` with `uv run python` against the repo's venv.

Sanity: `uv run pytest tests/test_cli.py tests/test_models.py -q` → 60 passed in 8.85s.

### F1 — Stale milestone-1 wording in probe-breaker's refusals

**Place and claim.** `src/pager_duel/cli.py` `require_local_model` (lines 99-110) and the `probe-breaker --model` help (line 692)
still say "hosted models arrive in milestone 3", "Milestone 1 accepts only qwen4-35b" and "(the second local model arrives in
milestone 3)", after this change makes both hosted models playable via `match`.

**Test.** Called `cli.require_local_model` for both a second local name and a hosted name, and printed the `probe-breaker --help`
output, in the probe script. Also read `cmd_probe_breaker` (cli.py lines 573-597): `require_local_model` is its first statement,
before `cluster_up`, so the gate behavior itself is correct.

**Evidence.**

```text
probe-breaker --model gpt-oss-120b -> SystemExit: milestone 1 accepts only the local model qwen4-35b;
  'gpt-oss-120b' is not known to it yet (the second local model arrives in milestone 3).
probe-breaker --model claude-sonnet-5-5 -> SystemExit: claude-sonnet-5-5 is a hosted model:
  hosted models arrive in milestone 3, with the spending cap. Milestone 1 accepts only qwen4-35b.
help line: --model MODEL   the breaker model (milestone 1: qwen4-35b)
```

Milestone 3 is the current milestone (this commit is its task 4, `docs/plans/m3.md` ticks included), and the north star says
"Any model can play either side" — after this commit both hosted models do play, behind `--hosted` and `--cap`.
The brief pins the behavior ("`probe-breaker` keeps its own local-only gate"), not the wording, so the messages are real
stale user-facing text: a user is told a model has not arrived when the truth is the probe is local-only.
One test pins the stale phrase: `test_probe_refuses_a_hosted_model_before_touching_the_cluster` matches `match="milestone 3"`,
so a reword must update it.

**Verdict: CONFIRMED. Not blocking** (stale copy; the pinned gate behavior is intact).

### F2 — The reservation ledger is left unclosed on some post-gate exits

**Place and claim.** `src/pager_duel/cli.py` `cmd_match`: once `_model_gates` opens the ledger for a hosted run that passed
every gate (line 422), three exits never call `ledger.close()` — an invalid cluster name (`require_cluster_name` SystemExit at
line 436), an `OSError`/`ValueError` from the pre-play body (return 1 at line 515), and the `play_match` failure path
(return 1 at line 506). The refusal inside `_model_gates` does close (line 425).

**Test.** Two probes in one script: `cli._budget_ledger` monkeypatched to a `BudgetLedger` subclass whose `close()` sets a flag,
`cluster_up` monkeypatched to raise `AssertionError` (never reached), then (A) `cli.main` with a hosted on-call and an invalid
`--name`, and (B) `cli.main` with `--break no-such-script`, a hosted on-call and `--keep` (skips teardown; the script load at
line 442 precedes `cluster_up`). Also inventoried every `close()` call in cli.py.

**Evidence.**

```text
exit A (invalid cluster name): SystemExit('not-ours' is not this project's cluster: ...); ledger.close() called: False
error: [Errno 2] No such file or directory: '<repo>/breaks/no-such-script.json'
exit B (missing break script): return 1; ledger.close() called: False
rg -n "ledger.close" src/pager_duel/cli.py → 425: ledger.close()   529: ledger.close()
```

The only two closes in the file are the `_model_gates` refusal (425) and the success path (529); the play_match-failure path
(504-506) has none either, by the same inventory. Consequence as claimed and no worse: `BudgetLedger` connects with
`autocommit=True` (ledger.py line 27) and `close()`'s own docstring says every write is already durable (lines 65-67), an
autocommit connection holds no lock between statements, and an unclosed `sqlite3` connection is finalized at GC — so at most a
`ResourceWarning`. The inconsistency with the closing refusal path is real.

**Verdict: CONFIRMED. Not blocking** (resource-hygiene note; the reviewer names task 5, which reworks the spend report, as the
place to close the ledger in a `finally`).

### F3 — A missing or empty key file surfaces only after the cluster is up

**Place and claim.** `src/pager_duel/cli.py` `_adapter_for` (line 127) calls `read_keys()[0]` when the factory builds a hosted
agent, which happens inside `play_match` — after `cluster_up` and after the warm-up rounds. The failure is clean
(`error: No key file...`, exit 1, teardown runs) and the brief does not list the key file among the must-fail-before-cluster
inputs, so this is not a spec break; it is a wasted bring-up and task 5 territory.

**Test.** Called `read_keys` on a missing path and an empty file under `/tmp/pager-duel/` (never the real `KEYS_PATH`), and
inspected where `read_keys` is referenced (`inspect.getsource` on `_model_gates` and `_adapter_for`). Read the call ordering:
`cmd_match` builds the factory closures at lines 481-485 but never calls `make`; `play_match` calls `agent_factory` at match.py
line 420 (breaker) and line 477 (on-call), both after the warm-up loop (lines 408-413) and after `cluster_up` (cli.py line 453).
The `ValueError` it raises propagates through `asyncio.run` into `cmd_match`'s `except (OSError, ValueError)` (lines 504-506,
513-515), which prints `error: ...` and returns 1, with teardown in the `finally` (cli.py 516-519) and inside `play_match`
(match.py 519-524).

**Evidence.**

```text
missing key file -> ValueError: No key file. The owner supplies the hosted-model keys in /tmp/..., one per line.
empty key file -> ValueError: The key file holds no keys. The owner supplies the hosted-model keys in /tmp/..., one per line.
read_keys appears in _model_gates (pre-cluster): False
read_keys appears only inside _adapter_for (lazy, called by the factory): True
```

Every element of the claim holds: the failure is a clean caught `ValueError` with teardown, it happens after the cluster is up
and the warm-up, and the brief's Review Focus 7 names only an unknown model, a missing break script and a cap the ledger cannot
cover — not the key file — so no pinned behavior is violated. Lazy adapter construction is also what keeps every test away from
the real key file.

**Verdict: CONFIRMED as an observation for task 5. Not blocking** (no spec break; task 5 introduces `KeyRing` and owns key
failover, and should weigh a key-presence pre-check in `_model_gates`).

### Summary

| # | Finding | Verdict | Blocking |
|---|---------|---------|----------|
| F1 | Stale milestone-1 wording in probe-breaker refusals and `--model` help | CONFIRMED | No — stale copy; pinned gate behavior intact |
| F2 | Ledger unclosed on three post-gate exits (invalid name, pre-play error, play_match failure) | CONFIRMED | No — resource hygiene; spend durable (autocommit), reviewer defers the `finally` fix to task 5 |
| F3 | Missing/empty key file surfaces after cluster bring-up | CONFIRMED | No — observation for task 5; not in the brief's pre-cluster must-fail list |

All three findings are confirmed on the evidence above; none blocks the merge.

## Response

All three findings were confirmed by the checker; none blocked. Two were fixed here, each with
a test that failed before the fix. One is carried to task 5.

## F1 — stale probe-breaker copy (confirmed, fixed)

The probe-breaker refusals and the `--model` help still told users that hosted models and the
second local model "arrive in milestone 3", although this commit makes both playable via
`match`. The gate behavior itself was correct and stays: the probe plays the shared local
server only.

Fix: `require_local_model` now names where a refused model does play (`pager-duel match
--on-call <name> --hosted --cap <USD>` for hosted names; "plays in `match`, not the probe"
for other names), the `--model` help says the probe plays only `qwen4-35b`, and two stale
milestone docstrings were corrected. The three tests that pinned the old wording were
rewritten to assert the new wording first, before the code changed:

```text
$ uv run pytest tests/test_cli.py -q
FAILED tests/test_cli.py::test_probe_breaker_refuses_a_hosted_model_and_points_at_match
FAILED tests/test_cli.py::test_probe_breaker_refuses_a_model_only_match_plays
FAILED tests/test_cli.py::test_probe_refuses_a_hosted_model_before_touching_the_cluster
```

(that red run carried the two F2 tests below too: `5 failed, 33 passed`). After the fix:
`uv run pytest tests/test_cli.py -q` → `38 passed`.

## F2 — the reservation ledger stayed open on post-gate exits (confirmed, fixed)

`close()` never ran on the invalid-cluster-name exit (the `SystemExit` from
`require_cluster_name` fired after the ledger was created) or on the missing-break-script and
`play_match` error returns. Spend stayed durable — the ledger is autocommit — but the run's
stderr filled with unclosed-sqlite ResourceWarnings, which this project's
`filterwarnings = ["error"]` turns into test failures when the garbage collector collects the
connection mid-run; the red run below surfaced exactly those warnings.

Fix: the cluster-name check moved before the ledger is opened, so a refused invocation never
creates `.runs/budget.db` at all; the ledger now closes in the command's existing `finally`,
on every exit path, reading the committed total before the close, and the success-path spend
line prints that captured total. Two new tests pin it, both red before the fix:

```text
$ uv run pytest tests/test_cli.py -q
FAILED tests/test_cli.py::test_a_break_script_that_cannot_be_read_closes_the_ledger
FAILED tests/test_cli.py::test_an_invalid_cluster_name_is_refused_before_a_ledger_exists
```

The first fails on the ledger's `closed` flag while the connection is open; the second fails
because a ledger was created before the name was checked. After the fix both pass, and the
full chain is green at the amended head: `407 passed, 9 skipped`, ruff format and check
clean, pyright `0 errors`, all four gates pass.

## F3 — the key file is only reached after cluster_up (confirmed observation, not acted)

A missing or empty hosted key file surfaces inside `play_match`, after the cluster is built
and warmed up: a clean `ValueError` with teardown, but a wasted cluster cycle. Not acted here:
the brief's before-cluster refusal list does not include the key file, and the lazy
construction is what keeps the CLI tests off the owner's key file entirely. Carried to task
5, whose brief covers the hosted adapter wiring: checking that a hosted side's keys exist and
read before `cluster_up` belongs there. Noted in the ledger.

## The implementer's four recorded departures

The reviewer judged all four acceptable, with reasoning in the report: `require_local_model`
kept as the probe's own gate; `--breaker-model` defaulting to `None` in the parser with
`qwen4-35b` effective (a literal default would make the `--break` conflict check impossible);
the spend line printing on the success path only; `seen_fingerprints` seeded with the resolved
breaker name instead of always `qwen4-35b` (required for correct per-model dedup with
`--breaker-model gpt-oss-120b`). No further action.

## Diff size

The amended head is 481 insertions / 46 deletions over five files: slightly over the 400-line
guide once the record-keeping tests count, well under CI's 800 limit. This record under
`docs/reviews/` does not count toward the pull request's size.
