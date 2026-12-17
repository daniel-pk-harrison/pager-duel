# Review record: site-results

Milestone 4, Task 7: the results table page (`site/src/Results.tsx`, `site/src/format.ts`) and the `/results` route.
Two fresh subagents ran the review loop: one reviewed the diff, one checked each finding against the tree. This review filed zero findings; the check verifies the review's claims.
The Response records what the controller fixed and why.

## Review


Reviewer: fresh review subagent. Base `6779294` (main), head `85ff794`, branch `feat/site-results`.
Reviewed against `.superpowers/sdd/m4/task-7-brief.md`, the north star, and the ground-truth exporter (`src/pager_duel/site.py`, `src/pager_duel/results.py`).


### What was checked, and how

**Pinned strings, character for character (byte-level codepoint scan, not by eye):**

- `site/src/format.ts:12` — `formatBounds` joins with U+2013 EN DASH: `"22%–89%"`. Matches the brief's `"60% (22%–89%)"` style. Correct.
- `site/src/format.ts:19` — the undecided cell returns U+2014 EM DASH `"—"`. Correct.
- `site/src/format.test.ts:27,37,41` — the pinned expectations `"60% (22%–89%)"`, `"0%–100%"`, `"22%–89%"` all carry the en dash (U+2013). Correct.
- `site/src/Results.tsx:28` — empty state `No matches exported yet — run pager-duel site export` with U+2014 EM DASH; byte-identical to `site/src/MatchList.tsx:39` (verified with `cat -A`: both `M-bM-^@M-^T`). The brief required the same sentence as the list. Correct.
- Footnote (`site/src/Results.tsx:66-68`) — contains the pinned sentence `Losses, refusals and abandoned matches are shown, not hidden.` verbatim, then a second sentence naming the Wilson interval, which step 3 requires. Correct.
- Column header `On-call win rate (95% CI)` (`site/src/Results.tsx:46`) — matches the brief's column list exactly; the full nine-header order asserted in `Results.test.tsx:57-67` matches the brief: Breaker, On-call, Attempts, Valid breaks, Won, Lost, Refused, Abandoned, On-call win rate (95% CI).

**Column semantics against the exporter (the point a happy-path test cannot catch):**

- `results.py:82-83` documents `won`/`lost` as the on-call's numbers (the referee decides the on-call's win or loss), and `site.py:62-73` computes `win_rate = won / (won + lost)` with `wilson(won, decided)` — the on-call win rate over decided matches only. The page's rate column is labelled "On-call win rate (95% CI)" and the `Results.tsx:45` comment says so. The page renders what the exporter wrote and computes nothing but the label rounding (`Math.round(x * 100)`), consistent with the exporter's 4-decimal rounding. Correct.
- Nulls: `site.py:75-85` writes all three rate fields null exactly when nothing was decided; `formatRate` returns "—" when any of the three is null. Consistent.
- Row key `${row.breaker}/${row.oncall}`: the exporter's grid is a dict keyed by the `(breaker, oncall)` pair (`site.py:61`, `results.py:84-89`), so pairs are unique and the key is safe. (Model names carry no `/`; the only theoretical collision would need a slash inside a model name, which does not occur.)
- `valid_breaks` counts every non-refused summary (`results.py:91-92`); the page shows it as a plain count. Consistent with the CLI table's columns.

**Step-1 test requirements from the brief:**

- `format.test.ts`: 0.6/0.22/0.89 → `60% (22%–89%)`; null → `—`; bounds 0 and 1 → `0%`/`100%` (`0%–100%`). All present, plus one extra en-dash join test.
- `Results.test.tsx`: one `<tr>` per fixture row with every count cell asserted, including Refused and Abandoned (`Results.test.tsx:70-84`); the undecided row's rate cell pinned to `—`; the empty state on `loadResults` → null, on `rows: []`, and not claimed while loading; the footnote asserted. All present. The empty-rows and loading tests exceed the brief; both are reasonable.

**Diff hygiene:**

- Files touched: exactly the brief's list — four created (`Results.tsx`, `format.ts`, `Results.test.tsx`, `format.test.ts`), two modified (`App.tsx`, `App.css`), plus `docs/plans/m4.md` with only the four Task 7 checkboxes ticked. 296 insertions, 4 deletions — well under 400.
- Nothing protected touched; `site/pnpm-lock.yaml` unchanged (no new dependency); no `dist/` (gitignored; confirmed `git status` clean after a local build).
- All four new files end with a trailing newline (verified with a byte scan).
- Commit message: conventional title, body ends with exactly `Assisted-by: Qwen4-35B-A3B`.
- No private paths or machine details in any new file.

**Commands I ran (all from the committed tree, `85ff794`, working tree clean):**

- `cd site && pnpm lint && pnpm typecheck && pnpm test && pnpm build` — eslint clean, `tsc -b` clean, `Test Files 9 passed (9), Tests 56 passed (56)` (47 before, +9 new, matching the report), `vite build` succeeded (`✓ built in 114ms`).
- `uv run python gates/run.py` — all four gates ran, exit 0.
- No Python file changed in this commit, so I did not re-run the full Python suite; the gates cover the committed files.

**Claims in the report checked against the tree:** every command output it cites matches what I reproduced or could reproduce; the decisions it records (empty state covering `rows: []`, footnote's second sentence, mirrored empty-state sentence, `Pick` parameter type, row key) are all visible in the diff and are reasonable.

### Findings

None. No blocking findings, no non-blocking findings worth filing.

Notes on things I looked at and cleared, so the check step does not have to re-derive them:

- The `useEffect` fetch pattern violates the general "never fetch in effects" rule, but it is the pattern the brief names as established (`MatchList.tsx`) for this static-fetch app, and the report records the decision. Not a finding.
- `Results.test.tsx:84` compares the rate cell to `formatRate(row)` — the same function the component uses — which is tautological for the rate text alone. Cleared: `format.test.ts` pins the format contract independently, and the undecided cell is pinned to the literal `—` at `Results.test.tsx:87`.
- The empty-state sentence is duplicated (mirrored) between `MatchList.tsx` and `Results.tsx` rather than shared. The brief allows "reuse or mirror it exactly"; importing would have meant editing a file outside the task's list. Both tests pin the sentence, so a drift fails CI. Cleared.

### Verdict

APPROVE

## Check


Checker: fresh check subagent. Base `6779294` (main), head `85ff794`, branch `feat/site-results`.
Checked the review's four claims against the tree, reproducing each. No findings of my own; one note at the end.

### Claim 1 — pinned strings byte-exact against the plan

Method: extracted the pinned strings from `docs/plans/m4.md` itself, then ran a Python codepoint/byte scan (`open(..., encoding='utf-8')`, `in` checks, `hex(ord(c))`) over `site/src/format.ts`, `site/src/Results.tsx`, `site/src/MatchList.tsx`, `site/src/format.test.ts` and `site/src/Results.test.tsx`.

Real output:

```text
plan contains '60% (22%–89%)': True
plan contains '60% (22%—89%)': False
plan contains 'No matches exported yet — run pager-duel site export': True
plan contains 'Losses, refusals and abandoned matches are shown, not hidden.': True
plan contains 'On-call win rate (95% CI)': True
formatBounds join line codepoints around dash: ['0x2013'] -> '  return `${percent(low)}–${percent(high)}`;'
empty-cell line: '    return "—";' ['0x2014']
format.test.ts contains '60% (22%–89%)': True
format.test.ts contains '0%–100%': True
format.test.ts contains '22%–89%': True
format.test.ts contains '"—"': True
Results empty-state exact: True
MatchList empty-state exact: True
MatchList bytes: b'No matches exported yet \xe2\x80\x94 run pager-duel site export'
Results  bytes: b'No matches exported yet \xe2\x80\x94 run pager-duel site export'
footnote exact in Results.tsx: True
header exact in Results.tsx: True   (<th>On-call win rate (95% CI)</th>)
```

The nine-header order asserted in `Results.test.tsx` matches the brief exactly: Breaker, On-call, Attempts, Valid breaks, Won, Lost, Refused, Abandoned, On-call win rate (95% CI) (printed from the test's `expect(headers).toEqual([...])`).

**CONFIRMED.** Every pinned string in the diff is byte-exact against the plan: en dash U+2013 between the bounds, em dash U+2014 in the empty cell and in the empty-state sentence (which is byte-identical to `MatchList.tsx`), the footnote sentence verbatim, and the column header exact.

### Claim 2 — column semantics match the exporter

Method: read the ground-truth sources.

- `src/pager_duel/results.py:80-94` — the grid docstring: "`won`/`lost` are the on-call's numbers: the referee decides the on-call's win or loss." `valid_breaks` counts every non-refused summary (line 91-92).
- `src/pager_duel/site.py:62-73` — `decided = counts["won"] + counts["lost"]`; `win_rate = round(counts["won"] / decided, 4)` with `wilson(counts["won"], decided)` — the on-call's win rate over decided matches only.
- `src/pager_duel/site.py:75-85` — when nothing was decided, `win_rate`, `win_rate_low` and `win_rate_high` are all written `null`.
- `site/src/format.ts:18-19` — `formatRate` returns `"—"` (U+2014, verified above) when any of the three is null; it never renders a zero for an undecided cell.
- `site/src/Results.tsx:46` — the rate column is labelled `On-call win rate (95% CI)`; the count cells (`Results.tsx:52-59`) render the exporter's fields verbatim; the page computes nothing beyond `Math.round(x * 100)` for the label.
- `site/src/types.ts:26-40` — `ResultsRow` keys match exactly what `site.py` writes.

**CONFIRMED.** The rate is the on-call's win rate over decided matches, per the exporter's own docstring and code, and undecided cells show the em dash, never a zero.

### Claim 3 — the site chain and gates pass on the commit as it stands

Method: ran each command from the committed tree, `git status --short` empty before and after, branch `feat/site-results`, head `85ff794`.

Real output:

```text
pnpm lint      -> eslint . , exit 0
pnpm typecheck -> tsc -b , exit 0
pnpm test      -> Test Files  9 passed (9)
                      Tests  56 passed (56)     exit 0
pnpm build     -> dist/assets/index-puW2c9lF.js 265.20 kB │ gzip: 83.90 kB
                  ✓ built in 130ms              exit 0
uv run python gates/run.py -> gate: no_home_paths / recording_schema /
                  recording_validation / strict_types, exit 0
```

**CONFIRMED.** All four pnpm scripts and `gates/run.py` exit 0 on `85ff794` with a clean tree. (The review cited `✓ built in 114ms`; mine was 130ms — build-time variance, same result.)

### Claim 4 — the package diff matches the actual commit

Method: extracted the `## Full diff` section of `.superpowers/sdd/m4/task-7-package.md` and compared it against `git diff 6779294..85ff794`, both raw and per-file on the changed lines only.

Real output:

```text
package diff == real commit diff: False   (context/hunk-header differences only)
same file sets: True
docs/plans/m4.md:          changed-lines identical: True (pkg 8 vs real 8)
site/src/App.css:          changed-lines identical: True (pkg 23 vs real 23)
site/src/App.tsx:          changed-lines identical: True (pkg 2 vs real 2)
site/src/Results.test.tsx: changed-lines identical: True (pkg 131 vs real 131)
site/src/Results.tsx:      changed-lines identical: True (pkg 71 vs real 71)
site/src/format.test.ts:   changed-lines identical: True (pkg 43 vs real 43)
site/src/format.ts:        changed-lines identical: True (pkg 22 vs real 22)
```

The raw comparison differs only in context lines and hunk headers (the package's diff was generated with wider context — e.g. its first `docs/plans/m4.md` hunk is `@@ -472,34 +472,34 @@` where plain `git diff` gives `@@ -479,20 +479,20 @@`). Every `+`/`-` line is byte-identical per file, the file set is identical (7 files, 296 insertions, 4 deletions, matching the package's own diff stat and the real stat), and the commit message ends with exactly `Assisted-by: Qwen4-35B-A3B`.

**CONFIRMED.** The package diff and the real commit carry the same changes to the same seven files; nothing is hidden between them.

### Verdict

The review's zero-findings result stands. Working tree left as found: `git status --short` empty after all commands (the build's `dist/` is gitignored).

Note: none. The reviewer missed nothing I could find; the only imprecisions are cosmetic in the review's text — the en-dash join it cites at `format.ts:12` actually sits on line 9 (line 12 is the doc comment), and the package's diff uses wider context than a plain `git diff`, neither of which affects any claim or verdict.

## Response

The reviewer filed zero findings, and the checker independently confirmed all four of the review's claims with evidence: a codepoint scan showing the en dash (U+2013) and em dash (U+2014) strings byte-exact against the plan and against `MatchList.tsx`; the column semantics verified against `results.py` and `site.py` (the on-call's win rate over decided matches, nulls never zeroes); the full site chain and gates re-run on the commit as it stands (56 tests passed); and a byte-for-byte comparison of the review package against the real diff.

There was nothing for the controller to fix: no findings to repair, no behavior change to pin with a test, and no fix commit in this pull request. The branch carries the implementer's commit, and the checker re-verified the green state on it.
