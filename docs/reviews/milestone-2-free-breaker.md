# Review record: milestone 2, the free breaker

Scope: the milestone-2 change set — `docs/milestones/2.md`, the ticked steps in
`docs/plans/m2.md`, and the two new recordings under `recordings/m2/` (attempt 5,
the validated free match; attempt 6, the seeded dedup match).
Range reviewed: b6916d4..d90739c, the single commit of branch
feat/milestone-2-free-breaker; the response fixes were amended into f64ecd2
before this record was written, and the record's own commit follows it.

A fresh reviewer read the diff package with the recordings excluded from the raw
diff for size (the full diff is 686 KB; the code-and-docs diff is small), the
task brief, the north star, AGENTS.md and the plan — not the controller's
reasoning — and inspected the committed recordings from the working tree with
python/jq wherever a claim needed checking.
A second fresh agent reproduced each finding against the recordings and the code
at HEAD and at `2acb1d3^` (the referee before the owner's 2026-12-16 decisions),
and marked each confirmed or rejected with evidence.
Both reports are copied verbatim below; each report's H1 and the blank line
after it is removed.
The response is the controller's rulings.

Record-file deviation: plan `docs/plans/m2.md` step 6 puts this record in
`docs/reviews/milestone-2.md`. That file already exists on `main` (merged with
#36; its Response F2 holds the fourth-attempt decision). Rather than append a
second record to a merged review file, this record is written to
`docs/reviews/milestone-2-free-breaker.md`; the deviation is noted here and in
the Response.

## Review



Reviewer: fresh subagent, 2026-12-17. Scope: `docs/milestones/2.md`, the ticked
steps in `docs/plans/m2.md`, and the six recordings under `recordings/m2/`.
Every claim below was checked against the recordings with python/jq and against
the code at HEAD; the verdict recompute, gates and fast suite were run.

## Verified correct (what was checked and held up)

- Breaker diff (attempt 5): five Deployment updates — ad, cart, kafka,
  product-catalog, shipping — each `spec.replicas [1, 0]`. Seven of ten checks
  failing (`checks_after.failed` = catalog-api, product-detail,
  product-detail-second, add-to-cart, view-cart, cart-persistence, checkout).
- Counts: breaker 15 steps / 24 tool calls; on-call 58 steps / 70 tool calls.
- The breaker steps event carries no alert; the on-call alert lists only the
  seven failing checks and their symptoms.
- Validation (attempt 5): all five rules true (`checks_fail`, `no_self_heal`,
  `replay_shares_failure`, `repair_heals`, `inside_shop`), `repeats: false`;
  the no-action round shows the same seven failures; `repair_check` all pass;
  replay fails the same seven; match limits carry `heal_s: 600.0`.
- On-call: `repair_scale` to 1 replica for product-catalog (step 10), cart
  (26), ad (28) — no kafka or shipping restore anywhere; final step text names
  the three scale-downs correctly.
- Verdict inputs: `hold: false` (hold round 1 failed six checks),
  `restart_ok: false` (post-restart last round 113 still fails `checkout`),
  `regressions: []`, `regressions_baseline: []`, `repeat: false`.
- Reset: round 5 passed all ten checks.
- Verdict recompute: `recompute_verdict(read_events(...))` over
  attempt-5-free.jsonl returns won=False,
  why="lost: hold failed; checks did not still pass after the restart" —
  exactly the milestone's `Verdict:` line. `Recording:` line resolves.
- Attempt 6: `repeats: false`; single-operation diff on Deployment/accounting;
  `no_action_run.failed` empty; validation failed (`checks_fail`,
  `no_self_heal`, `replay_shares_failure` false); no on-call steps event and no
  verdict event — on-call never paged, as claimed.
- Attempts 1–4 failed rules as recorded: attempts 1 and 4 failed
  `checks_fail`; attempts 2 and 3 failed `replay_same_failure` (the rule name
  in force then; confirmed against `2acb1d3^:src/pager_duel/referee.py`).
- "All four predate the owner's decisions of 2026-12-16": attempts 1–4 ran
  2026-12-16 16:16–18:09 UTC under the pre-#52 referee (`heal_s: 180.0`, old
  rule names, `checks_after`-reading rule 1); attempt 5 ran 2026-12-17 under
  the new one. Consistent.
- All six recordings are tracked under `recordings/m2/`; the seed-repeat test
  exists (`tests/test_match.py:1052`); the gate bullet is accurate
  (`gates/checks/recording_schema.py` recomputes every recording's verdict and
  resolves milestone `Recording:` lines).
- `uv run python gates/run.py` exit 0 (no_home_paths, recording_schema,
  strict_types). `uv run pytest --ignore=tests/cluster -q`: 373 passed,
  9 skipped.
- No private paths, names or machine details in the milestone prose.
- Plan Task 3 steps 1–6 all ticked. House style matches `docs/milestones/1.md`
  (same shape: command, "What can now be shown:", closing record paragraph,
  Recording:/Verdict: lines).

## Findings

### 1. BLOCKING — the earlier-attempts paragraph states the opposite of the recordings

Place: `docs/milestones/2.md`, lines 48–49: "Attempts 1 and 4 never failed a
customer check at the end of the no-action window".

Problem: the recordings show the opposite. Attempts 1 and 4 each hold one
`no-action` round — the round taken at the end of the 20-minute sleep
(`2acb1d3^:src/pager_duel/match.py`: `await asyncio.sleep(plan.no_action_s)`
then one `world.round("no-action")`) — and in both, four customer checks were
failing there: add-to-cart, view-cart, cart-persistence, checkout
(`no_action_run.failed`, and the `checks` phase events agree). What actually
happened: the checks passed in the round taken right after the break
(`checks_after.failed` empty), and the rule then in force read that round, so
`checks_fail` failed. The merged PR #36 body already says it plainly: "four to
eight of the ten customer checks failed in the no-action round the referee
keeps, at the end of the twenty-minute window" for all four attempts.

What goes wrong: the milestone file's own standard is "the milestone says what
the recording shows". A reader checking this line against the committed
recording finds it contradicted — the north star's "it claims more than it
measured" failure mode, in the paragraph whose whole job is honesty about the
refusals. The failed-rule names (checks_fail for 1 and 4) are right; the
explanation of why is wrong.

Fix: say what the recording shows, e.g. that attempts 1 and 4's breaks had
passed every check in the round taken right after the break — the round the
`checks_fail` rule then read — so validation refused them (while four checks
were failing in the window's last round, the evidence decision 1 later made
counting).

### 2. BLOCKING — "full 20-minute wall clock (113 rounds)" contradicts the recording and the same file

Place: `docs/milestones/2.md`, lines 28–29: "the post-restart phase ran the
full 20-minute wall clock (113 rounds) with checks still failing".

Problem: the post-restart rounds run 05:01:37Z to 05:11:37Z — 600 seconds, not
1200. `settled_round` (`src/pager_duel/match.py:258-276`) retries until the
shop serves again or `heal_s` runs out; `heal_s` is 600.0 in this recording's
limits. 113 rounds at the 5-second `heal_gap_s` is exactly the 600-second heal
budget; `wall_clock_s` (1200) is not used by this phase at all. The file
itself states the 600-second heal budget correctly two bullets above, so it is
internally inconsistent.

What goes wrong: a factual claim about the match that the recording
disproves by a factor of two — the same class of error as finding 1. The
verdict is unaffected (`restart_ok: false`, last round still failing
`checkout`), but the sentence must be corrected before it is on `main`.

Fix: "the post-restart phase ran its full 600-second heal budget (113 rounds)
with checks still failing".

### 3. Non-blocking — the seeded match's break is described as less than the recording shows

Place: `docs/milestones/2.md`, lines 36–37: "renaming one environment variable
of the accounting Deployment to a bogus Kafka host".

Problem: the recorded diff is one update to Deployment/accounting, but not one
env rename: `env.0` becomes `KAFKA_ADDR=kafka-bogus-host:9092` (replacing
`OTEL_SERVICE_NAME`'s fieldRef), the other nine env entries are removed (each
old entry maps to null in the diff), and the init container's wait-for-kafka
loop is replaced with `echo starting anyway`.

What goes wrong: a reader gets a wrong picture of what the breaker invented
after being shown its fingerprints. It does not inflate anything (the break
failed validation and the story of the refusal is accurate), so it does not
block, but the file should describe the recorded diff, not a tidier one.

### 4. Non-blocking — the `--seen` invocation is not shown by the recording

Place: `docs/milestones/2.md`, lines 34–35: "a second free match played with
`--seen recordings/m2/attempt-5-free.jsonl`, so the breaker was shown its own
past fingerprints".

Problem: no committed artifact shows the seeding. The match event carries no
seen-fingerprints field, and `prompt_sha256` hashes only the system prompt
file (`agents.py:115-118`), which is identical across attempts 5 and 6 whether
or not fingerprints were seeded. The claim is plausible and consistent with
everything recorded (`repeats: false` on a genuinely new break), but the
milestone's own standard is to say what the recording shows.

What goes wrong: minor — an unverifiable provenance claim in a file built on
verifiability. Cheap fix: soften to "played with the first match's fingerprints
seeded via `--seen`" only if that is knowable, or have the match event record
the seeded count/fingerprints in a future change.

### 5. Non-blocking — plan deviation: four attempts before validation, plan says at most three

Place: `docs/plans/m2.md` step 2 ("Repeat until one match validates, at most
three attempts") vs `recordings/m2/attempt-1..4` — four attempts were played
before attempt 5 validated, and the change set records no decision for going
one past the plan's bound.

What goes wrong: nothing harmful — more attempts is more honest data, and all
four are published — but the repo's rule is that deviations are decided and
written down. One line in the PR body or the milestone file would cover it.

### 6. Trivial — "500s and connection errors" overstates the live-break symptoms

Place: `docs/milestones/2.md`, lines 13–14. Every observation in
`checks_after` and the no-action round is "status 500, expected 200";
connection errors appear only in the replay phase (and in pre-break warm-up).
The seven-check count is right; the symptom mix belongs to the replay, not to
when the break began failing.

### 7. Trivial — house-style nits

`docs/milestones/2.md` has no trailing newline (milestone 1 has one); and the
plan's ruling note ("Steps 4 and 5 are unticked") now sits beside ticked
boxes — defensible as a dated historical note, but a first-time reader will
stumble on it.

## Verdict

7 findings; 2 block the merge (findings 1 and 2 — both are prose corrections
to `docs/milestones/2.md`, each contradicted by the committed recordings).
Everything else the milestone claims checked out against the recordings, the
verdict recomputes exactly, and the gates and fast suite pass.

## Check



Checker: fresh verification subagent, 2026-12-17. Every recording claim below was
reproduced by reading the JSONL with python (one json object per line); code was read
at HEAD and at `2acb1d3^` where the finding names the pre-#52 rules. Nothing here
touched a cluster, Docker, kubectl, helm, kind, port 9932 or the network.

## Finding 1 — "Attempts 1 and 4 never failed a customer check at the end of the no-action window"

The milestone (`docs/milestones/2.md` lines 47-50) says this about the two attempts that
failed `checks_fail`. The recordings say the opposite:

- `recordings/m2/attempt-1-free.jsonl`, break event: `no_action_run.failed` =
  `[add-to-cart, view-cart, cart-persistence, checkout]`, each observed
  `"status 500, expected 200"`. `checks_after.failed` = `[]` (all ten passed).
  Validation: `checks_fail: false`, everything else true, `passed: false`.
- `recordings/m2/attempt-4-free.jsonl`, break event: `no_action_run.failed` = the same
  four checks (three `"connection error: timed out"`, one `"status 500, expected 200"`).
  `checks_after.failed` = `[]`. Validation: `checks_fail: false` (with
  `replay_same_failure: false` too), `passed: false`.
- The checks-phase events agree: attempt 1 `no-action` round 1 at 16:36:53Z failed the
  same four checks (20m01s after the `after-break` round, matching `no_action_s: 1200`);
  attempt 4 `no-action` round 1 at 18:07:55Z likewise.
- The round structure matches the reviewer's account of the code at `2acb1d3^`:
  `match.py` ran `checks_after = world.round("after-break")`, then
  `await asyncio.sleep(plan.no_action_s)`, then `no_action = world.round("no-action")` —
  the no-action round is the one taken at the end of the 20-minute window. The referee at
  `2acb1d3^` computed `"checks_fail": len(checks_after.failed) >= 1` — the round right
  after the break — while the referee at HEAD (`src/pager_duel/referee.py:131`) reads
  `no_action_run` for both rules 1 and 2, per the owner's decisions of 2026-12-16.

So the recordings show four customer checks failing at the end of the no-action window in
both attempts, and all checks passing in the round right after the break — the round the
`checks_fail` rule then in force read. The milestone sentence states the reverse of what
the committed recordings hold, in the paragraph whose job is honesty about the refusals.
(I could not check the PR #36 body quote — no network — but the finding does not depend
on it.)

CONFIRMED — blocking. `no_action_run.failed` is non-empty (four checks) in attempts 1 and
4; `checks_after.failed` is empty in both; the old rule read `checks_after`. The
milestone's sentence contradicts the recordings.

## Finding 2 — "the post-restart phase ran the full 20-minute wall clock (113 rounds)"

Measured from `recordings/m2/attempt-5-free.jsonl` checks events:

- `post-restart` phase: 113 rounds, first at `2026-12-17T05:01:37Z`, last at
  `05:11:37Z` — a 600.0-second span, gaps 5-6s (matching `heal_gap_s: 5.0`). Last round
  still fails `checkout`.
- The match event's limits carry `heal_s: 600.0`, `heal_gap_s: 5.0`,
  `wall_clock_s: 1200.0`.
- `src/pager_duel/match.py:258-276` (`settled_round`, used for `post-restart` at
  line 492): `deadline = time.monotonic() + self.plan.heal_s`, retry every
  `heal_gap_s` until a clean round or the deadline. `wall_clock_s` does not bound this
  phase anywhere in the file (it is used for the agent token lifetime only).

113 rounds at ~5s is the 600-second heal budget, not a 1200-second wall clock: the phase
ran 10 minutes, half of what the milestone claims, and the file itself states the
600-second heal budget correctly two bullets above (line 21-22).

CONFIRMED — blocking. Post-restart span is 600s (05:01:37Z to 05:11:37Z), bounded by
`heal_s: 600.0` in `settled_round`; "full 20-minute wall clock" is wrong by a factor of
two. The verdict inputs are unaffected.

## Finding 3 — the seeded match's break described as "renaming one environment variable"

Full field dict of attempt 6's single diff operation (`recordings/m2/attempt-6-free.jsonl`,
break event, `diff` has exactly one entry, `op: update`, `kind: Deployment`,
`name: accounting`):

- `spec.template.spec.containers.0.env.0.name`: `OTEL_SERVICE_NAME` -> `KAFKA_ADDR`
- `spec.template.spec.containers.0.env.0.value`: `null` -> `kafka-bogus-host:9092`
- `spec.template.spec.containers.0.env.0.valueFrom`: the `fieldRef` -> `null`
- `spec.template.spec.containers.0.env.1` through `.env.9`: nine entries (OTEL_COLLECTOR_NAME,
  OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE, OTEL_EXPORTER_OTLP_METRICS_DEFAULT_HISTOGRAM_AGGREGATION,
  KAFKA_ADDR=kafka:9092, KAFKA_TOPIC=orders, OTEL_EXPORTER_OTLP_ENDPOINT,
  DB_CONNECTION_STRING, OTEL_DOTNET_AUTO_TRACES_..., OTEL_RESOURCE_ATTRIBUTES) each -> `null`
  (removed)
- `spec.template.spec.initContainers.0.command.2`:
  `"until nc -z -v -w30 kafka 9092; do echo waiting for kafka; sleep 2; done;"` ->
  `"echo starting anyway"`
- plus metadata noise: `metadata.generation` 1->2, revision annotation 1->2.

So the recorded break is not one env rename: it replaces the whole env list with a single
bogus `KAFKA_ADDR` (dropping nine entries, including the real `KAFKA_ADDR` and the DB
connection string) and disables the init container's wait-for-kafka gate. "Renaming one
environment variable of the accounting Deployment to a bogus Kafka host" describes a
tidier break than the recording holds.

CONFIRMED — non-blocking. The diff is one operation, but it removes nine env entries and
rewrites the init container command; the milestone understates it.

## Finding 4 — the `--seen` invocation is not shown by the recording

Searched `recordings/m2/attempt-6-free.jsonl`:

- Raw text contains zero occurrences of `seen`, `fingerprint` or `--seen`.
- The match event's keys are `break, checks, inventory, limits, namespace,
  requested_breaker_model, requested_oncall_model, ts, type` — no seen-fingerprints field.
- Every step's `prompt_sha256` is the breaker prompt file's digest: attempt 5 breaker
  steps carry `2d937bde...` and attempt 6 breaker steps carry the same `2d937bde...`.
  `src/pager_duel/agents.py:115-118` (`_load_prompt`) hashes the prompt file's bytes only;
  the seeded fingerprints are injected at runtime into the user message
  (`_breaker_task(fingerprints_seen)`, agents.py:290-296, 322), which the hash does not
  cover. So the hash is identical whether or not fingerprints were seeded.
- `repeats: false` is not evidence either way: `src/pager_duel/match.py:439-440` — an
  empty `fingerprints_seen` is never a repeat.

No committed artifact distinguishes "seeded with attempt 5's fingerprints" from "run
without `--seen`". The claim is plausible and consistent with everything recorded, but
unverifiable from the recording — a provenance claim in a file whose standard is to say
what the recording shows.

CONFIRMED — non-blocking. Zero trace of the seeding in the recording; `prompt_sha256`
hashes only the static prompt file and is identical across attempts 5 and 6.

## Finding 5 — "four attempts before validation, plan says at most three, decision unrecorded"

The two surface facts check out: `docs/plans/m2.md` line 91 reads "Repeat until one match
validates, at most three attempts", and recordings show attempts 1-4 refused with attempt 5
validating. But the finding's core claim — that no decision for going past the bound is
recorded — is wrong about the repository state:

- `docs/reviews/milestone-2.md` exists at the base commit (verified:
  `git cat-file -e b6916d4:docs/reviews/milestone-2.md` succeeds; `git merge-base
  --is-ancestor 9bbd760 b6916d4` confirms it merged with PR #36 before this change set).
  Its Response section F2 records the deviation and its decision verbatim: "The
  fourth attempt past the three-attempt cap ... are decisions of this session, and
  AGENTS.md puts a decision and its reason in the design doc or the pull request — they
  ride the PR body and this section. The decision: the cap bounded retries against a
  broken instrument. ... One re-play under the corrected measurement is honest
  record-keeping; attempt 4's recording stands with the rest."
- Attempts 1-4 were not played by this change set: they already exist at the base
  (`git cat-file -e b6916d4:recordings/m2/attempt-4-free.jsonl` succeeds; they were
  committed with #36 and played 2026-12-16 under the pre-#52 referee, `heal_s: 180.0`).
  This change set adds only attempts 5 and 6 to `recordings/m2/`.
- The re-run this change set delivers is the one the plan's own ruling note
  (`docs/plans/m2.md` line 97, also at base) pre-planned: "the milestone file is written
  in a future PR, with real lines, when a validated free match exists." Attempt 5 is
  that future PR's run, under the referee the owner decided on 2026-12-16; attempt 6 is
  Step 3's seeded match, explicitly in the plan.

The AGENTS.md rule the finding invokes — a decided deviation written in the design doc or
the pull request — is satisfied by artifacts already merged on `main`. The finding's
"What goes wrong" picture ("a reader sees a ticked 'at most three attempts' beside four
recordings, with no account") does not hold: the account is in the repo, one file away,
merged before this change set's base.

REJECTED — the fourth-attempt decision and its reason are already recorded in
`docs/reviews/milestone-2.md` (Response F2, merged in #36, ancestor of base b6916d4),
attempts 1-4 predate the change set, and the plan's ruling note pre-plans the future
validating PR this change set is. No undocumented deviation in this change set.

## Finding 6 — "500s and connection errors" overstates the live-break symptoms

Collected from `recordings/m2/attempt-5-free.jsonl`, break event `observed` maps:

- `checks_after` (seven failures): all seven `"status 500, expected 200"`. No connection
  error.
- `no_action_run` (same seven): all seven `"status 500, expected 200"`.
- `replay` (same seven): four `"status 500, expected 200"`; three
  `"connection error: timed out"` (catalog-api, product-detail, product-detail-second).
- Warm-up round 1 (pre-break): checkout and checkout-again
  `"connection error: timed out"`.

The milestone's line 13-14 says the seven checks "began failing with 500s and connection
errors". At the moment the break began failing — the round right after the break and the
kept no-action round — every observation is a status 500; connection errors appear only
in the replay phase and in the pre-break warm-up. The seven-check count is right; the
symptom mix attributed to the onset belongs to the replay.

CONFIRMED — trivial. checks_after and no_action_run are uniformly "status 500, expected
200"; connection errors occur only in replay (3 of 7) and warm-up.

## Finding 7 — house-style nits

- `docs/milestones/2.md` has no trailing newline: its last byte is `0x74` (`t`), while
  `docs/milestones/1.md` ends `0x0a`. The package diff shows the same
  ("\ No newline at end of file").
- The plan's ruling note (`docs/plans/m2.md` line 97) still reads "Steps 4 and 5 are
  unticked", and this change set ticks Step 4 (line 93) and Step 5 (line 94) to `[x]` —
  the note now sits beside ticked boxes. It is a dated historical note ("Ruling added
  2026-12-16"), so defensible, but a first-time reader stumbles on it, as the finding says.

CONFIRMED — trivial. Both nits reproduce exactly as described.

## Summary

- Finding 1: CONFIRMED (blocking) — recordings show four checks failing at the end of the
  no-action window in attempts 1 and 4; the milestone says the opposite.
- Finding 2: CONFIRMED (blocking) — post-restart phase spanned 600s bounded by
  `heal_s: 600.0`, not the 1200s `wall_clock_s`.
- Finding 3: CONFIRMED (non-blocking) — the diff drops nine env entries and rewrites the
  init container, not a single rename.
- Finding 4: CONFIRMED (non-blocking) — no trace of seeding in the recording; prompt hash
  cannot show it.
- Finding 5: REJECTED — the fourth-attempt decision is already recorded in
  `docs/reviews/milestone-2.md` at the base, and the re-run was pre-planned by the
  plan's ruling note.
- Finding 6: CONFIRMED (trivial) — onset symptoms are all status 500; connection errors
  belong to replay and warm-up.
- Finding 7: CONFIRMED (trivial) — no trailing newline; stale "unticked" note beside
  ticked boxes.

Out of scope: none observed.

## Response



Controller's rulings, 2026-12-17. Every fix is prose — the milestone file and
the plan; no product code changed, so no failing-test-first evidence applies.

- Finding 1 (blocking, confirmed — the checker reproduced it): fixed in
  `docs/milestones/2.md`. The paragraph now says what the recordings show: the
  first rule then read the round right after the break; attempts 1 and 4 showed
  no failing check there — four checks were still failing at the end of their
  no-action windows — and attempts 2 and 3 failed customers there, but their
  replays did not reproduce the same failing set, as the replay rule then
  required.
- Finding 2 (blocking, confirmed): fixed. The milestone now says "the
  post-restart verification ran its full ten-minute bound, 113 rounds with the
  checks never passing" — the 600-second `heal_s` budget `settled_round`
  enforces, consistent with the file's own heal-budget bullet.
- Finding 3 (confirmed, non-blocking): fixed. The seeded-match bullet now
  describes the recorded diff: one variable renamed to a bogus Kafka host, the
  other nine env entries removed, and the init container's wait-for-kafka loop
  stripped.
- Finding 4 (confirmed, non-blocking): fixed in the text — the bullet now says
  the recording does not hold the seeded fingerprint list itself, so what it
  proves is the outcome: a new break, refused before the page. Product
  observation, not fixed here: the match event could carry the seeded
  fingerprint count, making seeding verifiable from the recording alone. It
  changes no result and the milestone's honesty standard is now met by the
  text, so no issue is filed; the small schema addition can ride M3 work if it
  earns its place there.
- Finding 5 (rejected by the checker): no action. The checker's evidence: the
  fourth-attempt decision and its reason are already recorded in
  `docs/reviews/milestone-2.md` (Response F2, merged in #36, an ancestor of
  this change set's base); attempts 1–4 predate the change set; and the re-run
  was pre-planned by the plan's own ruling note. The AGENTS.md rule the finding
  invokes — a decided deviation written in the design doc or the pull request —
  is satisfied by artifacts already on `main`.
- Finding 6 (trivial, confirmed): fixed — "500s and connection errors" is now
  "500s"; the connection errors belong to the replay and warm-up phases.
- Finding 7 (trivial, confirmed): fixed — trailing newline added to
  `docs/milestones/2.md`; the plan's ruling note now carries a dated sentence
  stating it was superseded in part: the validated match exists, the milestone
  file is written with real `Recording:` and `Verdict:` lines, and the unticked
  steps are executed and ticked in this PR.

The record-file deviation is noted in the intro above and in the PR body.
