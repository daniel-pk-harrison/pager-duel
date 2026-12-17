# Review record: scripted-recording names

The review loop for the pull request that fixes issue #72: scripted matches now write the name
the run composed. `play_match` gained a `recording` parameter, and the run composes
`<stamp>-<label>-<oncall>.jsonl` per on-call model for every entry, free and scripted alike.

A fresh subagent reviewed the diff (main...b6e973b) against the north star and the task; a
second fresh subagent tested each finding against the checked-out code and reproduced it where
it could. Neither saw the controller's reasoning. Their reports follow as written, headings
demoted to fit this record, then the response.

## Review


Reviewed against docs/north-star.md, issue #72 ("What is needed"), and the project's rules.
Checked: the full diff; `play_match` and `play_replayed_match` in `src/pager_duel/match.py`;
`cmd_match`, `cmd_run`, `_run_recordings`, `_run_entry`, `_run_scripted_match`, `_run_replay_match`,
`_run_one_match`, `_existing_recording`, `_EntryRecordings` in `src/pager_duel/cli.py`; every
`play_match` call site (`cli.py:597`, `cli.py:1011`, `tests/cluster/test_match.py` x3,
`tests/test_match.py` x4, `tests/test_cli.py` fakes); the resume and done-skip paths; the red-test
evidence in `.superpowers/sdd/m3/scripted-recording-red.txt`. Ran `uv run pytest tests/test_match.py
tests/test_cli.py -q` (117 passed), `uv run ruff check` (all checks passed), `uv run ruff format
--check` (129 files already formatted), `uv run pyright` (0 errors).

No blocking findings. The fix does what issue #72 asks: the run composes
`<stamp>-<label>-<oncall>.jsonl` per scripted on-call match, hands each to `play_match` through the
new optional `recording` parameter, and the name checked before the cluster is the name written —
the same shape `play_replayed_match` already took. `cmd_match` and the cluster tests call
`play_match` without `recording` and keep the old play-time composition (keyword-only parameter, so
no call site can break). The done-skip is keyed on ledger match keys, not recording names, and a
resumed run composes fresh names from its new stamp while the ledger still points at the old
recording — old recordings stay findable and completed scripted matches stay skipped.

### Findings

### 1. `_EntryRecordings` docstring in `src/pager_duel/cli.py` (lines 663–670) now states the opposite of the fixed behavior

- Place: `src/pager_duel/cli.py`, the `_EntryRecordings` dataclass docstring.
- Problem: it still says "a scripted match's path is composed the way `play_match` composes it, for
  the existence check — the engine names its own at play time." After this change the run hands the
  name over and the engine does not name its own; the diff updated the `_run_recordings` docstring
  but left this one directly above the changed function.
- What goes wrong: a reader (or the next fix) trusting this docstring believes the checked name and
  the written name can still diverge — the exact bug issue #72 closed — and could "restore" the old
  coupling or doubt the fix. The project rule is to write for a first-time reader as if the repo is
  public; a comment that contradicts the code it sits on is worse than none.
- Blocking: no. One docstring; the behavior and tests are correct. Fix in this PR's response.

### 2. No test pins the existence check for a scripted entry's composed name

- Place: `tests/test_cli.py`, `test_an_existing_recording_name_stops_the_run_before_the_cluster`
  (line 1633) and `test_a_scripted_entry_plays_once_per_oncall_model` (line 1509).
- Problem: the pre-cluster existence check is only tested against a free entry's invention name
  (`20261217T120000Z-free-0.jsonl`). Nothing pre-creates a scripted entry's composed name
  (`<stamp>-standin-wrong-port-<oncall>.jsonl`) and asserts the run refuses before `cluster_up`.
  The scripted run test pins the name that reaches `play_match`, and both sides read the same
  `_run_recordings` output, so the guarantee holds today — but a future change that made
  `_existing_recording` skip scripted entries, or that gave the check and the play different names,
  would not fail any test.
- What goes wrong: issue #72's guarantee ("the name checked before the cluster is the name
  recorded", for scripted entries) is protected only structurally, not by a test; the regression
  that reopened it would ship silently. The `_FixedDatetime` helper at line 1625 makes the test
  cheap: pre-create the per-oncall name, assert exit 1, "already exists", and `calls == []`.
- Blocking: no. The code is correct and the two new tests pin the composition and the write; this
  is a gap in pinning the check side.

### 3. Composed names inside one run are never checked against each other; a `free-<j>`-shaped break script can still merge two matches

- Place: `src/pager_duel/cli.py`, `_run_entries` (line 727, only the exact string `"free"` is
  reserved) and `_run_recordings` (line 760); `_existing_recording` (line 1117) checks names only
  against disk, not within the run. Recording files are opened in append mode
  (`src/pager_duel/recording.py`, `path.open("a")`).
- Problem: two entries can compose the same name. A break script named `free-0` (needs a
  `breaks/free-0.json` file; nothing refuses that label) composes the replay name
  `<stamp>-free-0-<oncall>.jsonl`, identical to free entry 0's replay name for the same on-call
  model. Their ledger keys differ (`scripted` vs the breaker model), so the done-skip does not
  prevent it, and the pre-cluster check passes because neither file exists yet. Both matches would
  append to one file — precisely the merge `_existing_recording`'s docstring promises cannot
  happen. (With the four known model names, no other collision shape is reachable.)
- What goes wrong: only for a deliberately or accidentally crafted break name; the run would
  record two matches in one file and the referee's recompute would see a merged recording. The same
  class of gap existed before this PR (the old shared scripted pre-name could collide with a free
  invention name), so it is not introduced here — this PR narrows the surface but does not make
  composed names provably unique within a run.
- Blocking: no. Contrived (requires a new breaks file named `free-<j>[-<model>]`), pre-existing in
  kind, and outside issue #72's scope. A one-line uniqueness check over the composed names in
  `cmd_run` (refuse duplicates like `_refuse_duplicate_breaks` does) would close it; worth an issue
  if the owner wants the guarantee airtight.

RESULT: 3 findings, 0 blocking

## Check


Checked each finding against the working tree at b6e973b.
Ran `uv run pytest tests/test_cli.py tests/test_match.py -q`: 117 passed, so the suite is green as reviewed.
Finding 3 was reproduced with a scratch test under /tmp (now deleted); the repo tree was not touched.

### Finding 1 — `_EntryRecordings` docstring states the opposite of the fixed behavior

**CONFIRMED.**

- `src/pager_duel/cli.py:663-670` — the `_EntryRecordings` docstring still reads:
  "a scripted match's path is composed the way `play_match` composes it, for the existence check — the engine names its own at play time."
- The diff changed exactly that behavior: `_run_entry` (`src/pager_duel/cli.py:1055-1060`) now hands `recordings.per_oncall[position]` to `_run_scripted_match`, which passes `recording=recording` into `play_match` (`src/pager_duel/cli.py:999-1017`).
- `play_match` (`src/pager_duel/match.py`) composes a name itself only `if recording is None`; a given name is written verbatim, as `test_an_explicit_recording_name_is_written_to_not_composed` in `tests/test_match.py` proves.
- The `_run_recordings` docstring (`src/pager_duel/cli.py:760-767`) was updated in the diff to say the run composes the name; the `_EntryRecordings` docstring eight lines above the changed function was not, so the two docstrings now contradict each other.

### Finding 2 — no test pins the pre-cluster existence check for a scripted entry's composed name

**CONFIRMED.**

- The only existence-check test is `test_an_existing_recording_name_stops_the_run_before_the_cluster` (`tests/test_cli.py:1633-1647`).
- It pre-creates one file: `20261217T120000Z-free-0.jsonl` (`tests/test_cli.py:1642`) — a free entry's invention name.
- `rg -n "standin-wrong-port-" tests/test_cli.py` hits only line 1537, an assertion on the name handed to `play_match`; no test pre-creates a scripted entry's composed name `<stamp>-standin-wrong-port-<oncall>.jsonl` and asserts exit 1, "already exists" and no `cluster_up` call.
- `rg -n "20261217T120000Z" tests/test_cli.py` confirms lines 1642/1646 are the only fixed-name fixtures.
- The full file pair passes (117 passed), so no other test covers the scripted check side; the guarantee rests on `_existing_recording` iterating the same `_run_recordings` output the play uses, untested.

### Finding 3 — composed names are never checked unique within a run; a `free-0`-shaped script merges two matches

**CONFIRMED, reproduced.**

Reachability against the current code:

- `_run_entries` reserves only the exact string `"free"` (`src/pager_duel/cli.py:727`); any other entry needs `breaks/<name>.json` to exist (`src/pager_duel/cli.py:741-745`), and `load_break` accepts any JSON array of Changes.
- `_refuse_duplicate_breaks` (`src/pager_duel/cli.py:676-682`) refuses only repeated identical strings; `"free"` and `"free-0"` are distinct, so the plan validates.
- The pre-cluster check `_existing_recording` (`src/pager_duel/cli.py:1117-1123`) tests disk existence only, never uniqueness within the run.
- Ledger keys differ — the free entry's replay key carries its breaker model, the scripted entry's carries `scripted` (`src/pager_duel/cli.py:750`) — so the done-skip cannot separate them.
- Both matches open the recording in append mode (`src/pager_duel/recording.py:31`, `path.open("a")`), so equal paths merge two matches into one JSONL.

Reproduction (scratch pytest under /tmp, deleted afterwards; test_cli's own `_patch_run_lifecycle` patches `cli.BREAKS_DIR` to tmp_path):

- Created `free-0.json` in the patched breaks directory; plan with `breaks: [free, free-0]`; faked `invent_break`, `play_replayed_match` and `play_match` to capture the `recording` kwarg.
- Output:

```
played: [('replay', 'qwen4-35b', .../recordings/20261217T102342Z-free-0-qwen4-35b.jsonl),
         ('scripted', 'scripted', .../recordings/20261217T102342Z-free-0-qwen4-35b.jsonl)]
cluster_up calls: 3
two matches share one recording path: True
1 passed in 0.60s
```

- The run passed the pre-cluster check (no files on disk), brought the (faked) cluster up, and handed two different matches — the free entry's replay and the scripted `free-0` match — the identical path.
- With real play, `append_event` would append both matches' events into that one file, the merge `_existing_recording`'s docstring promises cannot happen.

RESULT: 3 confirmed, 0 rejected

## Response

The checker confirmed all three findings and rejected none. All three are fixed in commit 26298d5 ("fix(run): refuse a run whose breaks compose one recording name").

### Finding 1 — `_EntryRecordings` docstring contradicts the fixed behavior

Fixed. The docstring now says the run composes every name, scripted matches included, and that `play_match` writes the name it is given instead of naming at play time. The `_run_entries` docstring also lists the new refusal. Docstring only — no behavior change, so no test was required.

### Finding 2 — no test pins the pre-cluster existence check for a scripted name

Fixed with `test_an_existing_scripted_recording_name_stops_the_run_before_the_cluster` (tests/test_cli.py): it pre-creates `<stamp>-standin-wrong-port-<oncall>.jsonl` under the fixed clock and expects exit 1, "already exists" naming the file, and no `cluster_up` call. The test passes against the fixed code: it pins the check that issue #72's fix aligned, so the name checked before the cluster is the name the match writes. It is a coverage test for behavior the fix already changed, not a further behavior change, so failing-test-first does not apply.

### Finding 3 — two entries can compose one recording name

Fixed with a guard: `_refuse_colliding_labels` (src/pager_duel/cli.py) refuses a plan whose entries compose the same label — the reachable case is a break script named like a free entry's position (`free-0`) — before any cluster exists. It raises `ValueError` like the other plan-content refusals, so the error names the plan's entry.

Failing test first: `test_a_script_named_like_a_free_entry_is_refused_before_the_cluster` (tests/test_cli.py). Before the guard, the run played both matches into one path:

```text
>       assert cli.main(["run", "--plan", str(plan_path)]) == 1
E       AssertionError: assert 0 == 1
...
1 failed in 0.77s
```

After the guard it is refused with exit 1 naming the label, and no cluster is built. The checker's end-to-end reproduction (two matches sharing `...-free-0-qwen4-35b.jsonl`) is the same scenario the test now pins.
