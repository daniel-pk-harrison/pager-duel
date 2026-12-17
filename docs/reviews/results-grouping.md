# Review record: results-grouping

The review loop for milestone 5 task 1 (results grouping), run on branch feat/results-grouping
(commits 1b67036 and 6a68949, against main at 1dd9bf1). The reviewer got the diff, the
north star and the task brief; the checker reproduced every finding against the code; the
response maps each confirmed finding to its fix or its documented reason.

## Review


Reviewed against the task brief, the north star (section 6, "How results are reported")
and design.md section 16. Claims in the implementer's report were re-verified locally:

- `uv run pytest tests/test_results.py tests/test_site.py -q` → `25 passed in 0.37s`.
- `uv run pytest tests/test_cli.py -q -k results` → `3 passed`.
- `cd site && pnpm test` → `9 passed (9); Tests 56 passed (56)`.
- `cd site && pnpm lint && pnpm typecheck && pnpm build` → clean, `✓ built in 116ms`.
- `uv run python gates/run.py` → all four gates ran, no failures.
- `uv run pager-duel results` over the committed recordings → `group: m1`, `group: m2`,
  `group: m3` blocks, each with its own matches table and grid; the probe is skipped.
- `git status --short` clean before and after this review.

Red-before-green was not independently reproducible (only the final commit exists on the
branch); the report's red outputs are plausible and consistent with the diff.

### Findings

### 1. `site/src/Results.tsx` has no trailing newline — blocking

Place: `site/src/Results.tsx`, end of file (line 97, final `}`; verified with
`tail -c 1 | od -c` → `7d`, no `0a`). The diff itself shows `\ No newline at end of
file`.

Problem: the task brief's hard rules say "every file ends with a trailing newline".
Every other file in the diff ends with a newline (checked all eight others); only this
one lost it.

What goes wrong: none functionally — the site builds and lints clean — but the commit
violates a stated hard rule, and the repo's own hygiene rule exists so files stay
diff- and tool-friendly.

Blocking: yes, though the fix is one character. (A pre-commit formatter for `site/`
would have caught this; not this task's job to add one.)

### 2. Version guard runs after the empty check — non-blocking

Place: `site/src/Results.tsx` lines 26–40.

Problem: a version-1 export with `rows: []` renders "No matches exported yet" instead
of "The results export is out of date". The ruling says a non-version-2 file must show
the empty state naming the re-export command "instead of a table" — it does, and both
messages name `pager-duel site export`, so the user is not misled. In practice a real
version-1 export over the committed recordings always has rows, so this is unreachable
with genuine data. The implementer flagged the same ordering as a concern; I agree it
is a choice, not a bug.

Blocking: no.

### 3. `group_of` compares paths by value — non-blocking

Place: `src/pager_duel/results.py` lines 79–83 (`parent != recordings_dir`).

Problem: if one caller passed an absolute `recordings_dir` and another a relative path
to the same directory, a root-level file would be labelled with its directory's name
instead of `root`. Verified every call site: `summarize_recordings` derives paths from
`recordings_dir.rglob(...)` and passes the same object down, and `cli.py` / `site.py`
each pass one consistent value in. No current caller can mix them.

Blocking: no. A note in the docstring or a `resolve()` comparison would harden it;
neither is required by the plan.

### 4. Scope creep beyond the brief's file list — non-blocking (style/scope note)

Place: `tests/test_cli.py`, `site/src/format.test.ts`, `site/src/App.css`.

Problem: none of these three are in the brief's file list. But the CLI test parsed the
old single-grid layout and could not survive the change as written; `format.test.ts`'s
`ResultsRow` fixture needs the now-required `group` field to typecheck; and the group
`<h2>` headings need the CSS rule to not render as browser-default headers. All three
changes are test- or presentation-only and are recorded in the report's Decisions 7–8.

Blocking: no. This is a scope observation, not a style preference dispute.

### Checks that found nothing

- Counts, `valid_breaks` rule, Wilson math and `_refuse_mismatched_models` are
  byte-identical to milestone 4's logic; grouping only added the `(group, breaker,
  oncall)` key dimension (`results.py` grid, `site.py` export, `_group_tables`).
- The "—" rule for undecided groups holds: `test_render_tables_prints_one_header_per_group_in_alphabetical_order`
  asserts no `0%` in the pilot block, and the committed-run output shows real rates only
  for decided cells.
- `summarize_recording`'s signature change has no missed call sites (`rg` over `src`,
  `tests`, `site/src`).
- `index.json` stays version 1 and the match list stays whole, per the ruling.
- Site sorts group headings itself, so a hand-ordered `results.json` still renders
  alphabetically.
- Row keys `${breaker}/${oncall}` are unique within a table because the grid guarantees
  one cell per (group, breaker, oncall).

Verdict: REQUEST_CHANGES

## Check


Each of the reviewer's four findings was tested against the tree at `1b67036`.
Commands and key output quoted below. I added no findings of my own.

### Finding 1 — `site/src/Results.tsx` has no trailing newline — blocking

Reviewer's claim: the file's last byte is `}` (0x7d), no `0a`; every other file in the
diff ends with a newline; the brief's hard rules require a trailing newline on every file.

Verdict: **CONFIRMED**

Evidence:

```sh
$ for f in site/src/Results.tsx site/src/App.css site/src/Results.test.tsx \
    site/src/format.test.ts site/src/types.ts src/pager_duel/results.py \
    src/pager_duel/site.py tests/test_cli.py tests/test_results.py tests/test_site.py; do
    last=$(tail -c 1 "$f" | od -An -tx1 | tr -d ' \n'); echo "$f: 0x$last"; done
site/src/Results.tsx: 0x7d
site/src/App.css: 0x0a
site/src/Results.test.tsx: 0x0a
site/src/format.test.ts: 0x0a
site/src/types.ts: 0x0a
src/pager_duel/results.py: 0x0a
src/pager_duel/site.py: 0x0a
tests/test_cli.py: 0x0a
tests/test_results.py: 0x0a
tests/test_site.py: 0x0a
```

`Results.tsx` is the only file of the ten whose last byte is not `0a`, and the diff shows
`\ No newline at end of file`. The brief's hard rules say "every file ends with a trailing
newline". The finding is accurate; the fix is adding one newline character.

### Finding 2 — Version guard runs after the empty check — non-blocking

Reviewer's claim: a version-1 export with `rows: []` renders "No matches exported yet"
instead of "The results export is out of date", because the empty check precedes the
version check in `Results.tsx`; not misleading in practice (a real version-1 export over
the committed recordings always has rows), a choice not a bug.

Verdict: **CONFIRMED**

Evidence — the order in `site/src/Results.tsx` (lines 26–40):

```tsx
  if (results === null || results.rows.length === 0) {
    return (
      <p className="empty">No matches exported yet — run pager-duel site export</p>
    );
  }

  // A version-1 file has no group on its rows: ...
  if (results.version !== 2) {
    return (
      <p className="empty">
        The results export is out of date — run pager-duel site export
      </p>
    );
  }
```

The `rows.length === 0` branch returns before `version !== 2` is ever evaluated, so a
version-1 file with no rows shows the "No matches exported yet" state. Both messages name
`pager-duel site export`, matching the reviewer's "not misleading" reading. The existing
test suite covers only version-1 *with* rows:

```sh
$ cd site && pnpm test
 Test Files  9 passed (9)
      Tests  56 passed (56)
```

including `refuses a version-1 export and names the re-export command`, which uses
`{ version: 1, rows: [decided] }` (a row is present), so it exercises the guard, not the
empty-rows overlap. The finding describes real behaviour and is correctly rated
non-blocking.

### Finding 3 — `group_of` compares paths by value — non-blocking

Reviewer's claim: `parent != recordings_dir` compares by value, so a caller mixing an
absolute recording path with a relative `recordings_dir` (or vice versa) would label a
root-level file with the directory's name instead of `root`; no current caller can mix
them because every call site passes one consistent object.

Verdict: **CONFIRMED**

Evidence — the mechanism reproduces directly:

```sh
$ uv run python -c "
from pathlib import Path
from pager_duel import results
abs_rec = Path('recordings').resolve() / 'probe-qwen4-breaker.jsonl'
rel_dir = Path('recordings')
print('consistent relative:', results.group_of(rel_dir / 'probe-qwen4-breaker.jsonl', rel_dir))
print('mixed abs recording + rel dir:', results.group_of(abs_rec, rel_dir))
print('consistent absolute:', results.group_of(abs_rec, Path('recordings').resolve()))
"
consistent relative: root
mixed abs recording + rel dir: recordings
consistent absolute: root
```

A mixed-style pair returns `recordings` (the directory's name) where `root` is meant.

Call sites checked with `rg -n "summarize_recording|group_of|summarize_recordings" src tests site/src`:

- `results.py:116` — `summarize_recordings` derives paths from `recordings_dir.rglob(...)` and passes the same `recordings_dir` object down to `summarize_recording`.
- `cli.py:1312` — one `Path(args.recordings)` into `summarize_recordings`.
- `site.py:29` — one `recordings_dir` (from `cli.py:1323`, `Path(args.recordings)`) into `summarize_recordings`; `site.py:33` rglobs the same object.
- All `tests/test_results.py` call sites pass matching pairs (`Path(WON)` with `Path("recordings")`, `path` with `tmp_path`, etc.).

No caller mixes styles today, so the mislabelling is unreachable in current code — as the reviewer states. Non-blocking rating is fair.

### Finding 4 — Scope creep beyond the brief's file list — non-blocking

Reviewer's claim: `tests/test_cli.py`, `site/src/format.test.ts` and `site/src/App.css`
are not in the brief's file list, but each change was necessary (the CLI test parsed the
old single-grid layout; the `format.test.ts` fixture needs the now-required `group` field
to typecheck; the group `<h2>` headings need the CSS rule), and all are test- or
presentation-only.

Verdict: **CONFIRMED**

Evidence — the brief lists seven files (modify: `results.py`, `site.py`, `types.ts`,
`Results.tsx`; test: `tests/test_results.py`, `tests/test_site.py`,
`site/src/Results.test.tsx`). The diff touches ten:

```sh
$ git diff --name-only 1dd9bf1..1b67036
site/src/App.css
site/src/Results.test.tsx
site/src/Results.tsx
site/src/format.test.ts
site/src/types.ts
src/pager_duel/results.py
src/pager_duel/site.py
tests/test_cli.py
tests/test_results.py
tests/test_site.py
```

So three files are indeed outside the list. The necessity claims check out:

- The old `test_cli.py` logic, run verbatim against the new grouped CLI output, fails:

```sh
$ uv run pager-duel results > /tmp/pager-duel-check-results.txt   # exit 0
$ uv run python - <<'EOF'   # old test's parsing: split on "grid\n", count rows vs pairs
len(rows) = 23 len(pairs) = 5 -> assert passes: False
EOF
```

The old assertion cannot survive the change as written.

- `format.test.ts`: `types.ts` makes `group: string` required on `ResultsRow`; the fixture
  change adds `group: "final"`, and `pnpm typecheck` (`tsc -b`) passes with no errors on
  the current tree — consistent with the change being required for the typecheck to pass.
- `App.css`: the diff adds `.results h2` / `.results section:first-child h2` rules for the
  new group headings; presentation-only, as claimed.

All three additions are test- or presentation-only and none changes shipped behaviour
beyond grouping. The scope observation is accurate; non-blocking rating is fair.

### Suite re-runs (context for the verdicts)

```sh
$ uv run pytest tests/test_results.py tests/test_site.py -q
25 passed in 0.38s
$ uv run pytest tests/test_cli.py -q -k results
3 passed, 85 deselected in 0.56s
$ cd site && pnpm test
 Test Files  9 passed (9)
      Tests  56 passed (56)
$ cd site && pnpm typecheck
$ tsc -b            # no errors
```

These match the counts the reviewer reported.

### Check summary

| # | Place | Verdict |
|---|---|---|
| 1 | `site/src/Results.tsx` missing trailing newline | CONFIRMED (blocking per reviewer) |
| 2 | Version guard after the empty check | CONFIRMED (non-blocking) |
| 3 | `group_of` value-compares paths | CONFIRMED (non-blocking) |
| 4 | Three files outside the brief's list | CONFIRMED (non-blocking scope note) |

Tree state at the end of this check: `git status --short` clean.

## Response

All four findings were CONFIRMED by the checker. One blocking, three not; the blocking one is fixed, the other three are documented below with the reason each is not fixed.

**Finding 1 (blocking): `site/src/Results.tsx` had no trailing newline.** Fixed in commit 6a68949: the file now ends `}\n` (verified with `od -c`). Not a behavior change, so no test-first requirement applies; the site chains run green on the branch before the push.

**Finding 2 (confirmed, not fixed): the version guard runs after the empty check, so a version-1 export with `rows: []` shows "No matches exported yet" instead of the stale-export message.** Not fixed, for three reasons. Both branches name the re-export command, so the user gets the same instruction either way. The case is unreachable with real data: the exporter writes version 2 from this change on, and a version-1 file left over from before the change carries the twelve milestone recordings' rows, so it reaches the version guard — only a hand-made empty version-1 file would take the other branch. And the plan pins "the existing empty states (no `results.json`, or `rows: []`) are unchanged"; reordering the checks changes the behavior of one of those states, which the plan did not rule on. Cost if wrong: a stale empty export shows the neutral empty state instead of the stale wording — same command named, same fix for the user.

**Finding 3 (confirmed, not fixed): `group_of` compares parent paths by value, so a mixed relative/absolute pair would mislabel a root file.** Not fixed: the checker verified every call site passes one consistent directory object, so the mixed case cannot occur today, and the plan's ruling defines the group as the immediate parent directory name without mandating normalization. Cost if wrong: a future caller that mixes path styles mislabels root-level files; the grouping tests pin the consistent-directory case, so the day a caller changes, the test surface changes with it.

**Finding 4 (confirmed, not a defect): three files changed outside the brief's list — `tests/test_cli.py`, `site/src/format.test.ts`, `site/src/App.css`.** The checker confirmed each change is necessary and test-only or presentation-only: the old CLI test parsed the single-grid layout and fails against the grouped output as written (23 rows vs 5 pairs), the site fixtures need the now-required `group` field to typecheck, and the CSS is heading styling for the new tables. No action.

The record joins this response, the review and the check sections in `docs/reviews/results-grouping.md`.

