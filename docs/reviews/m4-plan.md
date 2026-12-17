# Review record: m4-plan

PR #80 — the milestone 4 plan (`docs/plans/m4.md`), reviewed 2026-12-17 through the
project review loop: a fresh reviewer subagent, then a fresh checker subagent. Their
reports are copied below without editing; the Response records what was fixed.

## Review

Reviewer: fresh review subagent, 2026-12-17. Read the north star, design sections 5, 12–16,
`.github/workflows/ci.yml`, `gates/policy.py`, `gates/checks/recording_schema.py`,
`gates/checks/no_home_paths.py`, `src/pager_duel/cli.py`, `src/pager_duel/recording.py`,
`.gitignore`, and the event shapes of all twelve committed recordings.
All recording facts below were verified by reading the files, not from memory.
Version pins from the npm registry could not be checked (this review may not use the network);
the plan states it resolved them on 2026-12-17 and anticipates TypeScript 7 config quirks itself.


### Blocking

**B1. "Five committed recordings" is wrong: the repo holds twelve, and one of them crashes the plan's own classification.**
Place: Review Focus item 4 (line 43); task 1's Classification paragraph (line 72) and
`test_summarize_recordings_walks_the_whole_recordings_directory` (lines 139–143); task 2's
tests that export `Path("recordings")` (lines 200–238); task 8 (lines 482, 487–491, 505–512).
Problem: `git ls-files recordings/` lists twelve `.jsonl` files: 1 in `m1/`, 6 in `m2/`
(`attempt-1-free` … `attempt-6-free`), 4 in `m3/`, and `recordings/probe-qwen4-breaker.jsonl`.
The plan counts five (milestone 1's win + milestone 3's four) and never mentions milestone 2's
six recordings or the probe. Worse, the probe file holds only a `schema` event and a `steps`
event — no `match` event — and the plan's rule says "a missing `match` event raises `ValueError`
naming the path (recordings are gate-validated, so this fails loudly)". That premise is false:
`gates/checks/recording_schema.py` requires only a schema first line and allowed event types;
the probe passes the gate today.
What goes wrong: `summarize_recordings` and `export` over the real `recordings/` directory raise
`ValueError` on the probe, so task 1's directory-walk test and every task 2 test that exports the
real directory fail before any assertion runs. Review Focus item 4 ("all five committed
recordings … summarize and export without error") is unsatisfiable as written. Task 8's step 1
expects "five `matches/*.json`" (actually twelve) and its milestone-doc text would commit a false
count to a public document — the north star's "claims more than it measured" failure mode.
The plan must decide how recordings without a `match` event are handled (skip them, or classify
them as something), and correct every count. The premise that the schema gate guarantees a
`match` event must go.

**B2. Task 2's index test asserts outcome counts that the real recordings do not produce.**
Place: `test_the_index_carries_every_recording_newest_first` (lines 208–214).
Problem: the test expects `won == 2`, `lost == 1`, `refused == 2` (five matches). Verified
classification of all twelve files under the plan's own rules:
won = 2 (`m1-first-match`, `m3/20261217T112039Z-real-proxy-wrong-port`),
lost = 2 (`m2/attempt-5-free` — verdict `won: false`; `m3/20261217T115940Z-real-proxy-wrong-port`
— verdict `won: false`),
refused = 7 (`m2/attempt-1,2,3,4,6-free` and `m3/20261217T123730Z-free`,
`m3/20261217T132619Z-free` — all with `validation.passed: false` and no verdict),
abandoned = 0, plus the probe crash from B1.
What goes wrong: the test cannot pass against `Path("recordings")` no matter how the code is
written; the implementer is forced to deviate from the plan in task 2's first TDD step. Fix the
counts (or pin the test to a fixture directory) together with B1.

**B3. Task 1's grid test is unsatisfiable as sketched.**
Place: `test_grid_counts_every_outcome` (lines 131–136).
Problem: the test asserts `cells[("m1", "m2")]` aggregates four summaries, and the comment says
two of them are "the won and refused summaries above" — but those come from the real recordings
and carry model pairs `(scripted, claude-sonnet-5-5)` and `(claude-sonnet-5-5, qwen4-35b)`
(verified from the `match` events). Only the synthetic abandoned (and lost, derived from it)
summaries would land in the `("m1", "m2")` cell.
What goes wrong: the sketched test fails even against a correct `grid()`; the plan's step 1
("write the failing tests" with this sketch) cannot produce a test that goes green after step 3.
Rewrite the sketch with four synthetic `MatchSummary` values sharing one model pair, or assert on
the real pairs.

**B4. Task 3 never sets the `packageManager` field the protected CI job needs to pick pnpm.**
Place: task 3 step 1–2 (lines 284–307); header "Node 24, pnpm 12" (line 9); Global Constraints'
CI contract (line 18).
Problem: the protected site job uses `pnpm/action-setup@v6.1.1` with
`package_json_file: site/package.json` and no `version` input (ci.yml lines 121–128).
pnpm/action-setup requires the `packageManager` field in that package.json (or a `version`
input) and fails when neither is present — and neither `pnpm create vite` nor any step in the
plan writes it. The header pins "pnpm 12" but no task says to put an exact `pnpm@12.x.y` into
`site/package.json`. (I could not re-verify the action's source offline; the requirement has
been stable across pnpm/action-setup v4–v6.)
What goes wrong: task 3's PR turns the site job on for the first time, and the job dies at the
setup step — in a workflow the plan itself declares protected and unchangeable. Add the
`packageManager` field (with the exact version) to task 3's steps, since the plan's own standard
is "the scaffold must satisfy [the CI contract], not change it".

### Non-blocking

**N1. The `valid_breaks` formula contradicts its own test.**
Place: task 1 Classification (line 72) vs `test_grid_counts_every_outcome` (line 136).
Problem: the text says "`won + lost + abandoned` minus refused, i.e. every non-refused summary".
Taken literally the formula gives attempts − 2×refused; the "i.e." clause and the test
(`valid_breaks: 3` for 4 summaries with 1 refused) both mean attempts − refused.
What goes wrong: an implementer following the formula text instead of the test emits a different
number into `results.json`. Non-blocking because the test pins the right value; fix the wording
to "every non-refused summary (attempts − refused)".

**N2. Design section 16's defense numbers and "too small to call" have no task and no ruling.**
Place: Global Constraints line 24 vs design section 16 and north star section 6.
Problem: the constraint claims "Results reporting per design section 16", but the plan delivers
only the attack side (attempts, valid breaks, win rate with Wilson bounds). The defense metric
("of the outages a model faced, how many it fixed") and "say when a difference is too small to
call" appear in no task. The grid counts do carry both (a cell's `lost` is the on-call's fixes;
overlapping bounds say too-small-to-call), and the write-up is milestone 5's.
What goes wrong: as written the plan claims coverage it does not build. Non-blocking if the plan
adds one ruling line: defense percentages and the too-small-to-call statement land in milestone
5's write-up, with the counts here keeping them possible — otherwise add a defense view.

### Nits

**T1. Task 8 step 3 misdescribes `gates/run.py`** (line 503): run.py executes only
`gates/checks/*.py`; the policy check that requires the Verdict line is the separate "Project
rules" CI step (`gates/policy.py`), not part of run.py. `recording_schema` is in run.py, as
claimed. Both run in CI either way; the sentence is just wrong.

**T2. Task 8 step 2's server command blocks** (lines 496–499): `timeout 60 uv run python -m
http.server …` runs in the foreground for 60 s, so the `curl` checks that follow cannot run in
the same sequence. Say "start it in the background" (AGENTS.md's pattern) or run the curls from
a second shell. Binding 127.0.0.1 and the timeout are right.

**T3. The hash-routing ruling overstates `file://`** (line 31): hash routes work from `file://`,
but task 4's `fetch`-based data layer does not — browsers block `fetch` of `file://` URLs. The
"any static host" claim holds; drop or qualify the `file://` mention so nobody verifies the
site that way and calls it broken.

**T4. Task 5's step rendering assumes cache token counts that most recordings lack** (line 409):
verified token keys are `input`/`output` everywhere, plus `cache_creation`/`cache_read` only in
the four `m3/` (hosted) recordings. `types.ts` should mark the cache fields optional and render
"—" when absent; the plan's `Step` interface lists `tokens` without saying so.

### What was checked and found correct

- Event shapes the plan consumes all match the committed recordings: `match` carries `ts`,
  `break`, `requested_breaker_model`, `requested_oncall_model`; `break.validation.passed` is a
  bool; `verdict` carries `won` and `why`; `steps` carries `side` ∈ {`breaker`, `oncall`} and
  step fields `index`, `model`, `latency_s`, `text`, `tokens`, `tools`; `checks.result` is
  `{passed: list, failed: list, observed: dict}` — exactly task 6's selector shapes; `match.inventory`
  is a list of strings. Task 1's WON/REFUSED fixtures name real files with the asserted outcomes
  and model names. Task 8's `Recording:`/`Verdict:` lines satisfy `policy.check_milestones` and
  `recording_schema.check_milestones`, and the quoted `why` text matches the recording byte for byte.
- CLI wiring matches the repo: `_COMMANDS` dict, nested subparsers with `dest` + `required=True`
  (the cluster pattern task 2 mirrors), `read_events` exists and returns `list[Event]`, and
  `tests/test_cli.py` does call `cli.main([...])` with `capsys`, as task 1 assumes.
- CI contract details in the plan are accurate: Node 24, frozen lockfile, the six pnpm commands,
  `--audit-level high`, 8-minute timeout, and the changes-job trigger ("runs when
  `site/package.json` exists and `site/` is touched") match ci.yml.
- `.gitignore` has the `# Website` section task 2 extends; `site/dist/` and `node_modules/` are
  already ignored; `gates/policy.py` excludes `**/pnpm-lock.yaml` from PR size, so task 3's
  committed lockfile cannot blow the 800-line cap; `.gitignore` is not protected.
- Wilson formula and its endpoint behaviour (clamp to [0, 1], `(0.0, 1.0)` at n=0) are the
  standard interval; z is the 95% value. Global constraints do not contradict AGENTS.md,
  CLAUDE.md or the gates (credit trailer, review records, protected files, recordings read-only,
  no hosted calls in tests).
- Scope split is right: pilot, final run, write-up and README are milestone 5's, and the plan
  says so; the `pager-duel results` pull-in is a stated ruling with a stated cost.

REQUEST CHANGES — 4 blocking, 2 non-blocking, 4 nits.

## Check

Checker: fresh check subagent, 2026-12-17. Each finding below was tested against the repo
(`git ls-files recordings/`, per-event reads of all twelve recordings, `gates/run.py`,
`gates/policy.py`, `gates/checks/recording_schema.py`, `.github/workflows/ci.yml`,
`docs/design.md` section 16, `docs/north-star.md` section 6, `docs/plans/m4.md`) and, where
possible, run. No findings of my own; each entry is one of the reviewer's, in the reviewer's order.


### B1. "Five committed recordings" is wrong; the probe crashes the plan's classification.

Checked the place. `git ls-files recordings/` lists twelve `.jsonl` files: 1 in `m1/`, 6 in `m2/`
(`attempt-1-free` … `attempt-6-free`), 4 in `m3/`, plus `recordings/probe-qwen4-breaker.jsonl`.
The probe's event types are exactly `["schema", "steps"]` — no `match` event, so the plan's
classification rule (m4.md line 72: "a missing `match` event raises `ValueError` naming the path")
would raise on it, and `summarize_recordings`/`export` over `Path("recordings")` (the plan's
task 1 walk test, every task 2 test, task 8's export) hit that before any assertion.
The plan's premise that the gate guarantees a `match` event is false: I ran
`uv run python gates/checks/recording_schema.py` and it exits 0 — the gate requires only a schema
first line, allowed event types, well-formed break diffs and recomputable verdicts
(`gates/checks/recording_schema.py`, `_jsonl_problems`/`check_recording`); nothing there looks
for a `match` event. The counts are wrong wherever the plan states them: Review Focus item 4
(line 43, "All five committed recordings"), task 8's Interfaces (line 482), step 1's expected
"five `matches/*.json`" (line 491) and step 4's milestone-doc text (line 509).

CONFIRMED — `git ls-files recordings/` shows 12 files; the probe holds only `schema` and `steps`
events; `gates/checks/recording_schema.py` exits 0 on the repo as committed.

### B2. Task 2's index test asserts outcome counts the real recordings do not produce.

Classified all twelve files under the plan's own rules (verdict present → won/lost by its `won`;
else `break.validation.passed == false` → refused; else abandoned), reading every `verdict` and
`break` event: won = 2 (`m1/m1-first-match`, `m3/20261217T112039Z-real-proxy-wrong-port`),
lost = 2 (`m2/attempt-5-free` with `won: false`, `m3/20261217T115940Z-real-proxy-wrong-port`
with `won: false`), refused = 7 (`m2/attempt-1,2,3,4,6-free` and `m3/20261217T123730Z-free`,
`m3/20261217T132619Z-free`, all `validation.passed: false` with no verdict), abandoned = 0.
The test at m4.md lines 208–214 expects `won == 2 and lost == 1 and refused == 2`; two of the
three asserted counts are wrong against the real directory, and the export crashes on the probe
(B1) before the counts are even read. The reviewer's per-file classification matches mine exactly.

CONFIRMED — verified classification of the twelve recordings: won 2, lost 2, refused 7,
abandoned 0, plus the probe crash; the test's `lost == 1` and `refused == 2` cannot hold.

### B3. Task 1's grid test is unsatisfiable as sketched.

The sketch (m4.md lines 131–136) feeds `cells[("m1", "m2")]` four summaries: the WON/REFUSED
constants' summaries and a synthetic abandoned one (plus a lost derived from it). Read the `match`
events of the two real files the sketch names: `m3/20261217T112039Z-real-proxy-wrong-port` has
`requested_breaker_model: "scripted"`, `requested_oncall_model: "claude-sonnet-5-5"`;
`m3/20261217T123730Z-free` has `("claude-sonnet-5-5", "qwen4-35b")`. Only the synthetic
abandoned (and its lost variant) carry the pair `("m1", "m2")` from the plan's own fixture, so
the `("m1", "m2")` cell can hold at most 2 of the 4 summaries — never
`{"attempts": 4, "valid_breaks": 3, "won": 1, "lost": 1, "refused": 1, "abandoned": 1}`.
(Also visible in the sketch: `won_s` and `refused_s` are never defined by any test above them.)

CONFIRMED — the WON recording's model pair is `(scripted, claude-sonnet-5-5)` and the REFUSED
recording's is `(claude-sonnet-5-5, qwen4-35b)`, read from their `match` events.

### B4. Task 3 never sets the `packageManager` field the protected CI job needs.

Read `.github/workflows/ci.yml` lines 121–123: the site job uses `pnpm/action-setup@… # v6.1.1`
with `package_json_file: site/package.json` and no `version` input — exactly as the finding cites.
`pnpm/action-setup` reads the version from the `version` input or the `packageManager` field of
the given package.json, and fails when neither exists; this behaviour is documented and stable
across v4–v6 (the action's source could not be re-fetched here — no network — but the ci.yml side
of the premise is verified verbatim). Task 3's steps (m4.md lines 284–307) pin versions by
editing dependency ranges and scripts; `rg -i packagemanager docs/plans/m4.md` finds nothing, and
`pnpm create vite` does not write a `packageManager` field. The header pins "pnpm 12" (line 9)
but no step puts an exact `pnpm@12.x.y` into `site/package.json`, and the workflow is protected
by the plan's own constraint (line 18: "The scaffold must satisfy it, not change it"), so the
site job's setup step would have no version to resolve.

CONFIRMED — ci.yml lines 121–123 carry no `version` input, and the plan never mentions
`packageManager` anywhere; the field is the only remaining version source.

### N1. The `valid_breaks` formula contradicts its own test.

m4.md line 72: "approximated as `won + lost + abandoned` minus refused, i.e. every non-refused
summary". Taken as arithmetic, `won + lost + abandoned` is already every non-refused summary, so
subtracting refused again yields attempts − 2×refused. The "i.e." clause and the test (line 136:
4 summaries, 1 refused, `valid_breaks: 3`) both mean attempts − refused = 3. The two readings
disagree by exactly the refused count, so an implementer following the formula text emits a
different number than the test pins.

CONFIRMED — line 72's literal formula gives 2 where line 136 asserts 3 for the same inputs.

### N2. Design section 16's defense numbers and "too small to call" have no task and no ruling.

Design section 16 (docs/design.md lines 557–564) requires both sides: "Attack: of a model's
attempts… Defense: of the outages it faced, how many it fixed" and "differences too small to call
are said to be too small to call" (north star line 166 repeats it). `rg -i "too small|defense|fixed"
docs/plans/m4.md` matches only the unrelated CI-contract line; the plan delivers only the attack
side (attempts, valid_breaks, win_rate with Wilson bounds in `results.json`), and no task or
ruling says where the defense percentages and the too-small-to-call statement land. The plan does
carry outcome counts per (breaker, on-call) pair — from which a defense reading exists — and does
defer the pilot/final split to milestone 5 (line 24), but it does not defer the defense view or
the too-small-to-call statement, while line 24 opens with "Results reporting per design section 16".

CONFIRMED — design section 16 lines 560 and 562 have no counterpart in any task of m4.md.

### T1. Task 8 step 3 misdescribes `gates/run.py`.

`gates/run.py` line 17 globs only `gates/checks/*.py` — the checks there are `no_home_paths`,
`recording_schema`, `recording_validation`, `strict_types`. The Verdict-line requirement lives in
`gates/policy.py` line 115 ("needs a line `Verdict: <what the referee decided>`"), a separate
file run by the "Project rules" CI steps (ci.yml lines 58–68), not by run.py. The plan's line 503
says run.py "includes `recording_schema` resolving every milestone `Recording:` line and `policy`
requiring the Verdict line": the recording_schema half is right (`check_milestones` resolves
`Recording:` lines), the policy half is wrong.

CONFIRMED — `gates/run.py` line 17 iterates `gates/checks/*.py`; `policy.py` is outside that
directory and enforces the Verdict line at its line 115.

### T2. Task 8 step 2's server command blocks the curl checks.

m4.md lines 495–499 run `timeout 60 uv run python -m http.server …` as a foreground command and
then "Then: `curl …`". `timeout` runs its child in the foreground and blocks for the full 60 s,
so the curls execute only after the server has been killed by its own timeout. The finding's
correction (start it in the background per AGENTS.md, or a second shell) is the standard fix;
binding 127.0.0.1 and the timeout itself are unobjectionable.

CONFIRMED — `timeout 60 <foreground command>` cannot leave a running server for the next command
in the same sequence.

### T3. The hash-routing ruling overstates `file://`.

m4.md line 31: "hash routes like `#/match/<id>` work from any host, including `file://`". The
routing claim is true — hash fragments need no server rewrite — but the site's data layer
(task 4, `fetch` of the exported JSON) does not work from `file://`: browsers reject `fetch` of
`file://` URLs (Chrome throws a TypeError on a non-http(s) scheme; Firefox a NetworkError). An
implementer or reviewer who opens `site/dist/index.html` from disk sees every page's fetch fail
and could conclude the static-files claim is broken, when the limitation is the fetch, not the
router.

CONFIRMED — browsers block `fetch` of `file://` URLs; the ruling's `file://` mention is true of
hash routes but false of the site as specced.

### T4. Task 5's step rendering assumes cache token counts most recordings lack.

Collected every step's `tokens` keys across all twelve recordings: `input`/`output` appear in
all; `cache_creation`/`cache_read` appear only in the four `m3/` recordings — and not even in
every step there (in `m3/20261217T112039Z-real-proxy-wrong-port`, the first step of the breaker
side has only `['input', 'output']`). The plan's `Step` interface (line 395) lists `tokens` with
no optional fields, and line 409 says each step renders "input/output/cache token counts" with no
absent-value handling, so the rendered type and the real data disagree.

CONFIRMED — token-key scan: cache keys exist only in the four m3 recordings, and are missing per
step even inside them.

### Counts

10 findings tested: 10 CONFIRMED, 0 REJECTED.

## Response

The checker confirmed all ten findings; all ten are fixed in `docs/plans/m4.md`. This PR is documentation only — one plan file, no code behavior — so no test-failed-first applies; each fix was verified by re-reading the changed section against the checker's evidence, and the full chain and gates ran before pushing.

- **B1 (five recordings claimed; probe crashes the classification):** fixed in six places. Review Focus item 4 now names twelve recordings (eleven matches plus the probe). Task 1's classification paragraph states the decided rule: a file with no `match` event is not a match — `recordings/probe-qwen4-breaker.jsonl` proves the schema gate does not require one — `summarize_recording` raises `ValueError` for it and `summarize_recordings` skips it. The directory-walk test asserts eleven matches with the probe absent; task 2's export test pins eleven `matches/*.json` and the index test pins no probe in the index; task 8's Interfaces, step 1 expectation, step 2 curl text and step 4 milestone text all carry the corrected counts (eleven matches: milestone 1's one win, milestone 2's six attempts — one lost, five refused — and milestone 3's four — one won, one lost, two refused).
- **B2 (index test asserted counts the recordings do not produce):** the test is replaced by `test_the_index_carries_every_match_newest_first`, asserting eleven ids, no probe, a valid outcome set and descending `ts` — and deliberately asserting no per-outcome counts, which change as matches are added. The exact classification counts stay pinned by task 1's synthetic tests.
- **B3 (grid test unsatisfiable as sketched):** rewritten to build four synthetic `MatchSummary` instances sharing one model pair, independent of the real recordings' model pairs; the sketch no longer references undefined names.
- **B4 (`packageManager` missing):** task 3 step 1 now sets `"packageManager": "pnpm@<exact version>"` in `site/package.json` — `pnpm@12.18.0` as of this writing, taken from `pnpm --version` — because the protected site job's `pnpm/action-setup` carries no `version` input and the workflow may not change.
- **N1 (`valid_breaks` formula contradicted its test):** reworded to "every non-refused summary (attempts − refused)", matching the test.
- **N2 (defense numbers and too-small-to-call had no task or ruling):** a ruling is added — both land in milestone 5's write-up; the grid's counts keep them derivable (an on-call model's defense rate reads off `won`/`lost` across its rows; overlapping Wilson intervals show a too-small difference), and milestone 4 ships the per-row on-call win rate. The Global Constraints line now points at the rulings.
- **T1 (task 8 misdescribed the gates):** step 3 now says `gates/run.py` runs `gates/checks/*.py` (including `recording_schema`'s milestone resolution) and the Verdict-line requirement is `gates/policy.py`, run locally as `gates/policy.py pr --base origin/main --number <this PR's number>`.
- **T2 (foreground server blocked the curls):** step 2 starts the server in the background under `timeout 120 … &`, runs the three curl checks, then kills it — the timeout is a backstop, and no server is left running.
- **T3 (`file://` overstated):** the hash-routing ruling now says the site must be served over http(s) — GitHub Pages, `vite preview`, any static server — because browsers block `fetch` of `file://` URLs.
- **T4 (cache token counts assumed everywhere):** task 4's `Step` type marks `cache_read`/`cache_creation` optional beside required `input`/`output`, and task 5's step rendering shows `—` when the cache counts are absent.

One clarification came out of the same evidence and is folded into the fixes: the verdict's `won` is the on-call model's result (referee.py: "The on-call's result and why"), so task 1's classification paragraph says so and the results table's rate column is labelled "On-call win rate (95% CI)".
