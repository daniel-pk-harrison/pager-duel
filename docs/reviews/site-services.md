# Review record: site-services

Milestone 4, Task 6: the service map, customer health and the timeline scrubber (`selectors.ts`, `ServiceMap.tsx`, `Timeline.tsx`, replay wiring).
Two fresh subagents ran the review loop: one reviewed the diff, one checked each finding against the tree.
The Response records what the controller fixed and why.

## Review


Reviewed: branch `feat/site-services`, commit 66ea040 on top of main 92c501c,
against the task-6 brief's plan text, the north star, the actual tree and the recordings.

### What was checked

- The package's full diff against `git diff 92c501c..66ea040`: the added and removed
  lines are byte-identical (759 content lines, equal); the package differs from the real
  diff only in hunk context sizes, which is a packaging artifact, not a discrepancy.
- The working tree is clean at 66ea040; every file in the diff exists as shown.
- Site chain re-run from `site/`, all exit 0:
  `pnpm lint` (no output), `pnpm typecheck` (no output), `pnpm test`
  (`Test Files 7 passed (7)`, `Tests 47 passed (47)`), `pnpm build`
  (`✓ built in 115ms`).
- `uv run python gates/run.py` → all four gates, `gates exit: 0`.
- Ground truth in the recordings (read-only): every `checks` event carries
  `phase` and `round`; every `health` event carries `passed` and `result`; all 1,193
  `ts` values across the 12 recordings are ISO-8601 UTC `Z` and strictly non-decreasing
  in file order, which supports the string-comparison and file-order assumptions in
  `selectors.ts` and `markersOf`. `types.ts` needed no change and was not changed.
- The m3 recording `recordings/m3/20261217T112039Z-real-proxy-wrong-port.jsonl`: the
  match inventory holds 38 Kubernetes resource names; the 10 customer-check names
  (`home`, `checkout`, …) are disjoint from it.
- The brief's pinned test requirements are present: markers in ts order including the
  verdict, `onChange(index)` from the range input, and the replay-column highlight
  asserted via `.step.selected` (a step earlier than the scrub selected, a later one
  not) in the two `MatchReplay` integration tests.

### Findings

### 1. All five created files lack the required trailing newline — BLOCKING

Place: `site/src/ServiceMap.tsx`, `site/src/Timeline.tsx`, `site/src/Timeline.test.tsx`,
`site/src/selectors.ts`, `site/src/selectors.test.ts` (end of each file).
The brief's Environment facts pin: "Every file you create or modify must end with a
trailing newline."
Verified two ways: the diff's `\ No newline at end of file` markers on all five files,
and `tail -c 1` on each in the tree — none ends in `\n`. The two modified files
(`MatchReplay.tsx`, `timeline.ts`) are fine.
What goes wrong: nothing detects it — the site's eslint config has no formatting rules
(no `eol-last`, no prettier) and no gate covers site files — so the violation survives
the whole CI chain and every later diff touching these files carries a noisy
`\ No newline` marker. The report does not mention it, so nobody downstream would catch
it either.
This is a direct violation of a requirement the brief states explicitly; it is the one
confirmed miss against the brief. Fix is trivial (append a newline to each of the five
files); it must land before merge.

### 2. `stepsForSide` is now dead production code — not blocking

Place: `site/src/timeline.ts:42`; only remaining references are `timeline.test.ts`
(task 5's own tests). `MatchReplay` now uses `timedStepsForSide`, which fully supersedes
it.
What goes wrong: the north star (§7) lists unused code as a sign the product "looks
generated", and the repo rules say delete dead code — but the task's file list does not
include `timeline.test.ts`, and the brief forbids touching files the task does not name,
so removing the function in this task would have broken the brief. The implementer kept
it and flagged the follow-up in the report, which is the correct handling of the
contradiction.
Not blocking. Remove `stepsForSide` and migrate its tests in a task where
`timeline.test.ts` is in scope.

### 3. The tile-set interpretation call — reasonable as implemented, not a defect

The brief pulls in two directions: the Interfaces block says `serviceStates` returns
"one tile per customer check; inventory names ride along as a detail list", the ruling
says "a grid of customer-check tiles", while the "What already exists" note says "the
tile grid is one tile per name in [the inventory]". The implementer merged both: tiles =
inventory ∪ check names, with the inventory also rendered as the collapsible detail.
Judged against the plan text, this is the right reading:

- The interface itself requires `serviceStates(events, inventory, uptoTs?)` to take the
  inventory; a checks-only grid has no use for that parameter.
- The pinned `unknown` state and the step-1 fixture requirement ("marks the rest
  `observed` or `unknown`", "with no checks events it returns null/unknown") only have a
  source of names if inventory names are tiles: with no checks events, the only names in
  existence are the inventory's.
- The "one tile per name in the inventory" note is literally true of the implementation.
- The sentence it contradicts is built on a factual error: the note calls the inventory
  the "customer-check inventory", but in the real recordings the inventory is 38
  Kubernetes resource names, disjoint from the 10 customer checks. Under a
  checks-only reading the plan's own `serviceStates` signature and `unknown` state would
  be dead weight.

So: confirmed reasonable, no change required. Two non-blocking consequences worth
carrying to task 8's real-data pass:

- On the real m3 recording the map renders 48 tiles — 38 grey `unknown` inventory tiles
  plus the 10 colored checks — and the same 38 names appear twice on screen (grey tiles
  and the collapsible detail list). Faithful to the data, but visually noisy; the
  implementer flagged exactly this for the real-data pass.
- The report says "37 grey inventory tiles"; the actual inventory length is 38.
  Cosmetic error in a scratch report, no action.

### 4. Pull request size over the "normally under 400" line — not blocking, not the implementer's fault

The diff is 744 insertions. The north star says "normally under 400 changed lines,
never over 800"; CI's hard limit is 800 and this is under it. The scope (five new files
including 357 lines of tests, three modified) is exactly the plan's own task-6 file
list, so the size was decided when the plan was written. Noted for the record; no
action.

### 5. Verified-OK notes (no findings)

- `uptoTs` semantics: inclusive "at or before" in both `latestChecks` and
  `healthSummary`, matching the interface text and pinned by the boundary test
  (`11:20:46Z` lands on the 11:20:46 round).
- Scrub reset on match change (`setScrub(null)` in the `[id]` effect) — no stale index
  across matches; the `markers[scrub] !== undefined` guard covers the rest.
- Health excluded from markers matches the brief's parenthetical enumeration
  (break, steps batches, checks rounds with phase, verdict), and the integration test
  pins the "state at the marker, never past it" behavior for a health event that lands
  after a checks round.
- Colors match the brief: passed green, failed red, observed amber, unknown grey, dark
  palette; tile `title` carries name plus observed message with a state fallback.
- No new dependencies; `pnpm-lock.yaml` untouched; `recordings/` untouched;
  `docs/plans/m4.md` only ticks task 6's four steps.

### Verdict

REQUEST_CHANGES — one blocking finding: the five created files must end with a trailing
newline (finding 1). Everything else is confirmed sound; finding 2's dead code and
finding 3's task-8 presentation notes need no action in this task.

## Check


Checked branch `feat/site-services` at 66ea040 on top of main 92c501c, against the
review (task-6-review.md), the task brief, the plan text, the north star, the tree and
the recordings. No repository file was modified; the working tree is clean.

### Finding 1 — five created files lack the required trailing newline (BLOCKING)

Commands and output:

```sh
for f in site/src/ServiceMap.tsx site/src/Timeline.tsx site/src/Timeline.test.tsx \
         site/src/selectors.ts site/src/selectors.test.ts site/src/MatchReplay.tsx site/src/timeline.ts; do
  printf '%s: ' "$f"; tail -c1 "$f" | od -c | head -1
done
```

```text
site/src/ServiceMap.tsx: 0000000   }
site/src/Timeline.tsx:    0000000   }
site/src/Timeline.test.tsx: 0000000   ;
site/src/selectors.ts:    0000000   }
site/src/selectors.test.ts: 0000000   ;
site/src/MatchReplay.tsx: 0000000  \n
site/src/timeline.ts:     0000000  \n
```

`git diff 92c501c..66ea040 -- <file> | grep -c 'No newline at end of file'` returns 1
for each of the five created files and 0 for the two modified ones — the five diff
markers belong exactly to the five created files.

The brief's Environment facts state: "Every file you create or modify must end with a
trailing newline." All five created files violate it; the two modified files are fine,
as the review says.

Nothing catches it: `site/eslint.config.js` is `js.configs.recommended` +
`tseslint.configs.recommended` only — no `eol-last`, no prettier, no formatting rules;
`rg -ln 'site/' gates/checks/` returns nothing (gates: `no_home_paths`,
`recording_schema`, `recording_validation`, `strict_types`), so no gate covers site
files. The review's account of why the miss survives CI is accurate.

**CONFIRMED** — blocking stands: five files fail an explicit brief requirement and no
check detects it.

### Finding 2 — `stepsForSide` is dead production code (not blocking)

```sh
rg -n 'stepsForSide' site/src
```

References: the definition at `site/src/timeline.ts:42`, and `timeline.test.ts` lines
6, 109, 118, 119, 133, 134. `MatchReplay.tsx` imports and uses only
`timedStepsForSide` (lines 5, 107, 124). No other production caller exists.

The task's Files list (brief) creates `selectors.ts`, `ServiceMap.tsx`, `Timeline.tsx`,
`selectors.test.ts`, `Timeline.test.tsx` and modifies `MatchReplay.tsx`, `timeline.ts`,
`App.css`. `timeline.test.ts` is not in it, and the brief forbids touching files the
task does not name — deleting `stepsForSide` would break `timeline.test.ts`, which the
implementer could not edit. The implementer kept it and flagged the follow-up, which
matches the review's reading of the contradiction.

**CONFIRMED** — dead production code with tests in an out-of-scope file; the review's
"remove in a later task where `timeline.test.ts` is in scope" is the right handling.

### Finding 3 — the tile-set interpretation (not a defect)

Ground truth, read-only, on `recordings/m3/20261217T112039Z-real-proxy-wrong-port.jsonl`:

```text
inventory len: 38   (all Kubernetes resource names: ConfigMap/…, Deployment/…, …)
check names:   10   (add-to-cart, cart-persistence, catalog-api, checkout,
                     checkout-again, health, home, product-detail,
                     product-detail-second, view-cart)
overlap:       []   (disjoint)
```

All four m3 recordings carry the same 38-name inventory, so the review's correction of
the report's "37 grey inventory tiles" holds whichever m3 match is meant: the report
(task-6-report.md, lines 64 and 80) says 37; the true count is 38. Cosmetic, as the
review says.

The review's reasoning checks out against the tree and the plan:

- The interface pins `serviceStates(events, inventory, uptoTs?)` — a checks-only grid
  has no use for the `inventory` parameter (`selectors.ts:32-57` takes and uses it).
- The pinned `unknown` state and the "with no checks events it returns … unknown"
  fixture only have a source of names if inventory names are tiles; with no checks
  events, `checks === null` maps every name to `unknown` (`selectors.ts:47-48`) — and
  those names can only come from the inventory.
- The implementation is literally "one tile per name in the inventory" plus check names
  the inventory lacks (`selectors.ts:38-43`), so the plan's note is true of it.
- The note's phrase "customer-check inventory" is factually wrong against the
  recordings: the inventory is 38 Kubernetes resource names, disjoint from the 10
  customer checks. The review's claim that the contradicting sentence is built on that
  error is correct.
- The 48-tile / names-appear-twice consequence is arithmetic on verified data:
  38 + 10 disjoint names, inventory rendered as tiles and again as the collapsible
  detail. Flagging it for task 8's real-data pass is reasonable.

**CONFIRMED** — the review's judgment that the merged reading is right and the
"customer-check inventory" note is factually wrong against the recordings both hold.

### Finding 4 — PR size over the "normally under 400" line (not blocking)

```sh
git diff 92c501c..66ea040 --stat
# 9 files changed, 744 insertions(+), 15 deletions(-)
git diff 92c501c..66ea040 --numstat -- site/src/selectors.test.ts site/src/Timeline.test.tsx
# 232 + 125 = 357 test lines
```

North star line 265: "One purpose per pull request, normally under 400 changed lines
and never over 800, not counting lockfiles, recordings and review records." 744
insertions is over the "normally under 400" line and under the 800 CI limit; the 357
test lines and the file set match the plan's own task-6 Files list exactly, so the size
was set by the plan. The review's for-the-record framing is accurate.

**CONFIRMED** — the size claim is factually right and the "no action" call is sound.

### Finding 5 — verified-OK notes

Each claim re-checked against the tree:

- `uptoTs` inclusive: `selectors.ts:16` and `:68` skip only `event.ts > uptoTs`;
  boundary test `selectors.test.ts:45` — `latestChecks(rounds, "2026-12-17T11:20:46Z")`
  equals the round at 11:20:46. Holds.
- Scrub reset: `setScrub(null)` in the effect keyed `[id]`
  (`MatchReplay.tsx:64`, deps `[id]` at line 71); guard `markers[scrub] !== undefined`
  at line 92. Holds.
- Health excluded from markers: `markersOf` (`timeline.ts:77-98`) switches on break,
  steps, checks (label carries `phase` and round), verdict — no health case. The
  integration test `Timeline.test.tsx:217-219` pins that the 11:26:30 health event after
  a marker's ts is never read at that marker ("state at the marker, never past it").
  Holds.
- Colors: `.tile.passed` `#3fb950` green, `.tile.failed` `#f85149` red,
  `.tile.observed` `#d29922` amber, `.tile.unknown` `#8b949e` grey
  (`App.css:208-229`); tile `title` is `` `${tile.name} — ${checks.observed[tile.name] ?? tile.state}` ``
  (`ServiceMap.tsx:31`). Holds.
- `pnpm-lock.yaml`, `recordings/` untouched in the diff; `docs/plans/m4.md` diff is
  exactly the four step checkboxes of task 6 (`--stat`: 8 lines = 4+ / 4-). Re-ran
  `pnpm test` from `site/`: `Test Files 7 passed (7)`, `Tests 47 passed (47)`,
  exit 0 — matches the review's counts. Holds.

**CONFIRMED** — every claim in the verified-OK notes holds against the tree.

### Verdict

All five findings stand as the review wrote them: finding 1 is a real blocking miss
(five files, explicit brief requirement, nothing detects it); findings 2-4 are
confirmed non-defects with accurate facts; finding 5's notes all hold. The review's
REQUEST_CHANGES verdict is supported.

## Response

The checker confirmed all five findings. The blocking one is fixed; the rest are documented or carried.

- **Finding 1 (blocking — the five created files lacked trailing newlines):** fixed. Each of `ServiceMap.tsx`, `Timeline.tsx`, `Timeline.test.tsx`, `selectors.ts` and `selectors.test.ts` ended on `}` or `;` where the brief's Environment facts pinned a trailing newline, and nothing in lint or the gates catches it. All five now end with one; the modified files were checked and already had it. The site chain re-passed after the fix: 47 tests passed, `lint`/`typecheck`/`test`/`build`/`audit --audit-level high` all exit 0, `gates/run.py` exit 0.
- **Finding 2 (`stepsForSide` is dead production code):** not fixed, carried. Its only remaining callers are in `timeline.test.ts`, which is not in this task's file list — removing the function would break a test the task may not touch. The reviewer agreed the removal belongs to a later task; it is carried in the ledger to task 8, which deletes the function and its test block together.
- **Finding 3 (the tile set is the union of inventory names and check names):** no action — the review and the check both judged the interpretation correct against the plan text: the `inventory` parameter and the pinned `unknown` state only make sense under the merged reading, and the recordings' 38-name Kubernetes inventory is disjoint from the 10 check names, so the plan's "customer-check inventory" note is factually wrong about the recordings. The checker corrected one number from the report (38 inventory names, not 37). The resulting view — grey inventory tiles beside the coloured customer-check tiles — goes to task 8's milestone walkthrough as an observation, not a defect.
- **Finding 4 (744 changed lines against the under-400 preference):** not fixed, documented. 357 of them are the test files, the file set is exactly the plan's task-6 list, and the diff is under the 800-line CI cap; splitting it would mean cutting tests the plan mandates.
- **Finding 5 (verified-OK notes):** confirmed — the inclusive `uptoTs` boundary, the scrub reset on id change, the marker set, the four tile colours and the untouched lockfile and recordings were all re-verified by the checker.

Full chain after the fix: the site CI contract exits 0 at every step (47 tests passed); `gates/run.py` exit 0. The Python side was untouched by the fix.
