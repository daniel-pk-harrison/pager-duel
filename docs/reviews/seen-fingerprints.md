# The repeat rule seeds from past recordings — review record

Milestone 2, Task 2: `match.seen_fingerprints` plus the CLI's `--seen` flag, seeding the referee's repeat rule from past recordings.
Branch `feat/seen-fingerprints`, range b269dfb..85c8515, 4 commits (346e082, c598bea, 646948e, 85c8515), 255 changed lines.
The reviewer received the diff package, the task brief, the north star, the plan's Global Constraints verbatim and AGENTS.md — not the implementer's report.
The checker received the reviewer's findings, the diff package, the brief and the north star, and re-ran a representative subset of the reviewer's green claims.
Both reports below are copied word-for-word, each report's H1 and the blank line after it removed.
One sanitization: the reviewer's verification line quoting the no-private-paths gate's grep pattern held the machine's literal username; it reads `<username>` here.
That is the only deviation.

## Review

Branch: `feat/seen-fingerprints`, commits 346e082, c598bea, 646948e, 85c8515 on base b269dfb.
Reviewer ran everything from CLI output only; no subagents, no cluster, no model calls.

## Verification performed

- Diff package `.superpowers/sdd/m2/review-b269dfb..85c8515.diff` checked against `git diff b269dfb..HEAD`: every added/removed line in `src/` and `tests/` is identical; only `docs/plans/m2.md` context was cut from my comparison slice.
- `uv run pytest --ignore=tests/cluster -q` → `329 passed, 8 skipped in 38.46s`.
- `uv run ruff format --check .` → `98 files already formatted`; `uv run ruff check .` → `All checks passed!`; `uv run pyright` → `0 errors, 0 warnings, 0 informations`.
- `uv run python gates/run.py` → `no_home_paths`, `recording_schema`, `strict_types` all pass.
- All four commits carry `Assisted-by: Qwen4-35B-A3B` (`git log | grep -c` → 4). Titles follow conventional commits; the feat commit matches the brief's required title.
- Size: 245 insertions, 10 deletions across 5 files (the plan tick is 10 checkbox lines) — well under 400.
- No private paths, names or machine details in the diff (grep for `/home`, `<username>` empty).

## Requirement-by-requirement against the brief

| Requirement | Where | Status |
|---|---|---|
| `match.seen_fingerprints(paths: Sequence[Path], breaker_model: str) -> frozenset[str]` | `src/pager_duel/match.py:112` | met, signature exact |
| No `match` event → `ValueError` naming the file | `match.py:126-127`, message `f"{path}: not a match recording; it holds no match event"` | met |
| Recording of a different `requested_breaker_model` contributes nothing | `match.py:128-129`, compares against the `match` event `play_match` writes at `match.py:343` | met |
| Union `fingerprint_set(event["diff"])` over `break` events; pre-break recordings contribute nothing | `match.py:130-132` | met |
| `--seen` repeatable, `action="append"`, `type=Path`, default empty | `src/pager_duel/cli.py:532-540` (build_parser) | met |
| Seeded into `plan.fingerprints_seen` | `cli.py:369` | met |
| Files read and validated before `cluster_up` | `cli.py:344` runs before `cli.py:347`; errors surface via the outer `except (OSError, ValueError)` at `cli.py:405` with `error:` on stderr, exit 1 | met |
| Seeded count printed | `cli.py:345-346`: `seeded N fingerprints from M recording(s)`, only when `--seen` was given | met |
| Works in both modes; scripted matches filter to `scripted` recordings | `cli.py:344` passes `LOCAL_MODEL if free else SCRIPTED_BREAKER`; scripted plan's `breaker_model` is `SCRIPTED_BREAKER` (`cli.py:364`), which is what its recordings record | met |
| Test `test_seen_fingerprints_come_from_the_same_models_recordings` | `tests/test_match.py` (union of two `qwen4-35b` recordings, `another-model` excluded) | met; can fail (a dropped filter would add the ConfigMap fingerprint) |
| Test `test_a_seeded_recording_makes_the_same_break_a_repeat` | `tests/test_match.py` | met; real round-trip proof — the second match's live diff (tuple pairs) must fingerprint into the recorded diff's seed set or `repeats` stays False and the test fails. Also asserts `repeats: true` on the break event, failed validation, `REPEAT_WHY` verdict, and no on-call `steps` event |
| Test `test_a_file_that_is_not_a_match_recording_is_a_clear_error` | `tests/test_match.py` (empty file, `ValueError` matching the path) | met; can fail |
| Test `test_a_recording_that_ended_before_the_break_contributes_nothing` | `tests/test_match.py` (match event only → empty frozenset, no error) | met; can fail |
| Test `test_a_missing_seen_file_is_a_clean_error_before_the_cluster_exists` | `tests/test_cli.py` (`cluster_up` monkeypatched to `pytest.fail`; asserts exit 1, `error:` and the path on stderr) | met; can fail |
| Fix `tricks.fingerprint` only if the round-trip test fails | `tricks.py` untouched; `_pair` (`tricks.py:199-202`) already unpacks two-element lists, and the matchers compare values, not pair shape — the test passed unmodified | met (condition never fired) |

No referee behavior changed: the diff touches `match.py` (seeding helper), `cli.py` (flag and wiring), tests, and the plan tick. The five rules and the repeat rule are untouched; `tricks.py` and `referee.py` are not in the diff.

## Findings

### 1. Minor — a `break` event without a `diff` key raises `KeyError`, not `ValueError`

- Place: `src/pager_duel/match.py:132` (`cast("list[Change]", event["diff"])`).
- Problem: a hand-built or foreign file that has a valid `match` event but a `break` event missing `diff` (or with a non-list `diff`) escapes as `KeyError`/`TypeError`, which the CLI's `except (OSError, ValueError)` does not catch — a traceback instead of the clean `error:` line.
- What goes wrong: only for inputs the writer never produces (every `break` event match.py writes carries `diff`, `match.py:402`), and `cmd_replay_break` already reads `breaks[-1]["diff"]` with the same unguarded style (`cli.py:436`), so this matches house behavior. The brief's error contract covers only the no-`match`-event case, which is handled.
- Blocks: no.

### 2. Minor — only the first `match` event decides the model filter

- Place: `src/pager_duel/match.py:128` (`match_events[0]`).
- Problem: if a file somehow held more than one `match` event (concatenated recordings), the filter reads only the first.
- What goes wrong: nothing in practice — one match per recording file is the format's invariant and the writer enforces it. Noted for completeness.
- Blocks: no.

### 3. Minor — scripted-mode `--seen` filtering is not exercised end to end through the CLI

- Place: `tests/test_cli.py` (new tests run free mode only).
- Problem: the brief's sentence "a scripted match seeds only from recordings whose breaker was also `scripted`" is implemented (`cli.py:344`) and the filter logic is unit-tested with a foreign model name, but no CLI-level test drives a scripted match with `--seen`.
- What goes wrong: nothing today — the code path is one expression shared with the tested free-mode path. The brief did not require a scripted CLI test.
- Blocks: no.

The extra CLI test `test_the_breaker_agent_gets_the_seeded_fingerprints_and_the_plan_limits` goes beyond the brief's test list but is sound: it pins the wiring (factory hands `BreakerAgent` the plan's seeded fingerprints and limits) through a real `--seen` parse with real file validation, calls no model (the agent is constructed, never run, and `BreakerAgent.__init__` only loads a prompt), and can fail if the wiring regresses.

## Verdicts

- **Spec compliance: yes.** Every interface, CLI behavior, error contract and test name the brief demands is present and working; the conditional `tricks.fingerprint` fix was correctly not needed and not made.
- **Task quality: approved.** Tests pass, ruff/pyright/gates clean, commits carry the credit line, size within budget, no referee behavior added, no private details. The three findings are minor edge-case notes, none blocking.

## Check

Checker ran every claim from CLI output only.
No cluster, no Docker, no model calls.
Scratch lived in `/tmp/pager-duel/check-task2-188040`, deleted after the run.
Branch `feat/seen-fingerprints`, HEAD 85c8515, base b269dfb.

## Finding 1 — a `break` event without a `diff` key raises `KeyError`, not `ValueError`

**CONFIRMED** (as a real behavior gap; the reviewer marked it non-blocking and minor, and that severity is right).

Reproduced with a hand-built recording file (one `match` event with `requested_breaker_model` `m`, one `break` event with no `diff` key) passed to `seen_fingerprints`:

```sh
uv run python -c "
from pathlib import Path
from pager_duel.match import seen_fingerprints
try:
    seen_fingerprints([Path('.../foreign.jsonl')], 'm')
except Exception as e:
    print(type(e).__name__, ':', e)
"
```

Output:

```text
KeyError : 'diff'
```

A non-list `diff` (`"diff": "not-a-list"`) raises:

```text
TypeError : string indices must be integers, not 'str'
```

Neither is a `ValueError`, so the CLI's outer handler at `src/pager_duel/cli.py:405` (`except (OSError, ValueError)`) does not catch it.
Driving the real CLI the same way the existing clean-error test does (`cluster_up` replaced by a raiser, so it is never reached — the failure happens earlier, at `cli.py:344`):

```text
  File ".../src/pager_duel/cli.py", line 344, in cmd_match
    fingerprints_seen = match.seen_fingerprints(seen_files, LOCAL_MODEL if free else SCRIPTED_BREAKER)
KeyError: 'diff'
ESCAPED: KeyError : 'diff'
```

A traceback, not the clean `error:` line — exactly as the reviewer described.

Reachability and house style, as the reviewer said:

- The writer always emits `diff` on break events (`src/pager_duel/match.py:402`), so files this repo writes never hit it.
- The existing style is the same: `src/pager_duel/cli.py:436` reads `breaks[-1]["diff"]` with the same unguarded cast.
- The brief's error contract covers only the no-`match`-event case, which is handled correctly (`match.py:126-127`, and the passing test `test_a_missing_seen_file_is_a_clean_error_before_the_cluster_exists`).
- Extra context the reviewer did not mention: `gates/checks/recording_schema.py:170-173` validates that every `break` event in `recordings/` has a list `diff` — so any recording committed to the repo is guarded at the gate; only a foreign `--seen` path outside `recordings/` reaches the raw `KeyError`.

## Finding 2 — only the first `match` event decides the model filter

**CONFIRMED** (the code reads `match_events[0]`, and the invariant the reviewer relies on holds; "harmless" is accurate).

Code: `src/pager_duel/match.py:128` compares `match_events[0].get("requested_breaker_model")` against `breaker_model`.

The invariant holds on the writer side:

- `play_match` emits exactly one `match` event per run (`match.py:338-361`, a single `world.emit` before any model call).
- Each match writes to a fresh timestamped file: `recording = recorder_dir / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{break_label}.jsonl"` (`match.py:324`), so one file per match in practice; `append_event` (`recording.py:20-23`) only appends a schema line when the file is new.

The only theoretical way to get two `match` events in one file is a filename collision (two matches starting in the same second with the same break label), which cannot happen: a match occupies a cluster for minutes. The `recording_schema` gate does not enforce one match per file, so the invariant is writer-enforced, not schema-enforced — matching the reviewer's "the writer enforces it".

## Finding 3 — no CLI-level test drives a scripted match with `--seen`

**CONFIRMED** (the gap exists as described; the brief does not require such a test).

`rg -n "seen" tests/test_cli.py tests/test_match.py` shows the CLI-level `--seen` tests are:

- `tests/test_cli.py:274` — `cli.main(["match", "--on-call", "qwen4-35b", "--seen", str(recording), "--keep"])` — free mode (no `--break`), factory wiring.
- `tests/test_cli.py:367` — `cli.main(["match", "--on-call", "qwen4-35b", "--seen", str(missing), "--keep"])` — free mode, clean missing-file error.

Every `--break` (scripted-mode) CLI invocation in the file (lines 28, 87, 112, 145, 161, 301, 333, 352) carries no `--seen`.
So no test runs `cmd_match` in scripted mode with `--seen`; the scripted filter is the single expression `LOCAL_MODEL if free else SCRIPTED_BREAKER` at `cli.py:344`, whose free-mode branch is unit- and CLI-tested.

The brief's test list requires exactly one CLI test — `test_a_missing_seen_file_is_a_clean_error_before_the_cluster_exists` — which exists and passes.
The reviewer's own note stands: the brief did not require a scripted CLI test.

## Spot-checks of the reviewer's green claims

All re-run fresh; all hold.

| Claim | Command | Output |
|---|---|---|
| Fast suite green | `uv run pytest --ignore=tests/cluster -q` | `329 passed, 8 skipped in 38.56s` |
| Gates green | `uv run python gates/run.py` | `gate: no_home_paths`, `gate: recording_schema`, `gate: strict_types`; exit 0 |
| Formatting | `uv run ruff format --check .` | `98 files already formatted` |
| Lint | `uv run ruff check .` | `All checks passed!` |
| Types | `uv run pyright` | `0 errors, 0 warnings, 0 informations` |
| Credit trailer on all four commits | `git log --format=%B b269dfb..HEAD \| grep -c "Assisted-by: Qwen4-35B-A3B"` | `4` |
| Size 255 changed lines (excl. uv.lock, pnpm-lock, recordings, docs/reviews) | `git diff --stat b269dfb..HEAD -- . ':(exclude)uv.lock' ':(exclude)pnpm-lock.yaml' ':(exclude)recordings/**' ':(exclude)docs/reviews/**'` | `5 files changed, 245 insertions(+), 10 deletions(-)` — 245 + 10 = 255 |

## Verdict

All three findings CONFIRMED as stated — each is real, minor, and correctly marked non-blocking; every green claim re-ran green.

## Response

No code changes.
The checker confirmed all three findings as accurate, minor and non-blocking; each is not fixed, for the reasons below.
The checker's spot-checks re-ran the reviewer's green claims and every one held: fast suite 329 passed / 8 skipped, gates exit 0, ruff format and check clean, pyright 0 errors, all four commits carry the trailer, 255 changed lines.

- F1 — a `break` event missing its `diff` key raises `KeyError` (or `TypeError` for a non-list diff) instead of `ValueError`, and escapes `cmd_match`'s `except (OSError, ValueError)` as a traceback.
  Not fixed: the recording writer always emits `diff` on break events, so the path is reachable only from hand-built or foreign files.
  The house style for reading recorded events is unguarded at every call site — `cmd_replay_break` included, which the checker confirmed — and guarding only this one would be inconsistent.
  A repo-wide hardening pass over recorded-file readers is out of Task 2's scope; the CLI still exits non-zero on such a file, with a traceback rather than a clean message.
- F2 — the model filter reads only `match_events[0]`.
  Not fixed: the checker confirmed the format's invariant holds — the writer emits exactly one `match` event per recording and a fresh timestamped file per match — so a multi-match file cannot be produced by the program, and reading the first event is correct under the invariant.
- F3 — no CLI-level test drives a scripted match with `--seen`.
  Not fixed: the brief did not require one, and the filtering logic (a recording whose breaker model differs contributes nothing) is unit-tested by the brief's first named test.
  Scripted-mode seeding is not a flow any milestone runs — Task 3's seeded match is free mode — so the CLI-level test can be added when the scenario becomes real.

Carry recorded for Task 3: `play_match` recording filenames collide at one-second granularity and `append_event` merges into an existing file — a pre-existing hazard the implementer hit as a test-harness collision.
Task 3 runs matches one at a time with distinct timestamps; watch for it there and fix it if a real match ever hits it.

Gate state at 85c8515, the implementer's chain re-confirmed by the checker: ruff format clean, ruff check clean, pyright 0 errors / 0 warnings, fast suite 329 passed / 8 skipped, `gates/run.py` exit 0.