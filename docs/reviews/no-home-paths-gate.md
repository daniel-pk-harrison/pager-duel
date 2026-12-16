# Review record: the home folder path gate

Task: add a gate, `gates/checks/no_home_paths.py`, that fails when a tracked text file contains the path of someone's home folder on Linux, macOS or Windows. Generic forms such as `~/` and `$HOME` are fine, and so is a clearly made-up user name in an example. It must pass on the repo as it is now. Tests in `tests/checks/`.

Note on quoting: the reports below quote a few offending paths in split form, such as "/Use" + "rs/dave". The new gate reads every tracked file, so a record holding a whole flagged path would fail it. The split is the only change to what the subagents wrote.

## Review

All checks verified. Here is the findings report.

## What I checked

- Read `docs/north-star.md`, `AGENTS.md`, the full diff (`git diff main...HEAD`, 102 lines), both new files in full, and the existing gate pair (`gates/checks/strict_types.py`, `tests/checks/test_strict_types.py`), `gates/run.py`, `gates/protected.txt` and `.github/workflows/ci.yml`.
- Ran, on this branch:
  - `uv run python gates/checks/no_home_paths.py` → exit 0 (passes on the repo as it is now, including its own test file).
  - `uv run python gates/run.py` → exit 0, runs `no_home_paths` automatically (glob-picked-up, no protected file touched).
  - `uv run pytest tests/checks/test_no_home_paths.py -q` → 11 passed.
  - `uv run ruff check` / `ruff format --check` on both files → clean.
  - `uv run pyright` on both files → 0 errors.
- The unparenthesized `except OSError, UnicodeDecodeError:` at `gates/checks/no_home_paths.py:48` is not a syntax error: the repo requires Python ≥ 3.15 (`pyproject.toml:7`, runner is 3.15.0) and PEP 758 allows it. It compiles and pyright accepts it. I verified this rather than assuming.
- Probed `find()` directly with edge-case inputs (duplicates, partial matches, mid-string matches).

## Findings

None block merging. Four minor items, all in the author's call:

1. **Duplicate report for slash-style Windows paths** — `gates/checks/no_home_paths.py:27-29`. A drive-letter path written with forward slashes matches both the `/Users/` pattern and the drive-letter pattern, so one occurrence yields two identical-looking hits. Verified: `find()` returns two entries for that input. Only affects output noise, not the pass/fail decision. Non-blocking.

2. **Silent `OSError` skip can mask a wrong working directory** — `gates/checks/no_home_paths.py:46-49`. `git ls-files` lists paths relative to the repo root; if the gate is run directly from a subdirectory, every `Path(name).read_text()` fails with `OSError` and is skipped, so the gate exits 0 having read nothing. CI and `gates/run.py` always run it from the repo root (`gates/run.py:21`), so nothing in the normal flow hits this, but a manual run from a subdirectory gives a false pass with no warning. The pre-existing `strict_types.py` has no `try` at all, so it fails loudly in the same situation — this PR introduces the silent-skip behavior. Catching `UnicodeDecodeError` (the intended "binary file" case) alone would keep the loud failure for missing files. Non-blocking.

3. **The offending path is printed to stderr, which lands in CI logs** — `gates/checks/no_home_paths.py:52`. If someone ever commits a real personal home path, the gate catches it but echoes the path into the CI log, where it can persist after the commit is removed — slightly against the gate's own privacy purpose. It matches the house style (`strict_types.py:21` prints the matched content) and helps the author locate the fix, so it is a reasonable trade; just noting it. Non-blocking.

4. **ASCII-only username character class** — `gates/checks/no_home_paths.py:27-29`. `[A-Za-z0-9._-]+` still catches names that merely contain accented characters (e.g. "/ho" + "me/André" matches, capturing `Andr`), but a name starting with a non-ASCII character (e.g. "/ho" + "me/" + "É" + "mile") is missed entirely. Also, a stand-in like "/ho" + "me/user.name" is flagged because `user.name` is not in `STAND_INS` — a small false-positive risk. Both are narrow edge cases the task does not require. Non-blocking.

## Notes, not findings

- Style matches the repo's existing gate exactly (`find`/`main`, `runpy`-based tests, parametrize layout, `git ls-files -z` iteration), and the test file's runtime path construction correctly keeps the gate from flagging its own tests — verified by the gate's exit 0.
- The gate is picked up by CI automatically via `gates/run.py` (`ci.yml:87`); no protected file changed; PR is 102 lines, well under the limit.

## Check

Setup: ran `git diff main...HEAD`, the gate parses under CPython 3.15 and `uv run pytest tests/checks/test_no_home_paths.py -q` gives `11 passed`. All probing done via `runpy`/scratch clone; the real repo is untouched (`git status` clean).

### Finding 1 — duplicate report for slash-style Windows paths: **CONFIRMED** (non-blocking)

`find("C:/Use" + "rs/dave\n")` returned `['/Use' + "rs/dave", 'C:/Use' + "rs/dave"]` — two entries for one occurrence, because a drive-letter path with forward slashes contains the plain `/Users/` form, matched by both pattern 2 and pattern 3. Minor correction: the two strings are not identical, but they read as the same hit in the report. Output noise only; exit code is unaffected (still fails).

### Finding 2 — silent false pass from a subdirectory: **CONFIRMED outcome, but the stated mechanism is wrong**

The observable claim reproduces exactly. In a scratch clone with a flagged path staged in `docs/leak.txt` (path built by concatenation, never written literally):

```text
cd sub && uv run python ../gates/checks/no_home_paths.py   → exit=0, no output
from repo root                                             → exit=1, "docs/leak.txt: /ho…/me/alice: …"
```

But the mechanism claimed does not happen: `git ls-files` from a subdirectory does **not** list repo-root-relative paths — it lists only the files under the current directory, with paths relative to that directory (`git ls-files | wc -l` gives 1 from `sub/` vs 29 from the root, and zero `../` entries). Reads never fail with OSError; the gate simply never sees files outside the cwd's subtree, and skips them with no warning. Consequence for the fix: the suggested change ("catching UnicodeDecodeError alone would keep loud failure for missing files") fixes nothing — the real cause is the ls-files pathspec-less listing being cwd-scoped, so a correct fix would pass `--full-name` with a repo-root pathspec or resolve cwd to the repo root. The finding's headline (manual run from a subdirectory = false pass, no warning) stands; its diagnosis and proposed fix do not. The supporting claim checks out: `gates/run.py:21` runs each gate with `cwd=root`, and CI invokes `gates/run.py` directly, so automated runs are safe.

### Finding 3 — offending path echoed to stderr into CI logs: **CONFIRMED** (non-blocking)

Line 52 prints `f"{problem}: …"` where `problem` is `f"{name}: {hit}"` — the run above shows the matched path in the message. CI captures stderr in job logs (`gh run view --log-failed` shows it). House-style claim verified: `gates/checks/strict_types.py:21` prints the matched comment the same way.

### Finding 4 — ASCII-only username class: **CONFIRMED** (non-blocking)

Direct `find()` results:

- `"/ho" + "me/Álice\n"` → `[]` — non-ASCII initial character missed entirely (character class is `[A-Za-z0-9._-]`).
- `"/ho" + "me/user.name\n"` → `['/ho' + "me/user.name"]` — flagged, because `user.name` is not in `STAND_INS` (the set has `user`, `your-name`, etc., but no dotted variants).

Both are narrow edges as the reviewer says: pass/fail is only affected when a real name starts with a non-ASCII letter, or a stand-in uses a dot.

**Summary:** all four findings reproduce; none is blocking. Only correction for the response phase: finding 2's suggested fix (narrowing the except clause) would not change its behavior — the false pass comes from `git ls-files` being cwd-scoped, not from failed reads.

## Response

No finding blocked. Findings 1, 2 and 4 are fixed in the second commit, `fix(gates): report each home path once and scan from the repo root`; finding 3 is answered here.

Each fix changed behavior, so each has a test that failed against the first commit. The strengthened tests were run against the gate as committed (`c223eb0`) before the fix; the output was:

```text
FAILED tests/checks/test_no_home_paths.py::test_home_path_is_caught_once[C:/Use…rs/dave]
FAILED tests/checks/test_no_home_paths.py::test_a_name_outside_ascii_is_caught
FAILED tests/checks/test_no_home_paths.py::test_generic_forms_pass[…/home/user.name…]
FAILED tests/checks/test_no_home_paths.py::test_scan_finds_a_leak_in_a_copy_of_the_repo
4 failed, 10 passed in 0.12s
```

The paths in those test ids are split or truncated here so this record passes the gate it documents.

- **Finding 1 (duplicate report), fixed.** The three patterns became one, `PATTERN`, whose drive-letter alternative is tried before the bare `/Users/` one, so a Windows path written with forward slashes matches once. `test_home_path_is_caught_once` now asserts the hit list equals `[path]` exactly, which failed with two entries before the fix.
- **Finding 2 (false pass from a subdirectory), fixed, with the checker's mechanism.** `main()` no longer depends on the working directory: a new `scan(root)` runs `git ls-files` with `cwd=root` and reads files under that root, and `main()` passes `ROOT`, resolved from the gate's own location. `test_scan_finds_a_leak_in_a_copy_of_the_repo` builds a throwaway git repo in `tmp_path` with a flagged file in a subfolder and failed with `KeyError: 'scan'` before the fix. The checker's suggested change (narrowing the `except` clause) was rejected by its own evidence and not applied; the `except` stays for binary files.
- **Finding 3 (the path is echoed to CI logs), not fixed, on purpose.** It matches the house style: `strict_types.py` prints the matched comment the same way. The author needs the path to find the fix, and by the time the gate fires the path is already in the pull request diff that reviewers see; the CI log adds no new audience for a private repo. Removing it would make the gate harder to act on than the risk it carries. Recorded as an accepted trade.
- **Finding 4 (ASCII-only class), fixed.** The capture is now `\w+`, which matches Unicode letters: `test_a_name_outside_ascii_is_caught` (a name starting with `É`) failed before the fix and passes after. The same change means a dotted stand-in such as `user.name` captures `user`, which is in `STAND_INS`, so `test_generic_forms_pass` now passes it; a real name is still caught, because only the stand-in list is exempt.

After the fixes: `uv run pytest tests/checks/test_no_home_paths.py -q` → 14 passed; `uv run pytest --ignore=tests/cluster -q` → 125 passed; `uv run ruff format --check`, `uv run ruff check` and `uv run pyright` clean; `uv run python gates/run.py` → exit 0.