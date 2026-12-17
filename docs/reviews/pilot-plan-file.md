# Review record: the pilot plan file

Branch docs/pilot-plan-file, commit 233d8fe, base main at 9d55e83.
Task 4 of docs/plans/m5.md: runs/pilot.yaml and the committed-file test.
The parked owner issue (task 4 step 3) is filed separately, after this pull request merges and after issue #91's fix lands; see the Response below.

## Review

Scope: `runs/pilot.yaml` (new, 49 lines) and one new test in `tests/test_ledger.py`, checked against `.superpowers/sdd/m5/task-4-brief.md`, `docs/north-star.md`, and the rulings in `docs/plans/m5.md` (task 4 plus ruling steps in the milestone's decisions section). The parked issue carrying the owner handoff comes after this PR and is not in the diff.

### Findings

None.

### What was checked

1. **The grid matches the plan's rulings exactly.** `runs/pilot.yaml`: 20 `breaks` entries, all `free` (counted in the file); `breaker_models` and `oncall_models` both `[qwen4-35b, claude-opus-5-5, claude-sonnet-5-5]` in that order; `cap_usd: 400`; `shop: real`; `cluster: pager-duel`; `recordings_dir: recordings/pilot`; `seen: []`. This matches the task-4 brief's step-1 list and the milestone's rulings: cap 400 (joint cap enforced against the global budget ledger), the three-model default grid with a 7/7/6 split, and `recordings/pilot/` as the pilot's group (the group rule is the immediate parent directory under `recordings/`).

2. **The comment block says what the brief requires.** It states the owner starts the run (north star section 9, with the exact command `pager-duel run --plan runs/pilot.yaml --hosted`), the four-model variant (add `gpt-oss-120b` to both lists once issue #76's server runs, five entries per model, at most 80 matches), and the `--model-url` flag it names exists (`src/pager_duel/cli.py` has the `--model-url` argument and the second-local-model gate). The "seven, seven, six entries" claim matches the run command's actual cycle: `cli.py:786` assigns `breaker_specs[free_count % len(breaker_specs)]`, so with the model list's order the first two models get 7 and the third 6. "At most 60 matches" is 20 breaks × 3 on-call models. "A stopped run resumes from this same file" matches the resume design.

3. **The test pins the committed file's shape and reads it the repo's way.** `tests/test_ledger.py:392` (`test_the_committed_pilot_plan_file_is_the_owner_grid`) calls `parse_run_plan` on the committed file and asserts every field the brief lists, including model order and `seen == []`. It reads the file with a bare relative `Path("runs/pilot.yaml")`, the same pattern the recording-reading tests use (`tests/test_results.py:12-13, 167` use bare `Path("recordings/...")`). It pins only the file's shape, not the cycling mechanism, exactly as the brief said (cycling is pinned by task 2's tests; confirmed the mechanism exists at `cli.py:786`).

4. **The test runs green.** `uv run pytest tests/test_ledger.py -q` → `42 passed in 0.54s`, matching the controller's stated 42. The red-first claim is plausible and consistent: before the file existed, the test fails with `ValueError: The plan file runs/pilot.yaml does not exist.` from `ledger.py:336`, which is the branch I confirmed in the source.

5. **No side effects, as claimed.** `runs/` holds only `pilot.yaml` (the only tracked file there), and `.runs/` holds `budget.db` plus the task-3 `validation`/`validation-standin` entries only — no pilot entry.

6. **Known cosmetic quirk, correctly left alone.** The no-hosted refusal message names each hosted model twice (breaker side and on-call side joined without dedup). The controller flagged it and this PR does not touch that code; it is a message-clarity issue for a separate PR at most, and the brief's step 2 only required that the refusal happen, exit non-zero, and name the flag — which the recorded run shows.

7. **Diff size and conventions.** 65 added lines across two files, one purpose (the plan file plus its shape test), commit title `docs(runs): the pilot plan file` as the brief specifies.

Verdict: APPROVE

## Check

Checked the review's zero findings against the code, base `main` at 9d55e83.
Read-only work plus one pytest run; the repository working tree was not modified (`.superpowers/` is git-ignored, `.gitignore:16`).
Scratch directory: `/tmp/pager-duel-check-task4/`.

### 1. The file matches the Task 4 rulings field for field — CONFIRMED

Read `docs/plans/m5.md` myself.
Task 4 step 1 (line 158) requires: 20 `free` entries; `breaker_models` and `oncall_models` both `[qwen4-35b, claude-opus-5-5, claude-sonnet-5-5]`; `cap_usd: 400`; `shop: real`; `cluster: pager-duel`; `recordings_dir: recordings/pilot`; `seen: []`; a comment block stating the four-model variant (add `gpt-oss-120b` once issue #76's server runs) and that the owner starts the run.
The pilot-grid ruling (decisions section) fixes the same three models "as both breaker and on-call models, 20 breaks split 7/7/6 by the run command's existing cycle" in the listed order, and the group ruling makes `recordings/pilot` the pilot's group.

Parsed the committed file directly:

```text
$ uv run python -c "... parse_run_plan(Path('runs/pilot.yaml')) ..."
breaks: 20 all free: True
breaker: ['qwen4-35b', 'claude-opus-5-5', 'claude-sonnet-5-5']
oncall: ['qwen4-35b', 'claude-opus-5-5', 'claude-sonnet-5-5']
cap: 400.0 shop: real cluster: pager-duel
rec_dir: PosixPath('recordings/pilot') seen: []
```

Every field matches the ruling, in the ruling's order.
The 7/7/6 split claim holds: `src/pager_duel/cli.py:786` assigns `breaker_specs[free_count % len(breaker_specs)]`, so 20 entries over three models give 7, 7, 6.
File ends with a trailing newline (`xxd`: `0a`), per the plan's conventions.

### 2. The pinned test runs green — CONFIRMED

```text
$ uv run pytest tests/test_ledger.py -q
..........................................                               [100%]
42 passed in 0.60s
```

### 3. The test genuinely pins the file — CONFIRMED

`tests/test_ledger.py` (`test_the_committed_pilot_plan_file_is_the_owner_grid`) asserts each field separately against the ruling's exact value: `breaks == ["free"] * 20`, both model lists equal to the ordered three-model list, `cap_usd == 400`, `shop == "real"`, `cluster == "pager-duel"`, `recordings_dir == Path("recordings/pilot")`, `seen == []`.
Any change to the committed file — a value, a model's position, one fewer break — fails exactly one of these assertions.

File absent fails the test too: `parse_run_plan` raises before any parsing, reproduced from a directory with no `runs/pilot.yaml`:

```text
$ cd /tmp/pager-duel-check-task4 && uv run --project ... python -I -c "parse_run_plan(Path('runs/pilot.yaml'))"
RAISES: The plan file runs/pilot.yaml does not exist.
```

This is the `FileNotFoundError` branch at `src/pager_duel/ledger.py:335-336`, as the review cited.

Bare-relative-path pattern: the new test reads `Path("runs/pilot.yaml")` with no anchoring, the same as the recording-reading tests —
`tests/test_results.py:12-13` (`WON = "recordings/m3/..."`, `REFUSED = "recordings/m3/..."`), `:55` (`Path("recordings/probe-qwen4-breaker.jsonl")`), `:167` (`Path("recordings").rglob("*.jsonl")`);
`tests/test_site.py:45,56,70,79,109,118-119` all pass bare `Path("recordings")`.
All depend on pytest running from the repo root, exactly as this test does.
CONFIRMED.

### 4. No side effects — CONFIRMED

`git status --porcelain` printed nothing before any of my commands and nothing after the pytest run (the report file is under the git-ignored `.superpowers/`).
`runs/` holds only `pilot.yaml`; `.runs/` holds only `budget.db`, `validation`, `validation-standin` — same before and after; no pilot entry, nothing new created.

### 5. The comment block says what it must — CONFIRMED

From the diff, the block in `runs/pilot.yaml` states the owner starts the run (naming north star section 9 and the exact command `pager-duel run --plan runs/pilot.yaml --hosted`) and describes the four-model variant: add `gpt-oss-120b` to both lists once issue #76's server runs, five entries per model, at most 80 matches, passing `--model-url` naming that server's address.
The named flag exists: `src/pager_duel/cli.py:76,142-157` define the second-local-model handling and `:773` gates it, with the `--model-url` argument registered in the CLI.

### 6. The refusal-message quirk is real and untouched — CONFIRMED

`src/pager_duel/cli.py:765-770` (the run command's hosted gate):

```python
hosted = [spec for spec in [*breaker_specs, *oncall_specs] if spec.hosted]
if hosted and not args.hosted:
    names = " and ".join(spec.name for spec in hosted)
```

The two lists are joined without dedup, so a model on both sides appears twice in the message — and with `pilot.yaml`'s grid both hosted models are on both lists, so the refusal would name four models for two.
The diff touches only `runs/pilot.yaml` and `tests/test_ledger.py` (`git diff 9d55e83...HEAD --stat`: 2 files, 65 insertions), so this PR does not touch that code.
The review's "leave it alone, separate PR at most" is consistent with the plan: task 4 step 2 required only that the refusal happen, exit non-zero and name the flag.

### Verdict

The review's APPROVE stands: all six of its checked points reproduce against the code and the real test run, and its zero findings are sound.

## Response

No findings to answer.
The review approved with zero blocking and zero non-blocking findings; the checker confirmed all six points the review checked, each with reproduced evidence:

1. The file matches the Task 4 rulings field for field: 20 `free` entries, both model lists in the ruling's order, `cap_usd` 400, `shop` real, `cluster` pager-duel, `recordings_dir` recordings/pilot, `seen` [].
2. The pinned test runs green: `uv run pytest tests/test_ledger.py -q` — 42 passed.
3. The test genuinely pins the file: every field is asserted against the ruling's value, and the test fails with the file absent — `parse_run_plan` raises "The plan file runs/pilot.yaml does not exist." at src/pager_duel/ledger.py:336.
4. It uses the same bare-relative-path pattern as the recording-reading tests (tests/test_results.py, tests/test_site.py).
5. No side effects: the working tree is clean and the test creates nothing under `.runs/` or `runs/`.
6. The comment block states the owner starts the run and describes the four-model variant with `--model-url`; the refusal-message quirk (hosted models named twice, no dedup across the two sides' lists) is pre-existing in src/pager_duel/cli.py and untouched by the diff.

Nothing to fix, so no new test was needed.

Plan steps 1 and 2 are ticked in this commit.
Step 3's commit happened (233d8fe); its issue filing is deferred by ruling — the parked issue is filed after this pull request merges and after issue #91's fix lands, so the handoff cites the merged state and a pilot-robust codebase.
The step's tick travels with that fix's pull request.
