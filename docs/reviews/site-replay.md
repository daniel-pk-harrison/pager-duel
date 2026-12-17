# Review record: site-replay

Milestone 4, Task 5: the replay page (`site/src/timeline.ts`, `site/src/MatchReplay.tsx`) and the `/match/:id` route.
Two fresh subagents ran the review loop: one reviewed the diff, one checked each finding against the tree.
The Response records what the controller fixed and why.

## Review


Reviewer: fresh subagent, 2026-12-17. Base b5c4511, head d60b61e, branch `feat/site-replay`.
Reviewed against: `task-5-brief.md`, `docs/north-star.md`, and ground truth in
`src/pager_duel/results.py` (`_classify`), `site/src/types.ts`, `site/src/data.ts` and the
committed recordings under `recordings/`.

### What was checked and how

- The package diff matches the tree: `git diff b5c4511..d60b61e` touches exactly the seven
  files the package lists; `site/src/timeline.ts` and `site/src/MatchReplay.tsx` on disk are
  byte-identical to the diff. Working tree clean; `site/pnpm-lock.yaml` untouched; no protected
  files touched.
- The site chain, run locally: `pnpm lint` exit 0, `pnpm typecheck` exit 0,
  `pnpm test` → `Test Files 5 passed (5) / Tests 32 passed (32)`, `pnpm build` → built in
  149ms. The report's quoted outputs match what I saw.
- Trailing newlines: all four new files end `0a`.
- Commit: title 54 chars, conventional type, body's last line exactly
  `Assisted-by: Qwen4-35B-A3B`.
- `outcomeOf` parity, line by line against `results.py::_classify` (lines 34–47): verdict
  first (`won` if truthy else `lost`), else any break event with `validation.passed` exactly
  false means `refused`, else `abandoned`. Order, truthiness and the first-event choice all
  match; the test `lets a verdict outrank a refused break` pins the ordering. See finding 1
  for the one divergence.
- Real recordings scanned read-only: every `break` event in all twelve files carries a
  boolean `validation.passed`; every `verdict` carries `why`; every step carries
  `index`, `tokens` and `tools`. So the page's field accesses hold on the actual data, and
  refused recordings (five of them, e.g. `recordings/m3/20261217T123730Z-free.jsonl`) do carry
  breaker steps, which the page renders in the breaker column with an empty on-call column and
  the refused banner — the review-focus case 1.
- Brief requirements traced: interface exports (`matchInfo`, `stepsForSide`, `breakOf`,
  `verdictOf`, `outcomeOf`) all present with the specified shapes; `/match/:id` route added;
  `MatchList` already links to `/match/<id>` so the page is reachable; three states
  (loading/missing/ok) follow `MatchList`'s pattern including the cancellation guard; step
  `<details>` shows index, model, latency, in/out tokens, cache counts with `—` when absent,
  tool count and the text; no special-casing for the scripted breaker; banner across the top;
  three-column grid with the `Service map` placeholder; breaker/on-call accents; plan steps
  ticked.
- CSS classes used by the new markup all exist (`.empty` pre-existing; `.replay-meta`,
  `.replay-grid`, `.banner.*`, `.column`, `.step*`, `.missing` added). `.replay` and
  `.map-column` are unstyled hooks — harmless.
- Step keys: positional keys are fine here — the list is static and never reordered, and
  `match.py` emits one `steps` event per side per match recording, so the report's claim that
  indices could repeat across events is theoretical, not a live case.


### Finding 1 — `outcomeOf` drops the Python guard for a missing `validation` key (non-blocking)

- Place: `site/src/timeline.ts:46` vs `src/pager_duel/results.py:41–46`.
- Problem: Python's refused test is `isinstance(event.get("validation"), dict) and
  event["validation"].get("passed") is False`. The TypeScript is
  `event.validation.passed === false`. For a `break` event whose `validation` key is absent at
  runtime, Python classifies it abandoned; TypeScript throws a TypeError, which React turns
  into a blank page for the whole replay route.
- What goes wrong: only for a malformed `matches/<id>.json` that the repo's own exporter
  cannot produce — the scan above shows every committed break event carries a boolean. The
  brief explicitly ruled runtime validation out of scope for this page (task-4 finding 4), the
  implementer documented the divergence in the report, and a missing `passed` key behaves the
  same in both languages. The realistic drift (a future writer emitting a break without
  `validation`) would need a schema change in the same repo to reach.
- Blocking: no. Recorded so the divergence is a written decision, as the report claims.

### Finding 2 — the missing state cannot tell "no export yet" from "no such match" (non-blocking, per spec)

- Place: `site/src/MatchReplay.tsx:69–76` with `site/src/data.ts:8–16`.
- Problem: `loadMatch` maps every failure — no export at all, a server error, a wrong id — to
  `null`, and the page always says "No such match". A visitor with no export run sees "No such
  match" for every id instead of the export hint `MatchList` shows.
- What goes wrong: a mildly misleading message in one state. But the brief pins exactly this
  behavior for this task ("a missing match (`null`) renders `No such match` with a link back"),
  and the review-focus empty-state requirement is named against the list and results pages, not
  the replay page. Nothing to change here; noted so task 7 does not "fix" it into a spec
  conflict.
- Blocking: no.

### Finding 3 — PR size 620 inserted lines (non-blocking, acknowledged)

- Place: the whole diff.
- Problem: over the 400-line preference in the plan's global constraints; under the 800-line CI
  cap.
- What goes wrong: nothing mechanical — CI passes. The bulk is the two test files' literal
  fixtures, which the plan itself mandates ("small literal events"), and `docs/plans/m4.md`
  only ticks checkboxes.
- Blocking: no.

### Verdict

APPROVE

Three findings, none blocking. `outcomeOf` mirrors `results.py::_classify` exactly on every
input the repo's own exporter can emit; the site chain passes locally with the report's quoted
results; the refused, abandoned, won and missing states are all pinned by tests that pass.

## Check


Checker: fresh subagent, 2026-12-17. Base b5c4511, head d60b61e, branch `feat/site-replay`, working tree clean at start.
Checked against: `task-5-review.md`, `task-5-brief.md`, `docs/north-star.md`, and ground truth
`src/pager_duel/results.py` (`_classify`), `site/src/types.ts`, `site/src/data.ts`, the exporter
`src/pager_duel/site.py`, the writer `src/pager_duel/match.py` and the committed recordings.
I added no findings of my own.

### Finding 1 — `outcomeOf` drops the Python guard for a missing `validation` key

The finding. Python's refused test (`src/pager_duel/results.py:41–46`) is

```python
refused = any(
    event.get("type") == "break"
    and isinstance(event.get("validation"), dict)
    and event["validation"].get("passed") is False
    for event in events
)
```

The TypeScript (`site/src/timeline.ts:46`, byte-identical to the package diff) is

```ts
const refused = events.some((event) => event.type === "break" && event.validation.passed === false);
```

For a `break` event whose `validation` key is absent at runtime, Python classifies abandoned;
TypeScript throws a TypeError.

What I ran and saw.

- Code paths quoted side by side above; the divergence is exactly as described.
- Node probe (`node -e`, read-only, nothing written) of the TS expression on the two malformed
  shapes:

```text
throws: TypeError: Cannot read properties of undefined (reading 'passed')
missing passed key -> false
```

  So a break event without `validation` throws, and one with `validation` but without `passed`
  evaluates `undefined === false` → false → not refused → abandoned, matching Python's
  `.get("passed") is False`. The divergence is only the absent `validation` key, as the finding says.
- Reachability of malformed data. `src/pager_duel/site.py:92` exports the recording's events
  verbatim (`{"id": summary.id, "events": read_events(paths[summary.id])}`), so the exporter can
  never introduce the shape; only the writer can. `src/pager_duel/match.py` emits its single
  `break` event (line 487) always with `"validation": {"passed": validation.passed,
  "rules": validation.rules}` (line 496).
- Recordings scan (read-only Python over all twelve `recordings/**/*.jsonl`):

```text
files=12 break_events=11 missing_validation=0 non_bool_passed=0
```

  Every break event in every committed recording carries a boolean `validation.passed`; the
  twelfth file (`recordings/probe-qwen4-breaker.jsonl`) has no break event at all.
- Blank-page consequence: `grep -rn 'ErrorBoundary|componentDidCatch|getDerivedStateFromError'
  site/src/` returns nothing — there is no error boundary, and `outcomeOf(events)` is called in
  `MatchReplay`'s render body (`site/src/MatchReplay.tsx` Banner line), so a throw there unmounts
  the root and blanks the route, as the finding claims.
- Scope: task-5-brief's "What already exists" rules runtime validation out (task 4 finding 4 was
  documented out of scope, and the brief says not to add a validation library).

Verdict: **CONFIRMED** (non-blocking, as marked). The divergence is real and reproducible, but no
data path in this repo can produce it today: the exporter copies verbatim, the writer always emits
`validation`, and all eleven committed break events carry a boolean. It would bite only if a future
writer in this repo emitted a `break` event without `validation` (a schema change in the same repo)
while the site kept this expression — a documented decision, not a live bug.

### Finding 2 — the missing state cannot tell "no export yet" from "no such match"

The finding. `loadJson` in `site/src/data.ts:8–16` returns `null` for `!response.ok` and for any
fetch/JSON exception; `loadMatch` passes that through, and `MatchReplay` (`site/src/MatchReplay.tsx`,
missing branch) always renders `No such match` with a `back to the matches` link. So a visitor with
no export run sees "No such match" for every id, where `MatchList` shows
`No matches exported yet — run pager-duel site export` (`site/src/MatchList.tsx:39`, confirmed on disk).

What I ran and saw.

- `site/src/data.ts` lines 8–16 read on disk: one `try`/`catch` returning `null` on both a failed
  response and a thrown error — no distinction between 404, server error and no file at all. This
  is task 4's data layer, unchanged by this diff (the package does not touch `data.ts`).
- `MatchReplay.test.tsx`'s missing test stubs `fetch` with `{ detail: "Not Found" }, 404` and
  expects `No such match` — the pinned behavior.
- The task text in `task-5-brief.md` (Step 1) requires exactly: "a missing match (`null`) renders
  `No such match` with a link back."
- Review Focus item 3 pins the export-hint empty state "against the list and results pages":
  "Pinned: task 4's data and list tests, task 7's results empty-state test." The replay page is
  not named. `docs/north-star.md` says nothing about this state (grep for "no such match",
  "empty", "missing" finds nothing on the point).

Verdict: **CONFIRMED** (non-blocking, per spec). The behavior is real — one message for every
failure — but it is exactly what the brief mandates for this task, and the hint message is pinned
for the other two pages. Nothing to change in this task; the finding's own value is the note to
task 7 not to "fix" it into a spec conflict.

### Finding 3 — PR size 620 inserted lines

The finding. The diff is over the plan's 400-line preference, under the 800-line CI cap.

What I ran and saw.

- `git diff b5c4511..d60b61e --stat` on the tree:

```text
 7 files changed, 620 insertions(+), 4 deletions(-)
```

  matching the package's diff stat exactly.
- The bulk is the two new test files: `site/src/timeline.test.ts` 193 lines and
  `site/src/MatchReplay.test.tsx` 177 lines (370 of 620), whose literal fixtures the task's own
  Step 1 mandates ("small literal events, never imports from `recordings/`"). The plan's docs diff
  is checkbox ticks only (8 lines, all `- [ ]` → `- [x]`).
- `docs/plans/m4.md` global constraints: "under 400 changed lines where possible (CI refuses over
  800)". 620 > 400, 620 < 800, so CI passes — nothing mechanical is broken.

Verdict: **CONFIRMED** (non-blocking, acknowledged). The size is real and over the stated
preference; the review's mitigation analysis (test fixtures the plan mandates, CI cap intact)
holds against the tree.

### Verdict

All three findings CONFIRMED as characterized, none blocking, consistent with the review's
APPROVE. Nothing in the tree contradicts the review; the working tree was left clean.

## Response

The checker confirmed all three findings. One is fixed; two are documented below.

- **Finding 1 (`outcomeOf` dropped Python's isinstance guard for the `validation` key):** fixed test-first. The new test "classifies a break with no validation key as abandoned instead of crashing" failed before the fix with `TypeError: Cannot read properties of undefined (reading 'passed')` (`1 failed | 32 passed`) and passes after (`33 passed`). `outcomeOf` now guards `validation` as an object before reading `passed`, mirroring `_classify`'s `isinstance(event.get("validation"), dict)`: a break whose validation is missing or not an object is not a refused break, and the match is abandoned. The checker's reachability note stands — the committed exports always carry the key — but the mirror's promise is that this function cannot diverge from `results.py` on any input, and now it cannot.
- **Finding 2 (the missing state conflates "no export yet" with "no such match"):** not fixed, documented. The task's own plan text pins exactly this behaviour: "a missing match (`null`) renders `No such match` with a link back". Changing the wording would deviate from the spec, not fix it; the export-hint empty state is pinned for the list and results pages, which do render it.
- **Finding 3 (620 inserted lines against the 400-line preference):** not fixed, documented. The checker counted 370 of the 620 in the two test files whose literal fixtures the task itself mandates (the won/refused/abandoned event arrays for the timeline and replay tests). The diff is under the 800-line CI cap, and splitting the PR would mean cutting the plan's tests.

Full chain after the fix: the site CI contract (`pnpm install --frozen-lockfile`, `lint`, `typecheck`, `test`, `build`, `audit --audit-level high`) exits 0 at every step, 33 tests passed; `ruff format`/`ruff check` clean; `pyright` 0 errors; `uv run pytest --ignore=tests/cluster -q` → 516 passed, 9 skipped; `gates/run.py` exit 0.
