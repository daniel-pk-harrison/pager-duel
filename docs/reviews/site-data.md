# Review record: site-data

Milestone 4, Task 4: the data layer and the match list page (`site/src/types.ts`, `data.ts`, `MatchList.tsx`).
Two fresh subagents ran the review loop: one reviewed the diff, one checked each finding against the tree.
The Response records what the controller fixed and why.

## Review


Reviewer: fresh subagent, briefed with the task-4 brief, the review package (base 5f4b7e2, head 698320b), the north star and the implementer's report.
Method: read the brief, the package diff, the north star and the report; compared `site/src/types.ts` field by field against the writers (`src/pager_duel/site.py`, `src/pager_duel/results.py`, `src/pager_duel/match.py`, `src/pager_duel/agents.py`, `src/pager_duel/referee.py`, `src/pager_duel/recording.py`) and against a read-only scan of every recording under `recordings/`; ran `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build` in `site/` and `uv run python gates/run.py` at the repo root. No file was modified.


### What was checked and found correct

- `Outcome` matches `results.py`'s `Literal["won", "lost", "refused", "abandoned"]`; `MatchRow` and `IndexFile` match the index the export writes in `site.py` (id, ts, break, breaker_model, oncall_model, outcome, steps, version 1); `ResultsRow` and `ResultsFile` match `site.py`'s results export including the nullable `win_rate`/`win_rate_low`/`win_rate_high` on cells with nothing decided.
- `MatchEvent`: all nine keys match the recordings, and `limits` carries exactly the ten keys seen across every recording. `SchemaEvent` matches `recording.py`'s `_schema_event`. `StepsEvent.stopped_by` matches the five-value `Literal` at `agents.py:42`. `BreakEvent`: `alert` is genuinely optional (absent in 7 of 11 break events), `validation.rules` values are booleans, `diff[]` entries carry exactly {kind, name, op, fields} with `op` in create/update/delete and fields a dotted path mapped to a two-element list. `VerdictEvent.inputs.regressions_baseline` is correctly optional: present as `[]` in 3 of the 4 verdicts, absent in the rest, never null. The eight `checks` phases in the type's comment match the eight observed. `MatchFile` matches `site.py:92` (`{"id", "events"}`), and the `RecordingEvent` union honestly includes `SchemaEvent`, which the export round-trips.
- `data.ts`: `DATA_BASE` derives from `import.meta.env.BASE_URL` + `"data/"` as specified; the built bundle inlines `` `./data/` `` (verified in `dist/assets/index-*.js`). `loadJson` returns null on non-ok and on any throw, including a `json()` parse failure, so no caller can see a rejection. `loadMatch` encodes the id.
- `MatchList` + tests: the table, the per-outcome badge classes, the `#/match/<id>` link, `formatOutcome`, and both empty-state inputs (null index, zero matches) are implemented and covered; the empty-state sentence matches the plan's pinned text exactly. The report's decision to drop the `<code>` wrapper is right for the pinned sentence.
- Commands, run by me at head: `pnpm lint` exit 0, `pnpm typecheck` exit 0, `pnpm test` 3 files / 14 tests passed, `pnpm build` exit 0, `uv run python gates/run.py` exit 0. The lockfile is untouched. No private paths, names or machine details in the new files.

### Findings

**1. `Step.tools` in `site/src/types.ts:57` does not mirror what the writer emits — blocking.**

Line 57 declares:

```ts
tools: { arguments: Record<string, unknown>; is_error: boolean; result: string }[];
```

Two errors, both against ground truth:

- The `tool` key is missing. `src/pager_duel/match.py:206` writes `{"tool": t.call.name, "arguments": ..., "result": ..., "is_error": ...}` unconditionally, and a scan of every recording finds all 333 tool entries across 233 steps carry exactly {tool, arguments, result, is_error}. The declared type omits the tool name — the one field a replay page needs to say *which* tool a call was.
- `result: string` is wrong. `src/pager_duel/agents.py:158-166` (`_payload`) returns parsed JSON of any shape, plain text, or `None`. The recordings hold 256 dict, 17 list and 60 str results. `result` should be something like `unknown` (or `string | Record<string, unknown> | unknown[] | null`).

What goes wrong: the brief's ground-truth section makes mirroring the writers a requirement ("never guess field names"), and tasks 5 and 7 build directly on these interfaces. Task 5's replay page renders steps and their tool calls; with this declaration the implementer either ships a page that cannot show the tool name, or renders dict/list results as "[object Object]", or silently casts around the type — and the cast will look sanctioned because the type was already wrong. The report compounds it: its verification section states "A tool entry is `{arguments, is_error, result}`", which the scan above refutes; the key-set claim was checked only loosely.

Fix: add `tool: string` and widen `result` in the declaration. A behavior-free type change needs no new failing test, but the report should be corrected so the check phase sees the accurate claim.

**2. `MatchList` shows the "not exported yet" empty state while the fetch is in flight — non-blocking.**

`site/src/MatchList.tsx`: `index` starts `null`, and the guard `if (index === null || index.matches.length === 0)` renders the pinned empty-state sentence. So every visitor with a valid export briefly sees "No matches exported yet — run pager-duel site export" before the table replaces it. The brief does not pin a loading state, and the report at least acknowledges a decision here — but it states the decision backwards ("Nothing renders while the fetch is in flight"), which is not what the code does. Either render nothing until the fetch settles (an extra state) or correct the report; not worth blocking on.

**3. All five new files lack a trailing newline — non-blocking.**

`site/src/types.ts`, `data.ts`, `MatchList.tsx`, `data.test.ts`, `MatchList.test.tsx` each end without a final newline (confirmed with `tail -c 1`); every pre-existing file in `site/src` ends with one. No prettier or gate enforces it here (lint passes), so this is consistency noise that will show up as a spurious first line in the next diff touching these files. Fix in the same pass as finding 1.

**4. No runtime validation at the data boundary — non-blocking, note for later tasks.**

`loadJson` casts the parsed JSON to the declared type, and `MatchList` then reads `index.matches.length` and `formatOutcome(match.outcome)` unguarded. A malformed or foreign `index.json` (valid JSON, wrong shape) throws inside render and blanks the page instead of showing the empty state, and an outcome outside the union renders `undefined` in a badge with a garbage class. The brief only requires `null` on a non-ok response or a thrown fetch, the data is produced by our own export command, and the report flags this openly — so it is in scope as written. Noted because tasks 5 and 7 inherit the same pattern and the replay page will render far more untrusted-from-a-type's-view fields.

**5. The date cell links to `/match/<id>` before that route exists — non-blocking, by design.**

`App.tsx` registers only `/`, so clicking a match today navigates to a blank page. The brief explicitly defers the route to task 5, and the plan sequences it that way; recorded here only so it is not rediscovered.

### Verdict

REQUEST_CHANGES

One blocking finding (1). Fix `Step.tools`, correct the report's tool-entry claim, and — cheap to do in the same commit — add the trailing newlines (finding 3). Findings 2, 4 and 5 need no code change; the report's inaccurate sentence under finding 2 should be corrected in the response.

## Check


Checker: fresh subagent, briefed with the check brief (`.superpowers/sdd/m4/task-4-check-brief.md`).
Method: read the review, the package, the task brief, the north star's pinned decisions and the report; compared `site/src/types.ts` against the writers (`src/pager_duel/match.py`, `agents.py`, `site.py`); scanned every recording under `recordings/` read-only with a throwaway Python script; checked file endings with `tail -c 1 | od -c`; inspected `MatchList.tsx`, `data.ts`, `App.tsx` and the report's quoted sentences; ran `pnpm lint`, `pnpm typecheck`, `pnpm test` in `site/` at head 698320b. No file was modified (`git status --short` empty before and after; this report sits under the gitignored `.superpowers/`).

### Finding 1 — `Step.tools` does not mirror the writer (blocking)

The review says `site/src/types.ts:57` declares
`tools: { arguments: Record<string, unknown>; is_error: boolean; result: string }[];`
missing the `tool` key and typing `result` as `string`.

Verified against the tree:

- `site/src/types.ts:57` reads exactly:
  `tools: { arguments: Record<string, unknown>; is_error: boolean; result: string }[];`
  — no `tool` key, `result: string`.
- Writer, `src/pager_duel/match.py:205-207` (`rg -n "tool|is_error" src/pager_duel/match.py`):

  ```python
  "tools": [
      {"tool": t.call.name, "arguments": t.call.arguments, "result": t.result, "is_error": t.is_error}
      for t in step.tool_outcomes
  ```

  The `tool` key is written unconditionally.
- `src/pager_duel/agents.py:158-166` (`_payload`) returns `json.loads(item.text)` (any JSON shape), the raw text on `json.JSONDecodeError`, or `None` when no text item exists. So `result` is not a string.
- Recording scan (read-only, every `recordings/**/*.jsonl`, every `steps` event):

  ```text
  steps: 233 tool entries: 333
  keysets: {('arguments', 'is_error', 'result', 'tool'): 333}
  result types: {'list': 17, 'dict': 256, 'str': 60}
  ```

  Every one of the 333 tool entries carries exactly {tool, arguments, result, is_error}, and `result` is a dict (256), a list (17) or a str (60) — never only a string.
- The export does not reshape anything: `src/pager_duel/site.py:92` writes `{"id": summary.id, "events": read_events(paths[summary.id])}` — the recording's events verbatim — so the exported `matches/<id>.json` holds the same shapes.
- The report's compounding claim is real: `task-4-report.md:120` says "A tool entry is `{arguments, is_error, result}`", which the scan refutes.

CONFIRMED. Both claimed errors are real against the writer, the recordings and the export; the declared type omits `tool` and mis-types `result`. The fix (add `tool: string`, widen `result` to `unknown`) and the report correction are warranted.

### Finding 2 — empty state shows while the fetch is in flight (non-blocking)

The review says `MatchList.tsx` starts `index` as `null` and its guard renders the pinned empty-state sentence, so every visitor with valid data briefly sees "No matches exported yet", and the report states the decision backwards.

Verified:

- `site/src/MatchList.tsx:18`: `const [index, setIndex] = useState<IndexFile | null>(null);` — the initial render has `index === null`.
- `site/src/MatchList.tsx:31-35`: `if (index === null || index.matches.length === 0) { return (<p className="empty">No matches exported yet — run pager-duel site export</p>); }` — with `index` null, this returns the empty-state paragraph, not nothing.
- The fetch happens in `useEffect` (line 21), which runs after the first paint, so the empty-state sentence is on screen at least one frame on every visit, valid export or not.
- `task-4-report.md:60` says "Nothing renders while the fetch is in flight; the empty state covers both a null index and an index with no matches" — the code renders the empty state, not nothing, so the report's sentence is wrong about the first paint, exactly as the review says.

CONFIRMED. The flash is real; the brief does not pin a loading state, and the finding is correctly marked non-blocking. The response should either render nothing until the fetch settles or correct the report's sentence.

### Finding 3 — the five new files lack a trailing newline (non-blocking)

Verified with `tail -c 1 <file> | od -c` in `site/`:

```text
src/types.ts: 0000000   ;
src/data.ts: 0000000   }
src/MatchList.tsx: 0000000   }
src/data.test.ts: 0000000   ;
src/MatchList.test.tsx: 0000000   ;
---
src/main.tsx: 0000000  \n
src/App.tsx: 0000000  \n
src/App.css: 0000000  \n
src/App.test.tsx: 0000000  \n
```

Each of the five new files ends on a non-newline byte; the four pre-existing site files end with `\n`. `pnpm lint` passes either way (run below), so nothing enforces this today.

CONFIRMED. Consistency-only, correctly non-blocking; cheap to fix in the same pass as finding 1.

### Finding 4 — no runtime validation at the data boundary (non-blocking, note for later)

The review says `loadJson` casts the parsed JSON to the declared type, `MatchList` reads `index.matches.length` and `formatOutcome(match.outcome)` unguarded, and a malformed-but-valid-JSON `index.json` would throw in render and blank the page.

Verified against the tree:

- `site/src/data.ts:12`: `return (await response.json()) as T;` — a bare cast; any valid JSON passes as the declared type.
- `site/src/MatchList.tsx:31`: `index.matches.length` is read with no check that `matches` is an array. If `index.json` were `{"version": 1}` (valid JSON, wrong shape), this throws a `TypeError` during render; there is no error boundary in `App.tsx` (its `<Routes>` has only the one `<Route>`), so React unmounts the tree — a blank page, not the empty state.
- `site/src/MatchList.tsx:59`: `className={`outcome ${match.outcome}`}` and `formatOutcome(match.outcome)` (line 13-15: `OUTCOME_LABELS[outcome]`). An outcome outside the union yields `undefined` text and a garbage class name. React renders `undefined` as nothing rather than the string "undefined", so the review's "renders `undefined` in a badge" is a touch loose on the visible text — but the mechanism (no validation, garbage class, empty badge) is as described.
- Scope check: the task brief requires `null` only "on a non-ok response or a thrown fetch error" (`data.ts` docstring and tests match), the data comes from this repo's own export, and the report flags the cast openly. So the finding is in scope as a note, not a defect against the brief.

CONFIRMED, with the small correction that an unknown outcome renders an empty badge rather than the literal text "undefined". The note that tasks 5 and 7 inherit the pattern is fair.

### Finding 5 — the date cell links to `/match/<id>` before the route exists (non-blocking, by design)

Verified:

- `site/src/App.tsx:16`: `<Route path="/" element={<MatchList />} />` is the only registered route, inside `HashRouter` (line 6). `site/src/MatchList.tsx:53` links with `<Link to={`/match/${match.id}`}>`.
- The task brief's Interfaces section and plan sequence the replay route to task 5 ("tasks 5 and 7 build the replay, service map and results pages on top of the interfaces you produce"; task 5 owns the `#/match/<id>` route), so this is the planned order, not an oversight.

CONFIRMED as fact, correctly non-blocking and by design; nothing to fix in this task.

### Commands run at head

- `git status --short` — empty (clean tree, before and after this check).
- `pnpm lint && pnpm typecheck && pnpm test` in `site/` — eslint clean, `tsc -b` clean, `Test Files 3 passed (3) / Tests 14 passed (14)`.
- `git diff --stat main...HEAD` — 8 files, 531 insertions / 13 deletions, matching the package (the five new files, App.tsx, App.css, docs/plans/m4.md).
- Recording scan and file-ending checks quoted above; `site.py:92`, `match.py:205-207`, `agents.py:158-166` read directly.

### Verdict

All five findings CONFIRMED, none rejected. The blocking finding (1) reproduces exactly: the type omits `tool` and types `result` as `string` while all 333 recorded tool entries carry {tool, arguments, result, is_error} with dict/list/str results. REQUEST_CHANGES stands.

## Response

The checker confirmed all five findings. The blocking one and two non-blocking ones are fixed; the other two are documented below.

- **Finding 1 (blocking — `Step.tools` did not match the recordings):** fixed test-first. A `Step` fixture with the real tool entries (the `tool` key; `result` as object, array and string) was added to `data.test.ts`; `pnpm typecheck` failed before the fix with four errors (`'tool' does not exist in type …`, `Type '{ items: []; }' is not assignable to type 'string'`, `Type '[string, string]' is not assignable to type 'string'`, `Property 'tool' does not exist …`) and passes after. `types.ts` now exports a `ToolCall` type matching what every tool entry in the recordings carries — `tool`, `arguments`, `result`, `is_error`, with `result` as `Record<string, unknown> | unknown[] | string` (the checker's scan: 333/333 entries carry the four keys; results split 256 dict / 17 list / 60 str).
- **Finding 2 (the empty state rendered while the fetch was in flight):** fixed test-first. The new test "does not claim the empty state while the index is still loading" (a promise that never settles) failed before the fix — `1 failed | 15 passed` — and passes after. `MatchList` now distinguishes loading (`undefined`, renders nothing) from no data (`null`, the empty state). The checker also showed the implementer's report stated the old behaviour backwards; the report is part of the record, the code is what ships.
- **Finding 3 (five files lacked trailing newlines):** fixed — all five task-4 files now end with a newline, and the site chain re-passed.
- **Finding 4 (no runtime validation of the fetched JSON):** not fixed, documented. The plan scopes `data.ts` to `null` on a failed fetch; the JSON is written by this repo's own `pager-duel site export`, whose shapes task 2's tests pin — a malformed file would be an export bug, not untrusted input. Runtime schema validation would add a dependency the plan does not ask for. The reviewer noted the gap for tasks 5 and 7; it is carried in the ledger so those tasks can weigh it.
- **Finding 5 (the date cell links to `/match/<id>` before the route exists):** not fixed — by design. The plan sequences the `/match/:id` route to task 5, which lands in this same milestone before anything is published.

Full chain after the fixes: the site CI contract (`pnpm install --frozen-lockfile`, `lint`, `typecheck`, `test`, `build`, `audit --audit-level high`) exits 0 at every step; `ruff format`/`ruff check` clean; `pyright` 0 errors; `uv run pytest --ignore=tests/cluster -q` → 516 passed, 9 skipped; `gates/run.py` exit 0.
