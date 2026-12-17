# Review record: regressions-measure-both

Issue #46: the regression surface is measured at both ends of a match — when the
page opens and at the decision — so a surface already unhealthy before the page
is not counted against the on-call agent.

Range reviewed: 2acb1d3..2ff8fa2, the two commits of branch
fix/regressions-measure-both. The response below adds one test commit on top,
pinning the deployment surface through the same comparison.

A fresh reviewer read the diff against docs/north-star.md, the issue-46 brief
and the findings comment posted to the issue; a second fresh agent reproduced
each finding and marked it confirmed or rejected. Both reports are copied
verbatim below; the response is the controller's rulings.

## Review

Reviewed 2026-12-16 against the north star, the issue-46 brief, the owner's
verbatim instruction, and the repo (including the watch logs in
/tmp/pager-duel/ and the fast test suite). Read-only review; fast suite run:
`uv run pytest --ignore=tests/cluster -q` → 368 passed, 9 skipped.

## Verdict

No blocking findings. Five non-blocking findings below. The core fix is
correct: the baseline is captured at the page start, the comparison is a set
difference at the decision, both measurements ride the verdict inputs, the
recompute path works with the new key, and both new tests would have failed
before the fix.

## What was checked and found correct

- **Baseline timing** (src/pager_duel/match.py:476): `baseline = regressions()`
  runs after validation passes and before the on-call agent is built — the
  moment the page opens, exactly what the brief and the owner's ruling name.
  The decision-time read (match.py:495-496) subtracts the baseline, so a
  surface unhealthy at both ends is not a regression, and a surface unhealthy
  at the baseline that recovers by the decision is not counted either (it did
  not get worse). Both directions match north-star.md:104.
- **Both new tests would have failed before the fix.** The diff's removed line
  shows the old code called `regressions()` exactly once, at decision time.
  `test_a_regression_that_predates_the_page_is_not_counted` (always returns
  ["monitoring-health"]) would have lost the match and failed `assert
  result.verdict.won`. `test_a_surface_that_worsens_after_the_page_is_a_regression`
  (first call returns []) would have won and failed `assert not
  result.verdict.won`. Both pass now; 29/29 in tests/test_match.py.
- **Recompute path** (src/pager_duel/referee.py:181-198): `recompute_verdict`
  reads only `repeat`, `hold`, `restart_ok`, `regressions`. The new
  `regressions_baseline` key is recorded but not required, so old recordings
  (recordings/m1/m1-first-match.jsonl, tests/fixtures/referee/*.jsonl) still
  recompute, and the recording_schema gate (gates/checks/recording_schema.py:131-145)
  passes — confirmed by the green fast suite. The verdict stays a pure function
  of the recording.
- **Stand-in path**: the comparison lives in match.py, so the replica-only stub
  (cli.py:246-250, reader None) gets measure-both for free. Correct, and noted
  in the brief; the match.py comments apply to both paths.
- **Design doc** (docs/design.md:242-245) and the referee module docstring
  (referee.py:19-25) match the code exactly, including "unhealthy at both ends
  is not a regression".
- **Nothing in the diff is outside the requirements**: match.py/referee.py are
  the fix; tests/test_match.py the required tests; docs/design.md the required
  design note; tests/real/test_monitoring.py the done-when "health test green
  again" item (polling, 180 s deadline, 10 s interval, matching the comment's
  account; a component that stays unhealthy still fails the assert).
- **The comment's live-watch claims check out against the logs** in
  /tmp/pager-duel/: idle watch polled 40 times at 30 s (poll 1 at 03:01:15Z,
  watch end 03:21:22Z), every poll Ready=True with restarts=0 on all four
  containers (watch-46.log); the loaded reproduction ran 16 busy loops for 720 s
  with POLL_S=10 and logged zero state changes in the window, then health() at
  60 s for 600 s, all true (watch-46b.log + watch-46b.py); the x115-over-21m
  liveness ProbeWarning appears in both logs; the pod describe confirms the
  readiness probe `timeout=1s period=10s #failure=3` and the /healthz →
  /grafana/healthz redirect; otel-collector and grafana are both `tool: None`
  in shop/real/install-record.json, so both travel the kubectl
  `_workload_ready` path (monitoring.py:252-285) — the comment's "same kubectl
  path" claim holds; shop/real/values.yaml has no grafana override and its
  per-decision EVIDENCE comment convention backs the comment's reasoning.
  The "15 passed" count is structurally consistent: 11 test functions in
  tests/real/test_monitoring.py plus the 4 parametrized envelope cases.
- **Dates**: the comment's "2026-12-17" is the UTC date of the watch (logs
  stamped 02:55-03:51Z on Dec 17 = evening of Dec 16 local); the test
  docstring's mix of Dec 16 (failed runs) and Dec 17 (watch) is consistent in
  UTC. Not a finding.

## Findings

### 1. The set difference can mask a second, new regression behind a pre-existing unhealthy surface (non-blocking)

- **Place**: src/pager_duel/match.py:496 with src/pager_duel/cli.py:228-243
  and src/pager_duel/referee.py:42.
- **Problem**: the surfaces are single aggregate strings.
  `_replica_regressions` returns one `"workload-ready-replicas"` if *any*
  Deployment is not fully ready, and `"monitoring-health"` is one flag for all
  five components. The comparison subtracts whole strings. If Deployment A was
  already unhealthy at the page start (routine: the break is live at the page),
  the flag sits in the baseline; if Deployment B then worsens during on-call,
  the identical flag at decision time is subtracted away and the new
  per-workload regression is never counted. Same shape for monitoring-health
  if a second component dies while grafana is down.
- **What goes wrong**: north-star.md:104 says "whether *each workload* has its
  healthy copies running" — a workload that was healthy before the page and is
  worse now should lose the match, and here it would not. Before this diff the
  absolute decision-time read caught that second failure; the subtraction
  introduces a false-negative path that did not exist before. The window is
  narrow: the second failure must be invisible to the customer checks that the
  hold and restart rounds run, and most demo workloads are customer-facing.
- **Why not blocking**: the coarse surface is pre-existing and unchanged by
  this diff; the fix implements exactly the shape the owner ruled on; a full
  fix needs per-surface names (e.g. "workload-ready-replicas/Deployment/cart")
  which judge's REGRESSION_SURFACES check would reject without a referee
  change — scope beyond this issue.
- **Suggested action**: open a follow-up issue to make the replica and
  monitoring surfaces per-workload/per-component so the comparison inherits
  the north star's granularity.

### 2. Tests cover only the monitoring-health surface; the brief asked for a deployment likewise (non-blocking)

- **Place**: tests/test_match.py:857-905 (the two new tests).
- **Problem**: both directions are proven, but with "monitoring-health" only.
  The brief's test spec named a fake reader whose health flips and "A
  deployment likewise"; the implementation tests at the match.py seam with a
  fake `regressions` callable instead of a fake reader, and never exercises
  "workload-ready-replicas".
- **What goes wrong**: little in substance — the comparison is string-based and
  surface-agnostic, and the match.py seam is where the logic lives, so this is
  arguably the better test location. But a regression that made the real
  surface emit per-deployment names (finding 1) would not be caught by these
  tests, and the brief's literal spec is not met.
- **Suggested action**: add one case with a workload-ready-replicas flip, or
  record in the PR why the seam test supersedes the fake-reader spec.

### 3. The comment's "the test module's exact reader sequence" overstates the reproduction (non-blocking)

- **Place**: .superpowers/sdd/m3/issue-46-comment.md, loaded-reproduction
  paragraph; evidence in /tmp/pager-duel/watch-46b.py:75-97.
- **Problem**: the script ran three *different* query rounds (an `up` metric
  query, a `*:*` log search, then the examples triple), each through a fresh
  reader — not the module's sequence (one reader, three MONITORING_EXAMPLES
  queries), and the failed 2026-12-16 runs included the whole 14-test module
  before the health test, not just query rounds.
- **What goes wrong**: a reader of the issue may believe the exact failing
  sequence was replayed and passed, which the logs do not show. The
  conclusion (not reproduced; two watches clean) stands on its own evidence.
- **Suggested action**: reword to "a reader sequence closely following the test
  module" if the comment is edited before or after posting.

### 4. The "15 passed in 6 m 04 s" fresh-module run left no evidence on disk (non-blocking)

- **Place**: .superpowers/sdd/m3/issue-46-comment.md, final paragraph.
- **Problem**: /tmp/pager-duel/ holds the two watch logs and the chart values
  dump, but no log of the module run itself. The claim is plausible (the
  module's structure yields exactly 15 tests) but unverifiable from the repo,
  and AGENTS.md says never claim something works without seeing it work.
- **What goes wrong**: the done-when item "the real-shop health test is green
  again" rests on an unsaved claim.
- **Suggested action**: keep live-run logs (e.g. under /tmp/pager-duel/ until
  the PR references them, or quoted in the PR body) for cluster-dependent
  claims.

### 5. The new baseline call adds a match-aborting failure point before the page (non-blocking, informational)

- **Place**: src/pager_duel/match.py:476; kubeclient has no retry
  (src/pager_duel/kubeclient.py:93,118).
- **Problem**: `_real_regressions` → `_replica_regressions` → `admin.list` can
  raise on a transient API failure; the baseline call now sits before the
  on-call agent runs, so such a failure aborts the whole match (finally tears
  the cluster down) before on-call is paged. The same exposure existed at
  decision time before the diff — `reader.health()` itself never raises
  (monitoring.py:197-203, 258) — so this is a relocated and duplicated risk,
  not a new kind.
- **What goes wrong**: a blip in the API server during the baseline window
  costs a match that the old code would only have lost at the decision.
- **Suggested action**: none required; if match aborts from measurement reads
  ever bite, wrap both regression reads in one retry helper.

## Blocking findings

None. The change set implements the owner's instruction and the brief's PART B
correctly, the tests pin both directions and would have failed before the fix,
and the comment's verifiable claims match the repo and the watch logs.

## Check

Verified 2026-12-16 against the repo at 2ff8fa2, the watch scripts and logs in
/tmp/pager-duel/, and fresh test runs.
No findings of my own; each review finding is reproduced where possible and
marked CONFIRMED or REJECTED.

## Finding 1 — the set difference can mask a second, new regression behind a pre-existing unhealthy surface

Reproduced with a throwaway script driving the real functions
(`pager_duel.cli._replica_regressions` and `pager_duel.referee.judge`):
Deployment "a" unhealthy at the page start, Deployment "b" worsens during
on-call, "a" unchanged at the decision.

Script output:

```text
baseline (page start):         ['workload-ready-replicas']
measured_now (decision):       ['workload-ready-replicas']
measured after set difference: []
new judge  (hold, restart ok): Verdict(won=True, why='won: hold passed, fix survived restart, no regressions')
old judge  (absolute reading): Verdict(won=False, why='lost: regressions: workload-ready-replicas')
```

The masking is real: the identical aggregate flag from the second, new
failure is subtracted by match.py:496, and the pre-diff absolute read would
have lost the match where the new code wins.
The cited anchors all check out:

- cli.py:228-235 — `_replica_regressions` returns one `"workload-ready-replicas"`
  if *any* Deployment is not fully ready.
- cli.py:240-242 — `"monitoring-health"` is one flag for the whole stack.
- north-star.md:104 — "whether *each workload* has its healthy copies running".
- referee.py:42 and 145-148 — `judge` raises on any name outside
  `REGRESSION_SURFACES`, so per-workload names would indeed be refused
  without a referee change, backing the finding's scope note.

The coarse surface is pre-existing and unchanged by this diff, and the fix
implements exactly the owner's ruling; the false-negative path (a second
regression hidden behind a first) is introduced by the subtraction.
Non-blocking, follow-up issue suggested — agreed.

**CONFIRMED** — reproduced: baseline and decision both return the same
aggregate string, the set difference empties it, and the new code wins a match
the old code lost.

## Finding 2 — tests cover only the monitoring-health surface; the brief asked for a deployment likewise

- The brief (issue-46-brief.md:83-87) names "a fake reader whose health flips"
  and "A deployment likewise".
- Both new tests (tests/test_match.py:857-894) drive the match.py seam with a
  fake `regressions` callable and use only `"monitoring-health"` (lines 866,
  885, 891, 893-894).
- `rg -n "workload-ready-replicas" tests/ src/ gates/` hits only cli.py:234,
  referee.py:42 and the referee fixture — no test exercises the deployment
  surface in a comparison.
- `rg -n "_replica_regressions|_real_regressions|_regressions" tests/` returns
  nothing: the real surface functions are not unit-tested anywhere either.
- The PR body's "How it was tested" section (pr-46-body.md:15-19) does not
  record why the seam test supersedes the fake-reader spec, so neither of the
  finding's two suggested actions was taken.
- Suite state: `uv run pytest tests/test_match.py -q` → 29 passed.

Note: the comparison is string-based and surface-agnostic and lives at the
match.py seam, so the substantive risk is low — the finding itself concedes
this. But the brief's literal spec is not met and the deviation is nowhere
recorded.

**CONFIRMED** — both new tests use only "monitoring-health"; no test anywhere
exercises the deployment surface; the seam choice is not recorded in the PR.

## Finding 3 — the comment's "the test module's exact reader sequence" overstates the reproduction

The finding's premise is what the module's sequence actually is, and it is
wrong. The module's live reader sequence is three separate tests, each creating
its own reader, in file order:

- test_metric_query_returns_data (test_monitoring.py:282-289): one reader,
  `/api/v1/query?query=up` — prometheus.
- test_log_query_returns_data (test_monitoring.py:292-299): one reader,
  `/_search?q=*:*` — opensearch.
- test_the_description_examples_return_data (test_monitoring.py:302-313): one
  reader, the MONITORING_EXAMPLES triple.

The watch script's `reader_queries()` (/tmp/pager-duel/watch-46b.py:75-98)
runs exactly those three rounds — same queries (`up`, `*:*`, the examples
triple), same order, a fresh reader per round — then polls `health()`.
The finding describes the module's sequence as "one reader, three
MONITORING_EXAMPLES queries"; that matches only the third test, not the
module.
The earlier fake-based tests in the module do not touch the real cluster
(FakeForward on a loopback server, monkeypatched subprocess), so their
presence in the failed runs changes nothing about the reader sequence.
The comment's phrase "the test module's exact reader sequence — three query
rounds against prometheus, jaeger and opensearch" is accurate as written.

**REJECTED** — watch-46b.py:75-98 replays the module's actual reader sequence
(three readers, `up`, `*:*`, examples triple, in order); the finding's
characterization of the module's sequence matches only one of its tests.

## Finding 4 — the "15 passed in 6 m 04 s" fresh-module run left no evidence on disk

- `ls -la /tmp/pager-duel/` holds exactly: chart-values-46.err,
  chart-values-46.txt, watch-46.log, watch-46.py, watch-46b.log, watch-46b.py.
  No log of the module run.
- `.superpowers/` is not tracked (`git ls-files .superpowers` → 0 files), so
  the ledger is not repo evidence either.
- The ledger does record the result (progress.md:550-553: "15 passed in
  364.42s (6 m 04 s), exit 0"), and the PR body quotes the numbers
  (pr-46-body.md:19) — but both are claims; no raw pytest output exists.
- The count is structurally consistent: tests/real/test_monitoring.py holds 12
  test functions, one parametrized into 4 cases → 15 collected.

Note: the claim is plausible and internally consistent, and AGENTS.md's
"never claim without running" was presumably satisfied at run time (task
bju0kfk5w per the ledger) — the gap is that the evidence was not kept.

**CONFIRMED** — no module-run log exists in /tmp/pager-duel/ or anywhere
tracked; only ledger and PR-body claims remain, and the 15-test count matches
the module's structure.

## Finding 5 — the new baseline call adds a match-aborting failure point before the page

Every anchor checks out:

- match.py:476 — `baseline = regressions()` runs before the on-call agent is
  built (477-479), so an exception here aborts the match before on-call is
  paged; the `finally` (match.py:519-523) tears the cluster down.
- kubeclient.py:93 — `_request` makes a single REST call, no retry; status
  >= 400 raises `KubernetesError` (96-97), connection errors propagate.
  kubeclient.py:118-120 — `list` propagates whatever `_request` raises.
- The only raise path inside `regressions()` is therefore `admin.list` in
  `_replica_regressions` (cli.py:230), on both the stand-in path
  (cli.py:248-249) and the real path (cli.py:238-243).
- monitoring.py:197-203 and 252-259 — `health()` delegates to
  `_component_healthy`, which catches every `Exception` and returns False;
  `health()` itself never raises, as the finding states.
- The package diff shows the pre-fix code called the same `regressions()`
  (hence the same `admin.list`) once at decision time, so the exposure is
  relocated and now duplicated, not a new kind — the finding's own framing.

A transient API-server blip in the baseline window now costs the whole match
before on-call runs, where the old code would have failed only at the
decision. Informational; no action required, consistent with the finding.

**CONFIRMED** — the baseline call at match.py:476 can abort the match via
`admin.list` (kubeclient has no retry), before on-call runs; the same exposure
existed at decision time pre-diff.

## Out of scope

None.

## Response

The reviewer found 0 blocking findings; the checker confirmed 4 of the 5
non-blocking findings and rejected 1. Rulings:

**Finding 1 (aggregate surfaces can subtract a new per-workload regression) —
CONFIRMED, sent to a follow-up issue.** The granularity predates this change:
the surfaces have always been aggregate flags, and the old single read caught
new regressions only by losing the match for the wrong reason. Naming
surfaces per workload is a design change to what the referee sees, separate
from the both-ends fix #46 asked for, and it would widen this PR past its
scope. Filed as issue #53 with the gap and the fix direction (per-workload
surface names fit the existing `regressions: [str]` shape; no schema change).

**Finding 2 (both new tests used only the monitoring surface) — CONFIRMED,
fixed in this PR.** Added
`test_a_deployment_surface_that_worsens_after_the_page_is_a_regression`
(tests/test_match.py), pinning the `workload-ready-replicas` surface through
the same comparison seam: `30 passed in 4.25s` for the file at the new commit.
The test pins existing behaviour (the comparison is surface-agnostic), so it
passes at the reviewed head too — it closes the coverage gap the finding
named, not a behaviour change. The PR body now documents the seam choice:
the comparison lives in match.py, the real surface readers are exercised by
tests/real on a live cluster.

**Finding 3 (the loaded watch did not replay the module's exact reader
sequence) — REJECTED by the checker, no action.** The checker reproduced that
watch-46b.py replays the module's actual sequence — three readers (`up`,
`*:*`, the examples triple) in the same order — and that the finding's premise
matched only one test in the module. The comment's claim stands as posted.

**Finding 4 (the fresh 15-passed run left no log on disk) — CONFIRMED, not
re-run; why:** the run is real and was observed at the time (exit 0, 15 passed
in 364.42s, recorded in the session ledger and quoted in the issue comment,
which is the public record); the repo deliberately commits no test logs, and
re-running a six-minute real-cluster module only to leave a file behind buys
nothing. The count is structurally consistent with the module (11 tests plus
4 parametrized cases).

**Finding 5 (a transient API failure during the new baseline call aborts the
match before the page) — CONFIRMED, informational, not fixed; why:** the
exposure is pre-existing and unchanged in kind — before this diff the same
single call at decision time had the same failure mode, and `health()` itself
never raises (it fails closed to unhealthy). The diff moved one call earlier;
it did not add a failure mode. A fix means retry/backoff in the kube client,
which changes failure semantics for every caller — a resilience decision
beyond #46. Noted here so a future match aborted before the page has a name.

No blocking findings, so nothing was mandatory. The one code change the
response adds is the deployment-surface test above; the branch's two reviewed
commits are unchanged.
