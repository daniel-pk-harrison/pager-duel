# Review record: recording-gate-validation

Scope: the issue-49 change set — the new CI gate `gates/checks/recording_validation.py`
and its tests `tests/checks/test_recording_validation.py`.
Range reviewed: 44e4352..ac8b9d4, the single commit of branch
fix/recording-gate-validation; the working tree was clean at ac8b9d4
throughout the loop.

A fresh reviewer read the diff package, the issue-49 brief (the issue text
verbatim, the mechanism context, and the constraints that bind the task), the
north star and AGENTS.md — not the controller's reasoning — and inspected the
repository source, running the tests and the gates.
A second fresh agent reproduced each finding against the repository at base and
head, and marked it confirmed or rejected with evidence; it added no findings
of its own.
Both reports are copied verbatim below; each report's H1 and the blank line
after it is removed, and the reports' own section headings are demoted one
level (## to ###, ### to ####, outside code fences) so this record's three
mandated headings each appear exactly once. The wording is unchanged.
The response is the controller's rulings.

## Review



Base 44e4352, head ac8b9d4. Diff: new `gates/checks/recording_validation.py` (84 lines) and `tests/checks/test_recording_validation.py` (92 lines), 176 insertions, two files.
Requirements: `.superpowers/sdd/m3/issue-49-brief.md`, north star, AGENTS.md.

### Review

#### Finding 1 — paren-free `except` is valid but unlike the rest of the repo (non-blocking)

- Place: `gates/checks/recording_validation.py`, line 34: `except OSError, ValueError:`
- Problem: dropping the parentheses around the exception tuple is PEP 758 syntax, accepted only from Python 3.14. The project floor is 3.15 and every tool accepts it here — verified: the module compiles and runs on 3.15.0, `uv run ruff check .` and `uv run pyright` both pass — but no other file in the repo uses the form. `src/pager_duel/cli.py` lines 401 and 410 handle the exact same pair as `except (OSError, ValueError) as err:`.
- What goes wrong: a reader or a future tool pinned below 3.14 reads it as a syntax error or Python-2 residue; it also collides with the `as` form, which does require parentheses, so the codebase would carry two spellings of one idiom.
- Blocking: no. Purely a consistency point. `except (OSError, ValueError):` is the one-character-per-side fix if the author prefers.

#### Finding 2 — the scan loop and `_events_of` duplicate `recording_schema.py` machinery (non-blocking, no action needed)

- Place: `gates/checks/recording_validation.py`, `_events_of` (lines 27–35) and `main` (lines 70–80), mirroring `gates/checks/recording_schema.py` lines 53–57 and 198–209.
- Problem: the file-walk (rglob over `recordings/`, suffix filter, `.json` array vs `.jsonl` read) is a near-copy of the protected gate's.
- What goes wrong: if the recording layout ever changes, two gates must change together, and the builder can only change one of them.
- Blocking: no, and this is the right trade. The rules themselves are disjoint — the schema gate never looks at `validation`, this gate never looks at parse, types, diffs or verdicts — so the brief's "must not duplicate the recording_schema gate" is met at the level that matters. Importing the protected module instead would couple a new gate to one the owner may rewrite, and would not even work in the tests: `gates/run.py` runs a gate as `python gates/checks/<name>.py` (script dir on `sys.path`, import would work) while the test harness loads it with `runpy.run_path` (script dir not on `sys.path`, import would fail), so sharing would need a path hack in the test. Fifteen lines of mechanical duplication is the simpler choice. Recorded here so the decision is written down, per AGENTS.md.

No further findings. In particular, the checks below all held up and no case the issue asked for is left uncovered.

### Verified correct

1. **The gate closes the issue's gap, end to end.** Mutation test, not just the unit tests: copied the real `recordings/m2/attempt-6-free.jsonl` to a scratch tree, deleted `validation` from its one break event, ran the gate's `main` on that tree — exit 1 with `.../mutated.jsonl: event 244: a break event needs a validation object`; the same `main` on the real repo tree — exit 0. Scratch files deleted afterwards. So a writer that stops emitting the verdict fails CI on its next recording, which is exactly the failure mode issue #49 describes.
2. **The gap's consumer behaves as the brief says.** `src/pager_duel/match.py` `seen_fingerprints` (lines 130–131) reads `event.get("validation")` and contributes nothing when it is absent — confirmed in source.
3. **Division of labour with `recording_schema.py` is sound, and the tests pin it.** The new gate returns `[]` for a file it cannot read (OSError/ValueError swallowed in `_events_of`); the schema gate reports such files itself ("does not parse", "cannot be read", "is empty", "line N does not parse", "not an object") — confirmed in `recording_schema.py` lines 65–108, 151–160 and its own tests. `test_a_file_this_gate_cannot_parse_is_left_to_the_schema_gate` exercises a truncated `.json` and a truncated `.jsonl` line and asserts this gate exits 0 rather than crashing. A `.json` that is not an array is likewise skipped here and refused there. No input the issue asked about falls between the two gates: a file either fails the schema gate for being unreadable/malformed, or is fully parsed here and every break event must carry a well-shaped verdict.
4. **Rule names are not pinned, so committed history passes.** The passing test's fixture uses pre-2026-12-16 names (`checks_fail`, `no_self_heal`), matching the brief's warning about `recordings/m2` attempts 1–4. `uv run python gates/run.py` over the real repo — all seven committed recordings including m1 — passes all four gates, exit 0.
5. **Shape enforced matches what the writer emits.** `match.py` line 456 writes `"validation": {"passed": validation.passed, "rules": validation.rules}` with `rules: dict[str, bool]`; the gate requires a dict with boolean `passed` and a dict of booleans under `rules`, and reports each missing or non-boolean piece with a located message naming file and event (`_validation_problems`, lines 38–55). Tests cover: missing `validation` (with located-message and no-traceback assertions), non-boolean `passed`, missing `rules`, `rules` not an object, and a non-boolean rule value.
6. **Odd inputs behave.** Empty tree passes (`test_an_empty_tree_passes`); non-dict events are skipped here and flagged by the schema gate; `.json` arrays are scanned (`test_a_json_array_recording_is_scanned_too`); recordings without break events pass. Event numbers in messages could in principle drift from line numbers when `read_events` skips a bad line, but every committed recording has parsed count equal to line count (checked: 28/28, 26/26, 18/18, 34/34, 34/34, 140/140, 285/285, 2/2), and a file with a skipped line fails the schema gate anyway, so the location is never the only signal.
7. **House style matches.** Test file mirrors `tests/checks/test_recording_schema.py`: `runpy.run_path` load, `_write`/`_jsonl` helpers, `tmp_path` only, `capsys` for located-message checks, behavior-named tests. The gate file mirrors `recording_schema.py`: module docstring explaining why, `REPO_ROOT`, `main(root)` default arg, stderr messages, `sys.exit(main())`.
8. **Tooling clean on Python 3.15.** `uv run pytest tests/checks/test_recording_validation.py -q` → 8 passed. `uv run pytest --ignore=tests/cluster -q` → 381 passed, 9 skipped. `uv run ruff check .` → all checks passed; `ruff format --check` → 114 files already formatted. `uv run pyright` → 0 errors, 0 warnings. `uv run python gates/run.py` → no_home_paths, recording_schema, recording_validation, strict_types all pass, exit 0.
9. **Nothing embarrassing in public.** No home paths (the `no_home_paths` gate passes over the new files), no names, no machine details. "issue #49" and "the owner's decisions of 2026-12-16" use terms the north star defines for public readers.
10. **Scope and size.** 176 changed lines, two new files, nothing else touched; `gates/run.py` picks the gate up by glob with no other change, as the brief predicted.

Decisions I made where the brief was silent: treated the paren-free `except` as a finding rather than a blocker because every configured tool accepts it on the project's floor; treated the scan-loop duplication as acceptable rather than a violation because the brief's constraint reads on the rules, not on mechanical file-walking, and the alternative is worse (see Finding 2).

## Check



Base 44e4352, head ac8b9d4. Checked the two findings in `issue-49-review.md` against the diff in `review-49-package.txt` and the working tree (clean at ac8b9d4, verified with `git status` / `git rev-parse HEAD`).

### Summary

- Finding 1 (paren-free `except OSError, ValueError:`): **REJECTED** — its core claim, that no other file in the repo uses the form, is false: six files use it at the base commit, including another gate.
- Finding 2 (scan-loop duplication, recorded as a no-action decision): **CONFIRMED** — the duplication exists as described and every testable part of the reviewer's rationale holds.

### Finding 1 — REJECTED

Restated: `gates/checks/recording_validation.py:34` uses the paren-free `except OSError, ValueError:` (PEP 758), which the reviewer says is valid on the 3.15 floor but "unlike the rest of the repo" — no other file uses the form, and the codebase would carry two spellings of one idiom.

#### What holds

- The validity sub-claims are true. `uv run python -V` → Python 3.15.0; `uv run python -m py_compile gates/checks/recording_validation.py` compiles; `uv run ruff check gates/checks/recording_validation.py` → "All checks passed!"; `uv run ruff format --check` → "1 file already formatted"; `uv run pyright` → "0 errors, 0 warnings, 0 informations".
- The cli.py comparison is accurate: `src/pager_duel/cli.py` lines 401 and 410 are `except (OSError, ValueError) as err:`.

#### What is false — the uniqueness premise

`git grep -nE "except[[:space:]]+[A-Za-z_][A-Za-z0-9_.]*(,| as)" <rev> -- '*.py'` at the **base commit 44e4352** (before this change exists) finds six pre-existing multi-exception, paren-free `except` clauses, all still present at HEAD:

```text
44e4352:gates/checks/no_home_paths.py:45:        except OSError, UnicodeDecodeError:  # binary, or gone before we looked
44e4352:shop/standin/server.py:91:    except OSError, ValueError, KeyError:
44e4352:shop/standin/server.py:167:        except ValueError, KeyError, TypeError:
44e4352:tests/cluster/test_cluster.py:47:        except OSError, http.client.HTTPException:
44e4352:tests/real/conftest.py:37:    except subprocess.TimeoutExpired, OSError:
44e4352:tests/test_kubeclient.py:60:        except KeyError, IndexError:
```

One of them is another gate file (`gates/checks/no_home_paths.py`), in the same directory as the new one, and one uses the exact `OSError` + tuple form. So the new line matches an existing repo pattern rather than introducing a foreign one.

The "two spellings of one idiom" claim is also false at base: parenthesized tuple forms already coexisted with paren-free ones — `.claude/hooks/guard.py:124` (`except (ValueError, RuntimeError):`) and `.claude/hooks/keep_going.py:29` (`except (subprocess.SubprocessError, OSError):`) have no `as` clause, and both predate this change. The change adds no new split.

#### Verdict

REJECTED. The finding is filed as a consistency point, and its consistency premise is contradicted by the repo at the base commit. Per the north star's review loop, a rejected finding needs no action.

### Finding 2 — CONFIRMED (as a documented no-action decision)

Restated: the new gate's `_events_of` (lines 27–35) and `main` (lines 70–80) near-copy `recording_schema.py`'s file-walk (lines 53–57, 198–209); the reviewer accepts ~15 lines of duplication because the rules are disjoint and importing the protected module would not work in the tests.

#### The duplication is real

- Line numbers verified: `grep -n "def _events_of\|def main" gates/checks/recording_validation.py` → 27 and 70; `recording_schema.py` `def _events_of` at 53 and `def main` at 198.
- `recording_schema.py:53-57` reads a `.json` array or `.jsonl` via `read_events`; the new gate's `_events_of` does the same plus swallowing `OSError, ValueError` into `[]`. The two `main` loops are identical (`recordings.rglob("*")`, suffix filter `.jsonl`/`.json`, `check_recording`) except the schema gate adds `check_milestones`.

#### The builder can only change one of them

`gates/protected.txt` does not list `recording_schema.py` by name, but `.claude/hooks/guard.py`'s `gate_file()` (lines 118–128) refuses edits to any `gates/checks/**` file that is on main (`existing_gate = inside.full_match("gates/checks/**") and is_merged(...)`, message: "...New gates go in a new file in gates/checks."). So the protected gate cannot follow a layout change while the new one can.

#### The import-sharing rationale holds, tested

- `gates/run.py` runs each gate as `subprocess.run([sys.executable, str(gate)])` — confirmed in source — so under CI the gate's own directory is on `sys.path`.
- The test harness loads gates with `runpy.run_path` (test file line 10). Demonstrated the difference with a scratch probe (deleted afterwards): run as `python /tmp/pager-duel-check/probe.py`, `sys.path[0]` is the script's directory; run via `runpy.run_path`, `sys.path[0]` is `''` (cwd) and no `gates/checks` entry appears.
- Direct test of the claim: from the repo root, `uv run python -c "import runpy; runpy.run_path('gates/checks/recording_validation.py'); import recording_schema"` → `ImportError: No module named 'recording_schema'`; with `gates/checks` on `sys.path` the same import succeeds. So a gate that imported the protected module would pass under `gates/run.py` and fail under the test harness — sharing would need a path hack in the tests, exactly as the reviewer said.

#### Verdict

CONFIRMED. The duplication exists as described and every factual element of the trade — disjoint rules, one-sided editability, the runpy import failure — reproduces. The finding itself is marked non-blocking, no action needed, and recorded per AGENTS.md; nothing in the check changes that.

### Tool runs (context for both verdicts, not findings)

- `uv run pytest tests/checks/test_recording_validation.py -q` → 8 passed in 0.04s.
- `uv run pyright` → 0 errors, 0 warnings, 0 informations.
- `uv run ruff check .` → All checks passed! `uv run ruff format --check .` → 114 files already formatted.
- `uv run python gates/run.py` → no_home_paths, recording_schema, recording_validation, strict_types all pass, exit 0.
- Working tree clean before and after; the one scratch file (`/tmp/pager-duel-check/probe.py` and its directory) deleted.

## Response



Controller's rulings, 2026-12-17. No blocking findings, so no code changed
after the review; both findings are ruled on below.

- Finding 1 (rejected by the checker): no action. The reviewer's consistency
  premise is false at base: `git grep` at 44e4352 finds six pre-existing
  paren-free multi-exception clauses — including another gate in the same
  directory (`gates/checks/no_home_paths.py:45`) and
  `shop/standin/server.py:91,167` — and the parenthesized no-`as` forms exist
  only under `.claude/hooks/`. The controller's own experiment points the same
  way: restoring `(OSError, ValueError)` and running the project's
  `ruff format` removes the parens again — for the repo's Python >=3.15
  target the formatter normalizes to the PEP 758 form. The gate keeps the
  formatter's output; hand-parens would be re-removed by every format run.
  The reviewer's validity sub-claims (compiles on 3.15.0, ruff and pyright
  clean) were confirmed by both agents.
- Finding 2 (confirmed; the reviewer recorded it as no-action): confirmed and
  not acted on — the ruling stands as recorded. The duplication is real
  (`_events_of` and the scan loop in `main`, about 15 lines). The two gates
  check disjoint rule sets, and each gate file stands alone, so an owner
  change to the protected `recording_schema` gate cannot break this one. The
  checker reproduced the import-sharing fragility that justifies the
  separation: under the `runpy.run_path` test harness `import
  recording_schema` raises ImportError (the gate's directory is not on
  sys.path), while script invocation — how `gates/run.py` runs gates —
  succeeds; a gate whose import only works in one invocation mode breaks in
  the other. Fifteen lines of independence is the cheaper side of that trade.
- Protection-mechanism nuance (the checker's, recorded for the future):
  `gates/checks/recording_schema.py` is protected by the merged-gate rule in
  the PreToolUse hook (`.claude/hooks/guard.py:127`), not by the
  `gates/protected.txt` list — issue #49's "the gate file is not
  owner-protected" read the list; the hook is what binds. Both facts are
  reflected in the issue comment and the PR body.
