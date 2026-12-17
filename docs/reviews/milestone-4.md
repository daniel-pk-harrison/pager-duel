# Review record: milestone-4

Task 8 of docs/plans/m4.md — the milestone: real export, real build, docs/milestones/4.md.
Branch feat/milestone-4, commits 2b6e99b..ff70019 on main 2b17343.
Review and check ran as fresh subagents, one after the other; the response is the controller's.

## Review


Reviewed against the task brief (plan Task 8 verbatim + the controller's carried
decisions) and docs/north-star.md. Every claim in the implementer's report was
treated as unverified and re-checked where possible; all checks below were run
by me, read-only, on 2026-12-17.

### What I checked

**Commits and scope.** `git log 2b17343..HEAD` shows exactly the two claimed
commits (`2b6e99b` refactor(site): remove the unused stepsForSide helper;
`ff70019` feat(milestone): ...). Both end with `Assisted-by: Qwen4-35B-A3B`.
The diff touches only `docs/milestones/4.md`, `docs/plans/m4.md`,
`site/src/timeline.ts` and `site/src/timeline.test.ts` (46/46 lines, far under
400). No `site/dist/`, `site/public/data/` or `recordings/` paths appear in the
diff. Working tree clean at the end.

**Carried decision 1 (dead-code removal).** `rg -n "stepsForSide" site/`
returns nothing. Site chain re-run: `pnpm lint` and `pnpm typecheck` clean,
`pnpm test` — Test Files 9 passed, Tests 54 passed. Matches the report.

**Step 2 (curl checks), independently re-run.** I started
`timeout 120 uv run python -m http.server 8123 --bind 127.0.0.1 --directory
site/dist`, polled until it answered, and got: (1) the app HTML with the built
`index-puW2c9lF.js` asset; (2) `index.json` with `matches: 11`, first entry
`20261217T132619Z-free` outcome `refused`; (3) `results.json` status `200`.
Killed the server; confirmed port 8123 free afterwards. Nothing left running.

**Step 3 (gates and tests), re-run.** `uv run python gates/run.py` — all four
gates (`no_home_paths`, `recording_schema`, `recording_validation`,
`strict_types`) exit 0, so the new milestone's `Recording:` line resolves.
`uv run pytest --ignore=tests/cluster -q` — 516 passed, 9 skipped in 47s,
exactly the report's numbers. The policy check needing a PR number was left to
the controller as the brief directs.

**Step 4 (milestone doc).** `docs/milestones/4.md` has the mandated H1, the
four plan bullets, the carried-decision-2 sentence, and the two mandated lines
verbatim. I verified the claims behind it against the recordings:

- `uv run pager-duel results` lists 11 matches (the probe is absent, as it has
  no `match` event): m1 one won; m2 six attempts (attempt-5 lost, five
  refused); m3 four (sonnet won, opus lost, two refused) — matching the doc's
  counts exactly, with counts and Wilson intervals and "—" for undecided rows.
- The `Verdict:` line is verbatim the `why` of the actual verdict event in
  `recordings/m3/20261217T112039Z-real-proxy-wrong-port.jsonl` (`"won": true`,
  `hold: true`, `restart_ok: true`, no regressions).
- The grey/coloured tile sentence is factually right: the match event's
  `inventory` has 38 entries, and each `checks` event carries 10 customer
  checks (6 failed + 4 passed in the first round).

**Mechanics.** Plan steps 1–4 ticked, step 5 unticked (the controller's
action, per the review instructions). All four changed files end with a
trailing newline (`od -c`), including the newline added to `docs/plans/m4.md`,
which lacked one before — a correct fix inside a file the task edits.

### Findings

None. The report's two self-declared concerns were checked and are not gaps:
the policy check is reserved for the controller by the brief, and the three
curl checks are exactly what plan Step 2 requires — the doc's wording
("the app HTML, the eleven-match index and the results JSON were all fetched")
states precisely what was verified, without overclaiming a browser-level
replay.

Verdict: APPROVE

## Check


Each claim of the review was tested independently, read-only, on 2026-12-17.
No new findings; only verdicts on the review's claims.

### 1. Commits and scope

**Claim:** exactly two commits (`2b6e99b`, `ff70019`), both ending with
`Assisted-by: Qwen4-35B-A3B`; diff touches only `docs/milestones/4.md`,
`docs/plans/m4.md`, `site/src/timeline.ts`, `site/src/timeline.test.ts`
(46/46 lines); no `site/dist/`, `site/public/data/` or `recordings/` paths in
the diff; working tree clean.

```
$ git log 2b17343..HEAD --format='%h %s'
ff70019 feat(milestone): milestone 4, the website replays real recordings
2b6e99b refactor(site): remove the unused stepsForSide helper
$ git log 2b17343..HEAD --format='%B' | grep -c 'Assisted-by: Qwen4-35B-A3B'
2
$ git log -1 ff70019 --format='%B' | grep -v '^$' | tail -1
Assisted-by: Qwen4-35B-A3B
$ git diff --name-only 2b17343..HEAD
docs/milestones/4.md
docs/plans/m4.md
site/src/timeline.test.ts
site/src/timeline.ts
$ git diff --stat 2b17343..HEAD | tail -1
 4 files changed, 46 insertions(+), 46 deletions(-)
$ git status --short   (empty)
```

**CONFIRMED** — two commits, trailer is the last body line of each, four files,
46/46, no generated or recording paths, tree clean.

### 2. Carried decision 1 (dead-code removal)

**Claim:** `rg -n "stepsForSide" site/` returns nothing; `pnpm lint` and
`pnpm typecheck` clean; `pnpm test` — 9 files, 54 tests passed.

```
$ rg -n "stepsForSide" site/ -g '!node_modules'   -> exit 1, no matches
$ pnpm lint      -> $ eslint .            (no errors)
$ pnpm typecheck -> $ tsc -b              (no errors)
$ pnpm test
 Test Files  9 passed (9)
      Tests  54 passed (54)
```

**CONFIRMED** — no references remain (note `timedStepsForSide` does not contain
the lowercase substring `stepsForSide`), site chain green with the review's
exact numbers.

### 3. Step 2 (curl checks), re-run

**Claim:** serving `site/dist` on 8123 gives (1) app HTML with the built
`index-puW2c9lF.js` asset, (2) `index.json` with `matches: 11`, first entry
`20261217T132619Z-free` outcome `refused`, (3) `results.json` status 200;
server killed and port free afterwards.

```
$ timeout 60 uv run python -m http.server 8123 --bind 127.0.0.1 --directory site/dist &
--- curl 1 ---   index-puW2c9lF.js
--- curl 2 ---   matches: 11 / first: 20261217T132619Z-free refused
--- curl 3 ---   200
$ kill; curl --max-time 2 ... -> "port 8123 free"
```

**CONFIRMED** — reproduced exactly; no server left running.

### 4. Step 3 (gates and tests), re-run

**Claim:** `gates/run.py` — all four gates (`no_home_paths`,
`recording_schema`, `recording_validation`, `strict_types`) exit 0, so the new
milestone's `Recording:` line resolves; pytest — 516 passed, 9 skipped.
Policy check needing a PR number left to the controller per the brief.

```
$ uv run python gates/run.py
gate: no_home_paths
gate: recording_schema
gate: recording_validation
gate: strict_types
gates exit: 0
$ uv run pytest --ignore=tests/cluster -q
516 passed, 9 skipped in 47.19s
```

The brief (Environment facts) confirms the policy check "needs the PR number,
which does not exist yet: the controller runs it after PR creation."

**CONFIRMED** — gates exit 0 with all four listed, pytest matches the review's
numbers, policy reservation matches the brief.

### 5. Step 4 (milestone doc) and its underlying claims

**Claim A:** `docs/milestones/4.md` has the mandated H1, the four plan bullets,
the carried-decision-2 sentence, and the two mandated lines verbatim.

Read `docs/milestones/4.md`: H1 `# Milestone 4: The website` (line 1), four
bullets (lines 10–37), the grey/coloured-tiles sentence (lines 24–26), and
lines 39–40 exactly:

```
Recording: recordings/m3/20261217T112039Z-real-proxy-wrong-port.jsonl
Verdict: won: hold passed, fix survived restart, no regressions
```

**CONFIRMED**.

**Claim B:** `pager-duel results` lists 11 matches (probe absent); m1 one won;
m2 six attempts (attempt-5 lost, five refused); m3 four (sonnet won, opus lost,
two refused); grid with counts, Wilson intervals and "—" for undecided rows.

```
$ uv run pager-duel results
matches: 11 rows — m1-first-match won; attempt-1..4, attempt-6 refused,
attempt-5 lost; 20261217T112039Z won (sonnet), 20261217T115940Z lost (opus),
123730Z and 132619Z refused.
grid: ... qwen4-35b/qwen4-35b 6 1 0 1 5 0  0/1 (0%) [0%, 79%]
      scripted/claude-sonnet-5-5 1 1 1 0 0 0  1/1 (100%) [21%, 100%]
      claude-sonnet-5-5/qwen4-35b 2 0 0 0 2 0  —   (undecided row shows —)
```

**CONFIRMED** — counts and outcomes match the doc and the review exactly.

**Claim C:** the `Verdict:` line is verbatim the `why` of the actual verdict
event (`won: true`, `hold: true`, `restart_ok: true`, no regressions).

```
$ (jsonl inspect of the won M3 recording)
verdict event: {"inputs": {"hold": true, "regressions": [], ...,
"restart_ok": true}, "why": "won: hold passed, fix survived restart,
no regressions", "won": true}
```

The `why` string is byte-identical to the doc's `Verdict:` line (line 40).
`hold` and `restart_ok` sit under `inputs`, `regressions` is empty — the
review's substance holds.

**CONFIRMED**.

**Claim D:** the match event's `inventory` has 38 entries, and each `checks`
event carries 10 customer checks (6 failed + 4 passed in the first round).

```
inventory len: 38
checks events: 60, per-event counts: {10}
first checks event (round 1): failed: 6, passed: 4
  passed: ['home', 'add-to-cart', 'checkout-again', 'health']
```

**CONFIRMED**.

### 6. Mechanics

**Claim:** plan steps 1–4 ticked, step 5 unticked; all four changed files end
with a trailing newline, including the newline added to `docs/plans/m4.md`,
which lacked one before.

```
$ awk '/### Task 8/,0' docs/plans/m4.md | grep '^\- \['
- [x] Step 1 ... - [x] Step 2 ... - [x] Step 3 ... - [x] Step 4 ...
- [ ] **Step 5: Commit and open the milestone PR**
$ tail -c 1 of each of the four files -> \n
$ git show 2b17343:docs/plans/m4.md | tail -c 1 | od -An -c   -> "   ."  (no newline before)
```

**CONFIRMED** — checkbox states and newline claims both hold; the pre-change
plan file indeed ended without a newline.

### Findings

None added. Every claim of the review reproduced.

Verdict: APPROVE stands — all review claims CONFIRMED, none rejected.

## Response

Review: APPROVE with zero findings. Check: every review claim CONFIRMED, none rejected; the working tree stayed clean and no server was left running.

With no confirmed findings there are no code fixes and no test-first obligations. The implementer's three concerns, addressed:

1. `gates/policy.py pr` (the Verdict-line requirement) needs the PR number, so the controller runs it after PR creation and before merge. The mandated lines themselves were verified by the checker against the real verdict event in the recording (`won: true`, `hold: true`, `restart_ok: true`, no regressions).
2. The plan's Step 2 defines exactly three curl checks; all three ran and passed, and the served HTML references the same hashed assets the build produced. Browser-level visual verification is beyond this task's definition; the replay page's rendering is covered by the component tests (54 site tests passing).
3. Trailing newlines in pre-existing committed docs (e.g. `docs/milestones/3.md`) are out of scope; the newline rule applied to the files this task changes.

Controller ruling: the Step 5 checkbox in `docs/plans/m4.md` is ticked in the record commit. Opening the pull request is the controller's action, not the implementer's, and by merge time the checkbox is true.
