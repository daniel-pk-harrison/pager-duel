# Review record: m5-plan

The review loop for the milestone 5 plan, run on branch docs/m5-plan
(commits 7da839f and a50b911, against main at 75a7c44). The reviewer got the plan package
and the north star; the checker reproduced every finding against the code; the response
maps each confirmed finding to its fix in the plan rewrite.

## Review


Reviewed as a document against `docs/north-star.md` (sections 3, 6, 9, 11) and
`docs/design.md` (sections 13, 14, 16, 19), with the plan's factual claims about
the existing code verified against the repo.

### What was checked and found true

- **Plan-file keys.** `parse_run_plan` (`src/pager_duel/ledger.py:326-365`) requires
  exactly the eight keys the plan names: `breaks`, `breaker_models`, `oncall_models`,
  `cap_usd`, `shop`, `cluster`, `recordings_dir`, `seen`. No defaults; every key
  required. The plan's task 2 plan file carries all eight. True.
- **Free-break cycling.** `_run_entries` (`src/pager_duel/cli.py:780-792`) labels free
  entries `free-<j>` and assigns `breaker_specs[free_count % len(breaker_specs)]`.
  For 20 entries over 3 models that is 7/7/6, matching the plan's ruling; 20 breaks
  x 3 on-call = 60 matches and the four-model variant's 80 are consistent. The
  cycling formula itself is as claimed (but see finding 1 — a 20-`free` plan file
  never reaches it).
- **Hosted refusal without `--hosted`.** `src/pager_duel/cli.py:761-766` raises a
  `SystemExit` naming the flag before any cluster exists, so task 3 step 2's
  refuse-to-prove-the-parse trick is real (for a plan the grid accepts — see
  finding 1).
- **Budget figures.** `.runs/budget.db` (read-only) holds 18 spend rows totalling
  $0.4554 (opus $0.3057, sonnet $0.1497), so "$0.46 spent, $399.54 remaining of
  the joint $400 cap" is right to the cent. `BudgetLedger` compares the global
  committed spend against the plan's `cap_usd` minus the safety margin
  (`src/pager_duel/ledger.py:34-76`), so the ruling that `cap_usd: 400` enforces
  the joint cap across pilot and final is true.
- **Results grouping groundwork.** `summarize_recordings` walks
  `recordings/` recursively and skips files with no `match` event, so the probe
  (`recordings/probe-qwen4-breaker.jsonl`) is skipped and the parent-directory
  grouping idea composes with the existing walk. `grid`, `wilson`, `render_tables`
  and the "—" ruling for undecided pairs all exist as described
  (`src/pager_duel/results.py:97-168`). `loadResults` and `formatRate` exist
  (`site/src/data.ts:26`, `site/src/format.ts:14`). `ResultsFile` has a `version`
  field (`site/src/types.ts:42-44`); `site.py` writes version 1
  (`src/pager_duel/site.py:87`). All files task 1 lists exist. The "twelve
  committed recordings" count is right (1 + 6 + 4 + 1 probe).
- **Milestone file shape.** `gates/checks/recording_schema.py` requires each
  `docs/milestones/*.md` `Recording:` line to resolve to a non-empty recording
  holding a verdict event; `Verdict:` lines follow the shape of
  `docs/milestones/3.md:66-67`. Task 7 step 3's plan matches, with the caveat in
  finding 2.
- **Owner-only runs.** No task starts the pilot or the final run. Task 2 is the
  small-scale check north star section 9 asks for, local models only, zero spend.
  Tasks 3 and 4 prove their plan files parse by running them *without*
  `--hosted` and requiring the refusal. The parked-issue content (exact command,
  duration, cost, the after-the-run flow) matches north star section 9's
  requirements.
- **Blocked tasks.** Tasks 4-7 are honestly marked blocked on the owner's runs or
  on their predecessors; task dependencies (3 needs 1 and 2) are stated.
- **Spec coverage.** North star section 6's committed final-run spec between the
  runs (task 4), apart publication of pilot vs final (task 1 grouping + task 5
  separate sections), counts + Wilson + too-small-to-call, losses/refusals/
  abandoned published with wins, and section 11's order (pilot, spec, final,
  write-up, README) are all captured. Section 3's finished-when lines map onto
  tasks 1-7.

### Findings

### 1. A plan file with 20 `free` entries is refused by the current run command — and no task changes that. Blocks.

- **Place:** plan "Architecture" paragraph ("The run command already implements
  design section 13: free breaks are invented once per entry, cycled evenly across
  `breaker_models`"), the pilot-grid ruling ("20 breaks split 7/7/6 by the run
  command's existing cycle"), Review Focus ("A plan file with 20 `free` entries:
  labels `free-0`..`free-19` are unique"), task 3 step 1-2 (`runs/pilot.yaml` with
  "20 `free` entries", checked by running without `--hosted` and expecting "the
  hosted-models error"), and task 4 step 3 (`runs/final.yaml` "in the same shape").
- **Problem:** `_refuse_duplicate_breaks` (`src/pager_duel/cli.py:716-722`, called
  first thing in `_run_entries` at :748) refuses a `breaks` list with any repeated
  entry — 20 identical `"free"` strings included — *before* the hosted-model check
  runs. Verified live:
  `_refuse_duplicate_breaks(['free']*20)` raises
  `ValueError: The plan file's breaks list has a duplicate entry...`. The guard was
  added deliberately (docs/reviews/run-mechanism.md:310) for script entries, but it
  has no exemption for `free`, and no other mechanism expresses repetition:
  `parse_run_plan` takes a plain list of strings, `"free"` is the only free trigger
  (`cli.py:780`), and `free-0`-style entries collide with composed labels
  (`cli.py:725-735`). There is no plan key, flag or task in m5.md that adds one.
- **What goes wrong:** the committed `runs/pilot.yaml` cannot be run at all. Task
  3 step 2's check fails on the wrong error (duplicate-entry `ValueError`, not the
  hosted-models `SystemExit`), so the plan's own proof that the file is runnable
  collapses mid-task; the parked issue would hand the owner a command that dies at
  once. North star section 6's pilot ("20 outages in total, split as evenly as
  possible between the breaker models") cannot be declared in the current plan-file
  format. The guard's stated reason ("a repeated break entry would share one ledger
  key") does not even hold for repeated `free` entries — their labels are
  positional and unique — so the fix is small, but the plan must budget it as a
  task (relax the guard for `free` entries, with a failing test first), or design
  another repetition mechanism, before task 3.
- **Blocks:** yes.

### 2. No task commits the owner's pilot or final-run recordings. Blocks.

- **Place:** task 4 (Files: `docs/final-run.md`, `runs/final.yaml`; consumes "the
  pilot recordings in `recordings/pilot/`"), task 5 (Files: `docs/results.md`;
  consumes both run groups), task 7 step 3 (`docs/milestones/5.md` with
  `Recording: recordings/final/<...>.jsonl`). Compare the global constraint "the
  pilot's go in `recordings/pilot/`, the final run's in `recordings/final/`" and
  task 2, which does `git add recordings/dev/`.
- **Problem:** after the owner starts a run, its recordings land on disk
  untracked, and no task's file list or step says to `git add` them. Task 2 commits
  the validation recording; the pilot's ~60 and the final run's recordings have no
  committing step anywhere in the plan.
- **What goes wrong:** three binding requirements break. (a) North star section 9:
  "The builder picks up from the plan and the open issues, and commits the
  recordings" — the plan's own task-3 step-3 flow quote names this and the tasks
  drop it. (b) The milestone gate: `check_milestones`
  (`gates/checks/recording_schema.py:181-195`) resolves the `Recording:` line
  against the repository; on CI an uncommitted `recordings/final/...` does not
  exist, so task 7's milestone PR fails the gate — and the recording it names must
  also hold a verdict event, which the plan should say when picking "the decisive
  match" (a refused or budget-stopped match has none). (c) North star section 7's
  failure condition "the results cannot be reproduced from the recordings": a
  write-up citing recording paths that are not in the repo is not reproducible for
  anyone who was not there. The plan should add the commit step (most naturally
  task 4 commits `recordings/pilot/`, task 5 commits `recordings/final/`, or one
  explicit step each), and task 7 step 3 should require the named recording to
  hold a verdict event.
- **Blocks:** yes.

### 3. The version-2 ruling's "fail loudly" protection does not exist in the site code. Does not block.

- **Place:** Rulings, the `ResultsFile` version ruling: "the version bump makes a
  stale cached `results.json` fail loudly instead of rendering wrong groups... the
  version field already exists." Task 1 step 4 only says "`ResultsFile.version`
  becomes 2".
- **Problem:** nothing in `site/src` reads `version` at runtime. `loadResults`
  (`site/src/data.ts:26-28`) casts the fetched JSON blindly; `Results.tsx` and
  `App.tsx` never check it (grep for `version` in `site/src` hits only
  `types.ts`). A stale cached version-1 `results.json` parses fine, its rows carry
  no `group`, and the grouping code renders one undefined-group table — pilot and
  final rows in a single table, the exact outcome the milestone forbids — instead
  of failing.
- **What goes wrong:** the ruling's stated safeguard and its "cost if wrong: none"
  are false; the stale-cache hole is real but narrow (transition-window caching).
- **Fix:** have task 1 step 4 add a runtime version guard (a v1 or unknown-version
  file renders the empty/error state, not a table), or drop the claim from the
  ruling. Small enough to fold into the existing task.

### 4. Group ordering is stated two different ways. Does not block.

- **Place:** Rulings, the grouping ruling ("Groups sort alphabetically") versus
  task 1's Interfaces ("`render_tables(rows)` prints one table per group, newest
  group last") versus task 1 step 4 (site renders "groups in alphabetical order").
- **Problem:** the CLI and the site are given different orders, and the ruling's
  blanket "sort alphabetically" contradicts the CLI's "newest group last". The two
  orders disagree for real inputs (alphabetically `final` < `pilot`; by time `pilot`
  is older than `final` only if played first — the point is the rules can differ).
- **What goes wrong:** the implementer satisfies one clause while violating
  another; the review loop then has no way to say which text wins.
- **Fix:** pick one rule for both surfaces (alphabetical is simplest and matches
  the ruling) and make task 1's Interfaces say it.

### 5. Task 3's per-match cost figure miscounts milestone 3's record. Does not block.

- **Place:** task 3 step 3: "the M3 rate — about $0.23 per hosted match from $0.46
  over two matches".
- **Problem:** `docs/milestones/3.md` states four runs committed the $0.46: the
  two validation matches ($0.14 Sonnet win + $0.31 Opus loss) plus two free-breaker
  attempts that refused at step 0. "$0.46 over two matches" attributes all of it to
  two matches; the honest per-run figure is about $0.11, with full validation
  matches at $0.14-$0.31.
- **What goes wrong:** the cost figure in the owner-facing parked issue
  misstates the committed record. The direction of the error is safe (it
  over-estimates), so nothing downstream breaks — but north star section 7 counts
  "it claims more than it measured" as failure, and this issue is the one document
  the owner acts on.
- **Fix:** restate as "four runs committed $0.46; a full validation match cost
  $0.14-$0.31; estimate the pilot's hosted matches at that range", or keep $0.23
  as a deliberately conservative per-match ceiling and say so.

### Verdict

Findings 1 and 2 block: the plan's central deliverable — a committed pilot plan
file the owner can run with one command — cannot work against the code as it
stands, and the plan omits the step that commits the runs' recordings, which both
the milestone gate and north star section 9 require. Everything else verified
true; the plan is otherwise a faithful, well-scoped capture of sections 3, 6, 9
and 11.

Verdict: REQUEST_CHANGES

## Check


Checked each finding in `.superpowers/sdd/m5-plan-review.md` against the repo at
7da839f. Read-only commands only; no run command executed, no cluster, no network.

### Finding 1: a plan file with 20 `free` entries is refused before the hosted check

**Finding.** `_refuse_duplicate_breaks` refuses any repeated entry in `breaks`, so the
plan's 20-`free` `runs/pilot.yaml` cannot run, and task 3 step 2's check
(refuse-to-prove-the-parse without `--hosted`) fails on the wrong error. No task changes
the guard.

**Reproduction.**

Read the code: `_refuse_duplicate_breaks(run_plan.breaks)` is the first statement of
`_run_entries` (`src/pager_duel/cli.py:752`), and the hosted-model `SystemExit` is raised
later in the same function (`cli.py:769-772`). `cmd_run` (`cli.py:1216-1221`) calls
`parse_run_plan` then `_run_entries` inside `try: ... except ValueError`, so a duplicate
entry surfaces as `error: ...` exit 1, never as the hosted `SystemExit`.
`parse_run_plan` (`ledger.py:326`) only type-checks `breaks` as a list of strings, so the
file parses; the refusal is in the run validation.

Live call of the guard, and of the whole validation with a pilot-shaped plan (20 free
entries, three hosted-involving models, no `--hosted`):

```sh
uv run python -c "
from pager_duel.cli import _refuse_duplicate_breaks
_refuse_duplicate_breaks(['free']*20)"
# REFUSED: The plan file's breaks list has a duplicate entry: every entry needs its own ledger key...

uv run python -c "  # _run_entries with the pilot grid, args.hosted=False
...RunPlan(breaks=['free']*20, breaker_models=[...3...], oncall_models=[...3...], cap_usd=400, ...)
_run_entries(plan, argparse.Namespace(hosted=False))"
# ValueError (fires before the hosted check): The plan file's breaks list has a duplicate entry...
```

The pilot-shaped plan raises the duplicate-entry `ValueError`, not the hosted-models
`SystemExit` task 3 step 2 expects. No task's file list touches `src/pager_duel/cli.py`
(task 3: `runs/pilot.yaml`, `tests/test_ledger.py`, `docs/plans/m5.md`), so nothing in the
plan adds an exemption. The guard's own rationale ("share one ledger key") does not apply
to repeated `free` entries — `_run_entries` labels them positionally `free-<j>`
(`cli.py:787`), unique by construction — which matches the review's note that the fix is
small but must be budgeted.

**CONFIRMED.**

### Finding 2: no task commits the owner's pilot or final-run recordings

**Finding.** Recordings land on disk untracked after an owner run and no task says to
`git add` them; the milestone gate and north star section 9 need them committed.

**Reproduction.**

`grep -n "git add\|commit" docs/plans/m5.md`: the only `git add` of a recordings directory
in the whole plan is task 2 step 4's `git add recordings/dev/` (the validation run).
Task 4 creates `docs/final-run.md` and `runs/final.yaml` and consumes "the pilot
recordings in `recordings/pilot/`" without committing them; task 5 creates
`docs/results.md`; task 7 step 3 writes `docs/milestones/5.md` with
`Recording: recordings/final/<...>.jsonl`. No other commit instruction names a recording.

The gate: `check_milestones` (`gates/checks/recording_schema.py:181-195`) resolves each
`Recording:` line against the repository and fails when the file does not exist or holds
no verdict event:

```python
recording = root / reference
if not recording.is_file():
    problems.append(f"{doc}: Recording: {reference} does not exist")
...
elif not any(event.get("type") == "verdict" for event in _dicts(events)):
    problems.append(f"{doc}: Recording: {reference} holds no verdict event")
```

On CI a fresh checkout has only committed files, so an uncommitted
`recordings/final/...` fails task 7's gate. `recordings/` is not in `.gitignore` and the
existing 12 recordings are tracked (`git ls-files recordings/`), so committing is a
per-file `git add` the plan must name. `docs/milestones/3.md:62-67` shows the required
shape (a committed recording plus a `Verdict:` line). North star section 9
(`docs/north-star.md:280`): "The builder picks up from the plan and the open issues, and
commits the recordings." The plan's task 3 step 3 quotes the section-9 flow but its own
steps drop the commit; the two refusal-free `free` m3 recordings and the milestone-3 text
("The four runs' recordings are committed under `recordings/m3/`") show prior milestones
did commit run recordings.

**CONFIRMED.**

### Finding 3: the version-2 ruling's "fail loudly" protection does not exist

**Finding.** Nothing in `site/src` reads `version` at runtime, so a stale cached v1
`results.json` renders wrong groups instead of failing; the ruling's safeguard and its
"cost if wrong: none" are false.

**Reproduction.**

`grep -n "version" site/src/*.ts site/src/*.tsx`: the field appears only in `types.ts`
(the `ResultsFile` declaration, line 43, and sibling types) and in test fixtures
(`data.test.ts`, `MatchList.test.tsx`, `Results.test.tsx`). No hit in `Results.tsx`,
`App.tsx`, `selectors.ts` or any non-test source. `loadResults` (`site/src/data.ts:26-28`)
delegates to `loadJson`, which casts the parsed JSON blind (`return (await response.json())
as T`, `data.ts:12`) — no shape or version check. The plan's ruling (m5.md, Rulings: "the
version bump makes a stale cached `results.json` fail loudly instead of rendering wrong
groups... Cost if wrong: none — the version field already exists") and task 1 step 4
(only "`ResultsFile.version` becomes 2") were read against the diff: the claim describes
behaviour no code implements. A v1 file parses, its rows carry no `group`, and the
task-1 grouping code would place every row in one undefined group — the outcome the ruling
says is prevented.

**CONFIRMED.**

### Finding 4: group ordering is stated two contradictory ways

**Finding.** The ruling says alphabetical; task 1's Interfaces say "newest group last"
for the CLI; task 1 step 4 says alphabetical for the site.

**Reproduction.**

Three places in `docs/plans/m5.md`:

- line 39 (Rulings): "Groups sort alphabetically" — blanket, both surfaces.
- line 62 (task 1 Interfaces): "`render_tables(rows)` prints one table per group, newest
  group last" — the CLI.
- line 79 (task 1 step 4): site renders "groups in alphabetical order".

The rules disagree for the real post-milestone group set. After m5 the groups include
`pilot` and `final`: alphabetically `final` sorts before `pilot`; by time, the pilot is
played first so `final` is the newer group and "newest group last" puts `final` after
`pilot`. An implementer following line 62 for the CLI and lines 39/79 elsewhere produces
two different orders, and the review loop has no stated precedence. The contradiction is
plainly in the text.

**CONFIRMED.**

### Finding 5: "$0.46 over two matches" miscounts milestone 3's record

**Finding.** Milestone 3's $0.46 was committed by four runs — two validation matches plus
two free-breaker attempts — so attributing it all to two matches misstates the record;
the honest per-run figure is about $0.11, full matches $0.14-$0.31.

**Reproduction.**

`docs/milestones/3.md:30,62`: "the milestone's four runs committed $0.46" and "The four
runs' recordings are committed under `recordings/m3/`".

Costs recomputed from the committed recordings (read-only sum of every `cost_usd` field):

```text
recordings/m3/20261217T112039Z-real-proxy-wrong-port.jsonl  0.1427   (validation match, verdict: won)
recordings/m3/20261217T115940Z-real-proxy-wrong-port.jsonl  0.3057   (validation match)
recordings/m3/20261217T123730Z-free.jsonl                   0.0035   (free attempt, no verdict event)
recordings/m3/20261217T132619Z-free.jsonl                   0.0035   (free attempt, no verdict event)
total                                                       0.4554
```

This matches the review's numbers ($0.14 + $0.31 played; two short attempts at $0.0035
each; $0.4554 total, consistent with the review's budget.db figure). The plan's task 3
step 3 (m5.md line 134) says "about $0.23 per hosted match from $0.46 over two matches".
The $0.46 is the four-run total; the two matches that played cost $0.4484 between them,
and $0.007 of the figure belongs to two runs that never reached a verdict. So the wording
misattributes the committed record, exactly as the review says.

Two nuances, neither of which changes the verdict: the misattributed dollars total $0.007
(1.5% of the figure), and the derived rate happens to stay usable — $0.4484 / 2 played
matches is $0.224 per match, so "about $0.23" is a fair, slightly conservative
per-played-match estimate for the pilot's hosted matches, sitting inside the real
$0.14-$0.31 per-match range. The review itself rates this non-blocking and safe in
direction. What is wrong is the sentence's description of the record ("$0.46 over two
matches" vs the committed "four runs committed $0.46"), which is the owner-facing document
north star section 7 holds to "claims no more than it measured". The review's suggested
rewording ("four runs committed $0.46; a full validation match cost $0.14-$0.31") matches
the evidence.

**CONFIRMED.**

### Verdict

All five findings confirmed: the 20-`free` plan file is refused by the run command before
the hosted check (reproduced live), no task commits the runs' recordings (the milestone
gate would fail on CI), the version-2 fail-loudly claim has no code behind it, the group
ordering is stated two ways, and the $0.46 cost figure misattributes a four-run total to
two matches (though the derived $0.23-per-match estimate remains fair). REQUEST_CHANGES
stands.

## Response

All five findings were CONFIRMED by the checker. The plan was rewritten (commit a50b911 on top of 7da839f) rather than patched: the fixes change task numbering, so a coherent rewrite is easier to review than a diff of interleaved edits. Per finding:

**Finding 1 (blocking): a run plan whose `breaks` repeat `free` 20 times is refused before the hosted check.** The checker reproduced it live: `_run_entries` calls `_refuse_duplicate_breaks` first, and 20 identical `free` entries trip the duplicate guard, so the pilot file as planned could not run at all — the plan-review's "the run command already implements design section 13" was false for the pilot's own shape.

Fixed:
- New ruling: the guard exists because two entries composing one ledger label would collide; the free entries' labels (`free-0`, `free-1`, …) are composed from their position and never collide, so repeated `free` is accepted and repeated scripted entries stay refused.
- New **Task 2** ("let a run plan repeat the free break"): a failing test first (two `free` + two breaker models → `free-0`/`free-1` on different models; repeated scripted entry still refused), then the guard change in `_refuse_duplicate_breaks`.
- **Task 3**'s validation run now uses TWO `free` entries, so the repeat mechanism is checked end to end in a real run before the pilot file exists, not only in unit tests.
- **Task 4** adds a committed-file check: a test that `parse_run_plan` accepts `runs/pilot.yaml` (20 free entries, 3+3 models, cap 400), plus the existing refusal-without-`--hosted` check proving the grid validates.

**Finding 2 (blocking): no task committed the pilot's or the final run's recordings.** North star section 9 says the builder commits the recordings after an owner run, and the milestone gate (`check_milestones`) resolves every milestone `Recording:` line against the repo — task 8's `docs/milestones/5.md` would cite a recording that no task ever committed, failing the gate in CI.

Fixed:
- New **Task 5** ("commit the pilot's recordings") and **Task 7** ("commit the final run's recordings"), each blocked on its owner run, each with a verify-then-commit step and evidence in the PR body.
- A new Global Constraint: every recording the milestone doc cites is committed before that doc lands, because the `recording_schema` gate resolves the lines.
- Tasks renumbered (old 5→8 write-up, 6→9 README, 7→10 fresh-clone + milestone), with dependencies updated: the write-up needs task 7, the README task 8, the milestone task 9.

**Finding 3 (non-blocking): the version-2 "fail loudly" ruling had no runtime guard.** Nothing in `site/src` read `version`; a stale cached `results.json` would render with today's code against yesterday's rows, silently.

Fixed: Task 1 now carries a site version check — `Results.tsx` checks `version === 2` and a non-2 file renders the empty state naming `pager-duel site export` instead of a table; the ruling's wording was updated to say the guard makes the claim true. A test pins the version-1 fixture rendering the empty state.

**Finding 4 (non-blocking): group ordering stated two ways** ("newest group last" in one place, alphabetical in another).

Fixed: alphabetical everywhere — the ruling, the task's Interfaces block, and the step all say groups print in alphabetical order.

**Finding 5 (non-blocking): "$0.46 over two matches" misattributed the total.** The checker measured four milestone 3 recordings: two played ($0.1427, $0.3057) and two refusals ($0.0035, $0.0035). The per-played-match estimate stayed fair (~$0.15–$0.30), but the sentence behind it was wrong.

Fixed: task 4's issue wording now states the four-recording breakdown — $0.46 total, the two played matches about $0.14 and $0.31, the two refusals about $0.004 each — and derives the ~$0.15–$0.30 per played match range for the pilot's $10–$25 estimate against the $399.54 remaining.

No finding was rejected; nothing is deferred. The review record joins this response, the review and the check sections in `docs/reviews/m5-plan.md` in the record commit.

