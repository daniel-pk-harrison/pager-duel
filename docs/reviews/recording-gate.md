# Review record — the second break and the recording gate (Task 15)

Milestone 1, Task 15: the second scripted break (`breaks/standin-netpol-deny.json`), the recording gate (`gates/checks/recording_schema.py`) with its tests, and the second scripted match in `tests/cluster/test_match.py`.

Branch `test/second-break-recording-gate`, off `main` at 4554592.
The review and check below ran against head 7c35468 and cite line numbers at that commit.
The fix round added 7110a27, 233a31c, 99f287f, cdbbfc3 and 818dbd7 on top.

The two reports are copied verbatim under their headings.
The check report quoted one absolute repository path inside a traceback excerpt; it is shown repo-relative here.
No other edits.

## Review

Verdict: 0 blocking, 6 non-blocking findings. Spec compliance: pass — all four deliverables are present and match the brief; the code is sound and the checks I could run are green.

## Findings

### 1. Non-blocking — the gate crashes with a traceback on a recording that mixes non-object events with a verdict

- **Place:** `gates/checks/recording_schema.py:132-134` (`_verdict_problems`).
- **Problem:** The except clause catches only `ValueError`, `KeyError`, `TypeError`, but `recompute_verdict` (referee.py:167) calls `.get` on *every* event in the list. A `.json` recording whose array contains a non-object element (e.g. a bare JSON array or string) alongside a `verdict` event raises `AttributeError`, which propagates out of `check_recording` and `main` uncaught. `check_recording` does flag non-object events ("event N is not an object"), but it crashes in `_verdict_problems` before those problems are returned.
- **What goes wrong:** Reproduced directly:

  ```text
  UNCAUGHT AttributeError 'list' object has no attribute 'get'
  ```

  The gate still exits 1 (a traceback is a nonzero exit), so the bad recording is refused — CI cannot be fooled. But the failure is a raw traceback, not the located message the gate promises in its own docstring and tests: two sibling tests (`test_a_verdict_that_cannot_recompute_fails_with_a_message`, `test_a_malformed_diff_entry_is_a_located_message`) explicitly assert `"Traceback" not in err`. AGENTS.md requires the gate to "exit 1 with a clear message". The same class of uncaught `OSError` from `read_text` exists in `_jsonl_problems` (unreadable file), same consequence.
- **Blocks:** No. Fix: catch `AttributeError` too, or pass only dict events to `recompute_verdict`.

### 2. Non-blocking — `except json.JSONDecodeError, OSError:` reads as invalid Python 2, and its branch is untested

- **Place:** `gates/checks/recording_schema.py:102` (`_json_array`).
- **Problem:** The paren-less except tuple is legal on this repo's floor (requires-python >=3.15, PEP 758 — I verified the file compiles and the clause catches both exceptions on Python 3.15.0), but to most readers it looks like a syntax error, against AGENTS.md's "written for a reader seeing the repo for the first time". Additionally, no test writes an unparseable `.json` recording, so this except branch is never exercised.
- **What goes wrong:** Reader confusion in the repo's most-read kind of file (a gate); an untested branch can silently drift.
- **Blocks:** No. Fix: parenthesise the tuple and add one test for an unparseable `.json`.

### 3. Non-blocking — an empty `.json` array passes the scan while an empty `.jsonl` fails

- **Place:** `gates/checks/recording_schema.py:93` (`_json_array_problems`, the `if events and ...` guard).
- **Problem:** `recordings/empty.json` containing `[]` produces no problems: the guard skips the schema-event check on an empty list, `_events_of` returns `[]`, and no verdict check fires. The `.jsonl` path fails an empty file with "is empty".
- **What goes wrong:** A zero-event recording slips through "every file under recordings/ is a recording". A milestone reference to it is still caught (`check_milestones` flags empty recordings), so the milestone rule holds.
- **Blocks:** No. Fix: flag an empty array the way an empty jsonl is flagged.

### 4. Non-blocking — `breaks/standin-netpol-deny.json` has no trailing newline

- **Place:** `breaks/standin-netpol-deny.json` (last byte is `]`, verified with xxd).
- **Problem:** The sibling `breaks/standin-wrong-port.json` ends with `]\n`.
- **What goes wrong:** Cosmetic inconsistency between the two committed break scripts; some editors and tools flag the missing newline.
- **Blocks:** No.

### 5. Non-blocking (cannot verify here) — the second match depends on NetworkPolicy enforcement that nothing in the repo documents

- **Place:** `tests/cluster/test_match.py:167` (second match) and `src/pager_duel/cluster.py:95` (`cluster_up`, plain `kind create` with no CNI config).
- **Problem:** The break only fails checks if the cluster enforces NetworkPolicies. A default kind cluster enforces them from v0.24.0 (kube-network-policies inside kindnetd); CI pins kind v0.33.0 on ubuntu-24.04 (`.github/workflows/ci.yml:154`), so CI is fine. Older WSL2 kernels without the nft-queue module were reported to enforce silently not at all, and no repo file (README, design doc, cluster.py) records this requirement.
- **What goes wrong:** On an environment without enforcement the test fails loudly (validation's `checks_fail` rule goes false), so the risk is a confusing failure, not a wrong verdict. I could not re-run the cluster suite (forbidden in this review); the head commit reports "2 passed in 260.10s on a kind cluster", and the stand-in backend does carry the `app=standin, role=backend` labels the policy selects (manifests.yaml:26-37), the frontend is the backend's only client, and `/checkout` never reaches the backend (server.py) — so the asserted `catalog-api`-fails/`checkout`-passes split is coherent with the shop's design.
- **Blocks:** No. Suggest a one-line note (README or design doc) that the cluster check requires a kind version that enforces NetworkPolicies.

### 6. Non-blocking — pull request size is over the guideline

- **Place:** the PR as a whole: 525 insertions across 9 files.
- **Problem:** AGENTS.md asks for under 400 changed lines where possible (CI refuses over 800; recordings and review records excluded). The scope was set by the plan (gate + tests + second break + second match + the reset fix).
- **What goes wrong:** Nothing mechanically; a slightly larger review.
- **Blocks:** No.

## What was checked and passed

Read in full: `docs/north-star.md`, `.superpowers/sdd/m1/task-15-brief.md`, `review-4554592..7c35468.diff`, and on disk: `gates/checks/recording_schema.py`, `tests/checks/test_recording_schema.py`, `tests/cluster/test_match.py`, `src/pager_duel/referee.py`, `src/pager_duel/recording.py`, `src/pager_duel/tricks.py` (head), `src/pager_duel/cluster.py` (kind setup), `src/pager_duel/tools.py` (repair set), `shop/standin/manifests.yaml`, `shop/standin/checks.json`, `shop/standin/server.py` (routing), `.github/workflows/ci.yml`, `gates/run.py`, `gates/protected.txt`, `pyrightconfig.json`, `breaks/standin-netpol-deny.json`.

Spec compliance against the brief:

- `breaks/standin-netpol-deny.json`: creates `NetworkPolicy/backend-quarantine`, ingress-only, no rules, podSelector `app=standin, role=backend` — denies frontend→backend (frontend is the backend's only client); trick class `network-deny` asserted by `test_the_netpol_deny_script_creates_a_denying_policy` (`fingerprint_set([change]) == {"network-deny:backend-quarantine"}`); the fix is the policy's deletion (`invert_diff` → delete; `repair_delete` is in the on-call repair set, tools.py:347).
- `gates/checks/recording_schema.py`: scans every `.jsonl`/`.json` under `recordings/` recursively, checks first-line schema event, event types against `ALLOWED_EVENT_TYPES`, break-diff well-formedness, verdict recomputation via `recompute_verdict`, and every `docs/milestones/*.md` `Recording:` line resolving to a non-empty verdict-bearing recording. Exits 1 with per-problem stderr lines; picked up automatically by `gates/run.py` (globs `gates/checks/*.py`).
- `tests/checks/test_recording_schema.py`: all four required cases present (bad schema line, mismatched verdict, milestone pointing at a verdict-less recording, `.json` array scanned like `.jsonl`), plus five more (empty tree, good recordings, versionless schema, empty recording, unparseable line, unknown type, missing inputs, malformed diff entry, missing milestone target).
- Second full scripted match in `tests/cluster/test_match.py`, no model; the `missing_ok` reset fix (commit 754d61c) comes with its own failing-first tests in `tests/test_match.py` and `tests/test_snapshot.py`. Plan checkboxes in `docs/plans/m1.md` ticked in the PR, per CLAUDE.md. Commit title matches the brief's step 4.
- AGENTS.md rules: gate tests in `tests/checks/`; no external commands in the gate at all (nothing shell-related); no private paths, names or machine details in any new file (grep for `/home/` and the operator's username: no hits).

Commands run, with real output:

- `uv run pytest --ignore=tests/cluster -q` → `309 passed, 8 skipped in 38.04s`
- `uv run pytest tests/checks/test_recording_schema.py -q` → `13 passed in 0.03s`
- `uv run pyright` → `0 errors, 0 warnings, 0 informations` (strict mode; config includes `gates/`)
- `uv run ruff check .` → `All checks passed!`; `uv run ruff format --check .` → `92 files already formatted`
- `uv run python gates/checks/recording_schema.py` → exit 0 on the real repo (the probe recording `recordings/probe-qwen4-breaker.jsonl` passes; no `docs/milestones/` yet)
- `uv run python -c "import py_compile; py_compile.compile('gates/checks/recording_schema.py', doraise=True)"` → compiles; `uv run python --version` → `Python 3.15.0`; paren-less except verified to catch both exceptions (`caught` printed)
- Reproduction for finding 1 (in-memory call of `_verdict_problems`): `UNCAUGHT AttributeError 'list' object has no attribute 'get'`

Not verified (forbidden in this review): `tests/cluster` was not re-run, and no Docker/kind/kubectl command was executed. The cluster portion was judged from the diff and the code on disk; finding 5 marks what depends on it.

## Check

Verdict: F1 CONFIRMED, F2 CONFIRMED, F3 CONFIRMED, F4 CONFIRMED, F5 CONFIRMED (as an unverifiable-but-real environment note; every factual claim it makes checks out), F6 CONFIRMED (mechanical fact). 0 blocking, consistent with the reviewer.

## Finding 1 — the gate crashes with a traceback on a mixed .json recording

CONFIRMED.

Code walk-through: `recompute_verdict` (src/pager_duel/referee.py:167) calls `event.get("type")` on *every* event in the list. `check_recording` (gates/checks/recording_schema.py:167) calls `_verdict_problems(path, events)` with the full event list, whose except clause at line 134 catches only `(ValueError, KeyError, TypeError)`. A non-object element therefore raises `AttributeError` uncaught, before the located "event N is not an object" problems are returned.

Reproduced directly, in a scratch tree under /tmp/pager-duel/, with a `.json` recording holding the schema event, a bare array, and a verdict event, run through the gate's own `main()`:

```text
  File "gates/checks/recording_schema.py", line 133, in _verdict_problems
    verdict = recompute_verdict(cast("list[Event]", events))
  File "src/pager_duel/referee.py", line 167, in recompute_verdict
    verdicts = [event for event in events if event.get("type") == "verdict"]
AttributeError: 'list' object has no attribute 'get'
exit=1
```

The gate still exits 1, so the bad recording is refused and CI cannot be fooled — but the output is a raw traceback, not the located message the gate promises in its docstring and its sibling tests (`test_a_verdict_that_cannot_recompute_fails_with_a_message` and `test_a_malformed_diff_entry_is_a_located_message` both assert `"Traceback" not in err`).

The sibling `OSError` claim also reproduces: a chmod-000 `.jsonl` under `recordings/` gives an uncaught `PermissionError` from `read_text` in `_jsonl_problems` (probe output ended in `PermissionError: [Errno 13] Permission denied`).

## Finding 2 — the paren-less except reads as invalid Python and its branch is untested

CONFIRMED.

`gates/checks/recording_schema.py:102` reads `except json.JSONDecodeError, OSError:`. Verified on this machine (Python 3.15.0; `requires-python = ">=3.15"`):

```text
uv run python -c "import py_compile; py_compile.compile('gates/checks/recording_schema.py', doraise=True); print('compiles OK')"
-> compiles OK
```

and a minimal probe raised `OSError` under `except json.JSONDecodeError, OSError:` and printed `caught both, paren-less syntax works on 3.15.0`. So the syntax is legal (PEP 758) but, as the finding says, reads as a syntax error to most readers; that is a readability fact, not a correctness one.

The untested-branch claim also checks out: in the full diff of tests/checks/test_recording_schema.py, the only unparseable-content test (`test_an_unparseable_line_fails`) writes a `.jsonl`; no test writes an unparseable `.json`, so `_json_array`'s except branch is never exercised.

## Finding 3 — an empty `.json` array passes while an empty `.jsonl` fails

CONFIRMED.

Probe in a scratch tree with `recordings/empty.json` containing `[]` and an empty `recordings/empty.jsonl`:

```text
empty.json problems: []
empty.jsonl problems: ['/tmp/.../recordings/empty.jsonl: is empty']
main root3 exit: 1
```

The exit 1 above is the `.jsonl`'s doing; `check_recording` on the empty `.json` returned no problems — the `if events and ...` guard at line 93 skips the schema-event check on an empty list, and `_verdict_problems` returns early with no verdict. A zero-event `.json` recording slips through the file scan. The milestone path is unaffected, as the finding says: `check_milestones` flags "is empty" for any recording with no events.

## Finding 4 — breaks/standin-netpol-deny.json has no trailing newline

CONFIRMED.

```text
$ tail -c 20 breaks/standin-netpol-deny.json | xxd   -> last bytes ... 20 7d 0a 5d  (ends ']')
$ tail -c 20 breaks/standin-wrong-port.json  | xxd   -> last bytes ... 7d 0a 5d 0a  (ends ']\n')
```

Cosmetic inconsistency between the two committed break scripts, as reported.

## Finding 5 — the second match depends on NetworkPolicy enforcement nothing documents

CONFIRMED as an environment note; every factual claim it makes checks out. (The cluster suite itself I did not re-run — forbidden here — so the "2 passed" claim is judged from the diff and the code, as the review package allows.)

- CI: `.github/workflows/ci.yml` runs the cluster job on `ubuntu-24.04` with `helm/kind-action` pinned to `version: v0.33.0` — well past kind v0.24.0, which enforces NetworkPolicies via kindnetd. CI is fine, as claimed.
- `src/pager_duel/cluster.py:94` `cluster_up` is a plain `kind create cluster --name ... --kubeconfig ... --wait 180s` with no CNI config — so enforcement depends entirely on the local kind version and kernel. Nothing in README or docs/design.md records a NetworkPolicy-enforcement requirement (grep for "NetworkPolicy" in README.md: no hits; design.md mentions only the `network-deny` trick class).
- The policy's podSelector (`app: standin, role: backend`) matches the stand-in backend's pod labels (shop/standin/manifests.yaml lines 25-26, 36-37); the backend's only client is the frontend (`/api/catalog` is served by BackendHandler and fetched only by the frontend's `_fetch_catalog`).
- `/checkout` never reaches the backend: FrontendHandler.do_POST's checkout branch (shop/standin/server.py:156-160) answers from the `FAIL_CHECKOUT` switch alone and does not call `_fetch_catalog` (only the cart-add, product, catalog, cart and home routes do). So "catalog-api fails, checkout keeps passing" is coherent with the shop's design, and the test's `failed`/`not failed` split is sound.
- Failure mode as described: without enforcement the `checks_fail` validation rule goes false and the test fails loudly — a confusing failure, not a wrong verdict.

The suggested one-line note (README or design doc) is reasonable; none of this blocks.

## Finding 6 — pull request size over the guideline

CONFIRMED (mechanical fact).

```text
$ git diff --stat 4554592..7c35468 | tail -1
 9 files changed, 525 insertions(+), 7 deletions(-)
```

525 changed lines: over AGENTS.md's "under 400 where you can", under the 800 CI ceiling. No recordings or review records in the diff to exclude. Nothing mechanically wrong.

## Spot-checks of the reviewer's green claims

Re-ran, on the head commit 7c35468 with a clean tree:

- `uv run pytest --ignore=tests/cluster -q` → `309 passed, 8 skipped in 37.63s` — matches the reviewer's `309 passed, 8 skipped`.
- `uv run pyright` → `0 errors, 0 warnings, 0 informations` — matches.
- `uv run ruff check .` → `All checks passed!` — matches.
- `uv run python gates/checks/recording_schema.py` → `gate exit=0` on the real repo — matches.

Not re-run (forbidden): `tests/cluster`, Docker, kind, kubectl. The reviewer's "2 passed in 260.10s" cluster claim is taken as reported; nothing in the diff or on disk contradicts it (finding 5's walk-through checks the parts I can see statically).

## Response

Ruling before the fix round: findings 1–5 fixed test-first; finding 6 (PR size) left with the reason below.
The checker confirmed all six, so nothing was rejected.

### Finding 1 — fixed in 7110a27

`_verdict_problems` now catches `AttributeError` (a non-object event reaches `recompute_verdict`, which calls `.get` on every event), and `check_recording` wraps its reads in `except OSError`, returning one located problem per file.
Both cases exit 1 with an explained stderr line and no traceback.

- `test_a_mixed_recording_with_a_verdict_is_a_located_message` — failed before:

  ```text
  gates/checks/recording_schema.py:167: in check_recording
      problems.extend(_verdict_problems(path, events))
  gates/checks/recording_schema.py:133: in _verdict_problems
      verdict = recompute_verdict(cast("list[Event]", events))
  AttributeError: 'list' object has no attribute 'get'
  ```

- `test_an_unreadable_recording_is_a_located_message` (monkeypatches `Path.read_text` to raise `PermissionError` for the one file — no chmod) — failed before:

  ```text
  tests/checks/test_recording_schema.py:139: PermissionError
  E   PermissionError: [Errno 13] Permission denied
  ```

### Finding 2 — fixed in 233a31c, with one deviation

The ruling said parenthesise the except tuple.
That is impossible here: this repo's ruff 0.17.7 formatter rewrites `except (json.JSONDecodeError, OSError):` back to the paren-less form on a py3.15 target, and CI enforces `ruff format --check`.
Verified directly after the fix round — feeding the parenthesised form through the repo's own `ruff format` prints the paren-less rewrite.
A parenthesised tuple cannot survive the toolchain, so the confusing syntax is removed outright: two single-exception clauses, formatter-stable, same readability intent.

`test_an_unparseable_json_recording_fails` covers the previously untested unparseable-.json branch.
It passed against the unfixed gate — the branch already worked; this is regression coverage, not a behavior change.

### Finding 3 — fixed in 99f287f

`_json_array_problems` returns `"{path}: is empty"` for an empty array, mirroring the `.jsonl` message.

- `test_an_empty_json_array_recording_fails` — failed before:

  ```text
  >       assert GATE["main"](tmp_path) == 1
  E       AssertionError: assert 0 == 1
  ```

### Finding 4 — fixed in cdbbfc3

Trailing newline appended; last byte verified `0a` and the file still parses as JSON.
Committed as `chore(breaks)` because the commit-msg hook rejects `style(` as a non-conventional type here.

### Finding 5 — fixed in 818dbd7

The second cluster match's docstring now records the environment requirement: the match needs a kind that enforces NetworkPolicies; kind does so by default from v0.24 (kindnetd embeds kube-network-policies); CI pins kind v0.33.0 on ubuntu-24.04.
Without enforcement the validation's checks-fail rule goes false and the test fails loudly.
Comment only, no behavior change, so no failing state was needed.

### Finding 6 — no change, with reason

The reviewer measured 525 insertions against the 400-line guideline at 7c35468; the final head runs 590 insertions and 7 deletions (597 changed lines) after the fix round.
It is one task of the plan — the gate, its tests, the break script, the second scripted match, and the snapshot reset fix — and splitting it would separate the gate from its proof.
It is well under the 800-line CI cap, and this record does not count toward the size.

### Gates after the fix round

Run at 818dbd7, clean tree:

```text
uv run pytest --ignore=tests/cluster -q -> 313 passed, 8 skipped in 37.42s
uv run pyright                          -> 0 errors, 0 warnings, 0 informations
uv run ruff check .                     -> All checks passed!
uv run ruff format --check .            -> 92 files already formatted
uv run python gates/run.py              -> exit 0 (no_home_paths, recording_schema, strict_types)
```

The cluster suite was last run at 7c35468 (2 passed in 260.10s, the deny policy enforced live).
The five fix commits change no cluster behavior — finding 5 is a docstring and the rest are gate-side — so CI's cluster run is the proof for this head.
