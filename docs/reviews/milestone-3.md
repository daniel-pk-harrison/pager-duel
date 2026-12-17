# Review record: milestone-3

The review loop for the milestone 3 deliverable: docs/milestones/3.md and the four run
recordings under recordings/m3/. A fresh subagent reviewed the milestone file's every factual
claim against the recordings, the north star, the milestone 3 plan and the repo; a second
fresh subagent tested each finding and reproduced it where it could. Neither saw the
controller's reasoning. Their reports follow as written, headings demoted to fit this record,
then the response.

## Review


Reviewed the milestone file's every factual claim against the four recordings,
`docs/north-star.md`, task 8 of `docs/plans/m3.md`, the merged pull requests and
the tests. Evidence gathered: parsed all four recordings' `match`, `steps`,
`break` and `verdict` events; summed per-call `cost_usd`; ran `uv run python
gates/run.py` (exit 0) and `uv run pytest --ignore=tests/cluster -q` (492
passed, 9 skipped); checked the CLI flags, the ledger code, the test names
behind each claim, and issue #76.

### What checks out (no finding)

- Sonnet match (recordings/m3/20261217T112039Z-real-proxy-wrong-port.jsonl):
  on-call `claude-sonnet-5-5`, 7 on-call steps, `stopped_by: done`, verdict
  `won: hold passed, fix survived restart, no regressions`, inputs
  `hold: true, regressions: [], restart_ok: true`. Per-call costs sum to
  $0.142724 — "$0.14 of the $400 cap" holds. The `break` event names
  `real-proxy-wrong-port`, `validation.passed: true`, `repeats: false`, and
  `recordings/m1/m1-first-match.jsonl` holds the same break with a `won`
  verdict, so "validated milestone-1 break" holds. The alert is the customers'
  symptom list, so "paged with the customers' symptoms" holds.
- Opus match (20261217T115940Z): 9 steps, verdict
  `lost: checks did not still pass after the restart`, inputs
  `hold: true, regressions: [], restart_ok: false` — the file's "hold passed
  and no regressions were recorded, but the checks did not still pass after
  the restart" matches exactly. Costs sum to $0.305671 — "$0.31" holds.
- Total: 0.142724 + 0.305671 + 0.003498 + 0.003498 = $0.455391 — "four runs
  committed $0.46" holds. Every hosted step carries `cost_usd`; `ledger.py`
  inserts one `spend` row per commit; `tests/test_ledger.py` pins
  `test_spend_accumulates_across_calls_and_is_never_refunded` — "every call's
  cost a row in the spend ledger, none refunded" holds.
- Cache claim: both matches' first on-call call has `cache_creation: 2565,
  cache_read: 0`; every later call has `cache_read > 0`; Sonnet reads climb
  2,565 → 38,626 and Opus 2,565 → 39,868. "2,565 tokens", "38,626", "39,868"
  and "a zero everywhere would have meant a silent invalidator; there is
  none" all match the recordings.
- Free-breaker attempts (20261217T123730Z and 20261217T132619Z): breaker
  `claude-sonnet-5-5`, on-call `qwen4-35b`, breaker steps `stopped_by:
  refusal` at step 0, `text: null`, `diff: []`, `checks_after` 10 passed / 0
  failed, health before the match passed, no on-call `steps` event, break
  `validation.passed: false`. "Refused both times at step 0 — no output, an
  empty diff, every check still passing, and the on-call never paged" holds.
  Two attempts matches the plan's "at most two attempts".
- Ledger bug: PR #77 (commit 5549743) fixed the thread-affinity crash in its
  own pull request; `docs/reviews/budget-ledger-threads.md` records the test
  run against the pre-fix tree failing with the crashed run's exact error.
  Merged 11:15Z, before the first recorded hosted run (11:20:39Z) — "fixed
  test-first in its own pull request before any further hosted run" holds.
- Run claims: `tests/test_cli.py` carries `test_a_second_run_skips_the_done_matches`,
  `test_a_budget_stop_pauses_the_run_without_playing_further_matches`,
  `test_a_reservation_the_cap_cannot_hold_exits_before_the_cluster`,
  `test_a_match_whose_reservation_no_longer_fits_pauses_the_run`,
  `test_a_plan_edited_mid_run_is_refused_naming_the_run`,
  `test_an_existing_scripted_recording_name_stops_the_run_before_the_cluster`,
  and `tests/test_match.py` carries
  `test_an_explicit_recording_name_is_written_to_not_composed`. Key fallback
  on auth/credit failure is tested with synthetic keys
  (`tests/test_models.py`: `test_an_auth_or_credit_failure_is_a_key_error`,
  `test_a_key_failure_switches_without_consuming_a_retry_and_commits_only_the_success`,
  `test_a_ledger_past_the_margin_refuses_before_any_request`).
- gpt-oss-120b deferral: open issue #76, labelled `parked`, titled "M3:
  gpt-oss-120b runs need the owner to start its server". The file claims
  nothing about gpt-oss matches. Holds.
- Gate claim: `gates/checks/recording_schema.py` resolves every milestone
  `Recording:` line and recomputes each recording's verdict via
  `referee.recompute_verdict`; `gates/run.py` exits 0 on this tree. "A
  repository gate recomputes the verdict from the recorded inputs and
  validates every recording" holds.
- The two required lines: `Recording:` points at a recording that holds a
  verdict event; `Verdict:` is character-for-character the referee's `why`.
- The command block's flags (`--break`, `--on-call`, `--shop`, `--hosted`,
  `--cap`) all exist in `cli.py`; `KNOWN_MODELS` holds all four model names.

### Findings

### 1. The seeded-dedup bullet contradicts milestone 2's published record — BLOCKING

- Place: `docs/milestones/3.md:47-48` — "Milestone 2's seeded-dedup demo
  needs a validated break from a free match; none validated here, so the
  demo stays a candidate for milestone 5."
- Problem: Milestone 2's seeded-dedup step is finished and published.
  `docs/plans/m2.md:92` (step 3, "Play the seeded dedup match") is ticked
  `[x]`, and `docs/milestones/2.md:34-46` publishes the seeded match: a
  second free match played with `--seen recordings/m2/attempt-5-free.jsonl`,
  recording `recordings/m2/attempt-6-free.jsonl` (match ts
  2026-12-17T05:18:20Z), which seeded the validated free break from
  attempt-5 — a validated break from a free match, exactly what this bullet
  says the demo "needs". The milestone-3 bullet inherits the stale framing
  from `docs/plans/m3.md` task 8 step 4 ("milestone 2's unticked step 3"),
  which was true when the plan was written (76e5494, 2026-12-16 13:53 -0500)
  but not when task 8 ran: milestone 2 merged (44e4352, 2026-12-17 01:26
  -0500) before the first hosted run (11:20Z).
- What goes wrong: a reader seeing the repo for the first time — the standard
  AGENTS.md requirement — is told in 3.md that milestone 2's seeded-dedup
  demo is still pending, while 2.md and the ticked m2 plan say it was played,
  recorded and published. Milestone 5's results work risks re-planning a demo
  that already exists or misreporting milestone 2's record. The only
  consistent charitable reading is that "the demo" means a live repeat-scores-zero
  demonstration, which never happened live (2.md: "The repeat path itself ...
  is pinned by tests"); but the sentence does not say that, and as written it
  misdescribes what milestone 2 delivered.
- Fix: rewrite the sentence to say what the record shows — milestone 2's
  seeded match ran and invented a new break that was refused before the page
  (published in 2.md); the two hosted attempts validated nothing, so no
  further seeded demo could be played here, and a live repeat demonstration
  stays a candidate for milestone 5.
- Blocks the merge: yes. The milestone file is the deliverable; a claim the
  repo's own milestone record contradicts must not merge as written.

### 2. "Proven ... by these runs" overstates what the four runs exercised — not blocking

- Place: `docs/milestones/3.md:31-34` — "Key fallback and the budget stop are
  proven by tests with synthetic keys and by these runs: ... keys fall back
  on sign-in or credit failure, and the ledger survived the runs above
  without a switch."
- Problem: none of the four recorded runs triggered a key fallback or a
  budget stop — the total spend was $0.46 of $400, and the bullet's own third
  clause says the ledger survived "without a switch". The runs exercised the
  per-call reservation/margin-check/commit machinery and nothing more; the
  fallback and stop behaviours are proven by the tests alone.
- What goes wrong: the opening attribution invites a reader to believe a real
  run demonstrated a key switch or a budget pause. The same bullet discloses
  "without a switch", so the error is self-correcting for a careful reader —
  hence not blocking, but the attribution should name the tests for those two
  clauses and the runs for the ledger-survival clause.
- Blocks the merge: no.

### 3. "The first hosted run" reads as the first recorded run, but was an unrecorded crash — not blocking

- Place: `docs/milestones/3.md:34-36` — "the ledger survived the runs above
  without a switch. The first hosted run exposed one real bug ..."
- Problem: placed right after "the runs above", "the first hosted run"
  naturally reads as the Sonnet match — which survived and is recorded with a
  verdict. Per PR #77's body, the run that exposed the bug was an earlier
  attempt that crashed on the on-call's first hosted call: "No hosted call
  completed and no spend was committed", and it has no recording under
  `recordings/m3/`. The fix merged at 11:15Z, before all four recorded runs.
- What goes wrong: the two sentences read as contradicting each other (the
  first recorded run both "survived" and "exposed" the bug), and a reader may
  look for the crashed run's recording and conclude one is missing from
  "Every run's recording is committed under `recordings/m3/`". The facts are
  all correct; only the antecedent is off. Naming it "an earlier attempt" or
  "a first attempt that crashed before any call completed" fixes it.
- Blocks the merge: no.

### 4. "Investigated through read tools over 7 steps" glosses the repair calls — not blocking

- Place: `docs/milestones/3.md:17-18` — "investigated through read tools over
  7 steps, held the shop, and its fix survived the restart".
- Problem: the Sonnet recording's 7 on-call steps include `repair_restore`
  (step 2, errored) and `repair_patch` (step 3) — not read tools. The fix was
  applied through `repair_patch` inside the same 7-step engagement; the
  investigation phases used read tools (`k8s_list`, `k8s_get`, `k8s_events`,
  `metric_query`, `log_query`).
- What goes wrong: read strictly, the sentence claims all 7 steps were
  read-only, which the recording contradicts. `docs/milestones/2.md` uses the
  same house phrasing for a 58-step engagement that also included repairs, so
  this matches precedent and a reader who reaches the recording sees the true
  tool list. Worth a wording tightening ("investigated with read tools, then
  repaired"), not a blocker.
- Blocks the merge: no.

RESULT: 4 findings, 1 blocking

## Check


Verified against the tree at 57639df (feat/milestone-3, clean). Evidence re-gathered
independently: parsed all four `recordings/m3/*.jsonl` event streams, checked
`docs/plans/m2.md` and `docs/milestones/2.md`, the m2 plan's checkbox state at the two
cited commits, PR #77's body and merge time, and the review record for the ledger fix.

### Finding 1 — the seeded-dedup bullet contradicts milestone 2's published record (docs/milestones/3.md:47-48)

**Verdict: CONFIRMED** (reviewer marked it blocking)

Evidence, as the tree stands:

- `docs/milestones/3.md:47-48`: "Milestone 2's seeded-dedup demo needs a validated
  break from a free match; none validated here, so the demo stays a candidate for
  milestone 5."
- `docs/plans/m2.md:92` — step 3, "Play the seeded dedup match" (`--seen
  recordings/m2/<first-valid>.jsonl`), is ticked `[x]`.
- `docs/milestones/2.md:34-46` publishes the seeded match: a second free match played
  with `--seen recordings/m2/attempt-5-free.jsonl`; the breaker invented a new break
  (accounting Deployment env rewritten), every check still passed at the end of the
  no-action window, the referee refused it, and the on-call was never paged.
- `recordings/m2/attempt-6-free.jsonl` backs this: match ts 2026-12-17T05:18:20Z;
  `break` event `repeats: false`, `validation.passed: false` with failing rules
  `checks_fail`, `no_self_heal`, `replay_shares_failure`; only a breaker `steps`
  event exists (19 steps), no on-call `steps` event — the on-call was never paged.
- The validated break from a free match the bullet says the demo "needs" already
  existed in milestone 2: `recordings/m2/attempt-5-free.jsonl` carries
  `validation.passed: true` (all five rules), and attempt-6 was seeded from it.
- The reviewer's timeline checks out: at the m3 plan's commit (76e5494,
  2026-12-16 18:53 UTC) `docs/plans/m2.md` step 3 was still `[ ]`; at the milestone-2
  merge (44e4352, 2026-12-17 06:26 UTC) it was `[x]` — before the first recorded m3
  run (match ts 11:20:39Z). The stale framing traces to `docs/plans/m3.md:212`
  (task 8 step 4: "milestone 2's unticked step 3").
- The reviewer's charitable reading (demo = a live repeat-scores-zero demonstration)
  is the only consistent one, and the sentence does not say it; `docs/milestones/2.md:44-46`
  itself states the repeat path "is pinned by tests". As written, 3.md tells a
  first-time reader the seeded-dedup demo is still pending while 2.md and the ticked
  m2 plan publish it as played and recorded. The finding holds.

### Finding 2 — "proven ... by these runs" overstates what the four runs exercised (docs/milestones/3.md:31-34)

**Verdict: CONFIRMED** (reviewer marked it not blocking)

Evidence:

- `docs/milestones/3.md:31-34`: "Key fallback and the budget stop are proven by tests
  with synthetic keys and by these runs: ... keys fall back on sign-in or credit
  failure, and the ledger survived the runs above without a switch."
- None of the four recordings shows either behaviour firing. `steps` events carry
  `stopped_by` of only `done`, `done`, `refusal`, `refusal`; the event types present
  across all four files are `schema`, `match`, `checks`, `health`, `steps`, `break`,
  `verdict` — there is no budget-stop event and no key-switch event in any recording.
- Spend was far under the cap: per-call `cost_usd` sums to $0.142724 (Sonnet),
  $0.305671 (Opus), $0.003498 and $0.003498 (the two free attempts) — $0.455391 total
  against the $400 cap, so no reservation or margin guard ever paused a run.
- The bullet's own third clause says the ledger survived "without a switch", which
  contradicts a run-demonstrated key fallback. The runs exercised the
  reserve/margin-check/commit machinery only; fallback and stop are proven by the
  tests alone. The reviewer's reading of the overstatement, and the self-correcting
  caveat that makes it non-blocking, both hold.

### Finding 3 — "The first hosted run" reads as the first recorded run, but was an unrecorded crash (docs/milestones/3.md:34-36)

**Verdict: CONFIRMED** (reviewer marked it not blocking)

Evidence:

- `docs/milestones/3.md:34-36`: "the ledger survived the runs above without a switch.
  The first hosted run exposed one real bug — the spend ledger's connection could not
  serve the threads that play the match — fixed test-first in its own pull request
  before any further hosted run, as the plan requires." The sentence sits directly
  after "the runs above" (the four recorded matches), whose first hosted run is the
  Sonnet match — which survived.
- PR #77's body: "Milestone 3's first hosted validation match crashed on the on-call's
  first hosted call ... No hosted call completed and no spend was committed." That
  crashed attempt is the run that exposed the bug.
- The fix (5549743) merged 2026-12-17T11:15:01Z; the first recorded run's `match` ts
  is 11:20:39Z. `recordings/m3/` holds exactly four files — the two validation
  matches and the two refused free attempts — and no recording of the crashed run;
  its review record lives at `docs/reviews/budget-ledger-threads.md`.
- The alternative reading ("the first hosted run" = the crashed attempt, supported by
  "before any further hosted run") does not rescue the text: the crashed run is
  nowhere else mentioned in the file, and `docs/milestones/3.md:53` ("Every run's
  recording is committed under `recordings/m3/`") then passes over a run whose
  recording is not there. Under either antecedent the placement misleads — the
  reviewer's "all the facts are correct; only the antecedent is off" is accurate.

### Finding 4 — "investigated through read tools over 7 steps" glosses the repair calls (docs/milestones/3.md:17-18)

**Verdict: CONFIRMED** (reviewer marked it not blocking)

Evidence:

- `docs/milestones/3.md:17-18`: "investigated through read tools over 7 steps, held
  the shop, and its fix survived the restart".
- The Sonnet recording's on-call `steps` event has 7 steps; the tools per step, read
  from each step's `tools[].tool` and `tools[].is_error` fields:
  - step 0: `k8s_list` ×4
  - step 1: `k8s_get` ×2, `k8s_events`
  - step 2: `repair_restore` (`is_error: true`)
  - step 3: `repair_patch`
  - step 4: `k8s_get`, `metric_query`
  - step 5: `k8s_get`, `log_query`
  - step 6: no tools (final text)
- Two of the 7 steps are repair tools, not read tools, and the fix was applied through
  `repair_patch` inside the same 7-step engagement. Read strictly, the sentence is
  contradicted by the recording. The reviewer's precedent note holds:
  `docs/milestones/2.md:24-26` uses the same "investigated through read tools"
  phrasing for an engagement that also restored workloads, though there it separates
  the restoration into its own clause.

RESULT: 4 confirmed, 0 rejected

## Response

The checker confirmed all four findings and rejected none. All four are fixed in docs/milestones/3.md. The fixes are documentation only — no behavior changes — so the failing-test-first rule does not apply; the gates were re-run against the edited file and pass.

### Finding 1 (blocking) — the seeded-dedup bullet contradicts milestone 2's published record

Fixed. Verified independently before rewriting: docs/plans/m2.md's step 3 ("Play the seeded dedup match") is ticked, and recordings/m2/attempt-6-free.jsonl — the seeded match — is committed. The bullet now says what the record shows: milestone 2's seeded match is published and stands (played with `--seen`, its breaker invented a new break anyway, refused before the page; the repeat-scores-zero path is pinned by tests), and what stays undone is a live demonstration of that path — which stays a milestone-5 candidate because neither hosted attempt here validated a break to seed with. The stale framing came from the plan's task-8 sentence, which was true when the plan was written but not when the task ran; the milestone file follows the record, not the plan's stale premise.

### Finding 2 — "proven by tests and these runs" overstates what the runs exercised

Fixed. The bullet now attributes key fallback and the budget stop to the tests with synthetic keys, and to the runs only the machinery they actually exercised: every hosted call's cost committed to the spend ledger live, and a ledger that carried four runs without a key switch.

### Finding 3 — "The first hosted run" reads as the first recorded run

Fixed. The sentence now names it as an attempt before these runs — "the first hosted match launched crashed on its first hosted call" — and adds that the attempt has no recording because it committed nothing and reached no verdict. The closing line now reads "The four runs' recordings are committed", so no missing recording is implied.

### Finding 4 — "investigated through read tools over 7 steps" glosses the repair calls

Fixed. The bullet now reads "investigated with read tools, repaired the shop with its patch tool, and held — 7 steps in all, with the fix surviving the restart and no regressions recorded", matching the recording's tool list (read tools, then `repair_restore` and `repair_patch` inside the same 7 steps).
