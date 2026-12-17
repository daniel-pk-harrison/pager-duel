# Review record: regression-surface-names

Issue #53: the regression surfaces name the workload or component that
worsened (`workload-ready-replicas:adventure`, `monitoring-health:grafana`)
instead of one aggregate flag per surface, so the both-ends comparison from
#46 cannot subtract away a new regression on an item that differs from the
one already unhealthy at the page.

Range reviewed: 0c8f238..2070205, the single commit of branch
fix/regression-surface-names.

A fresh reviewer read the diff against docs/north-star.md and the issue-53
brief; a second fresh agent reproduced each finding and marked it confirmed
or rejected. Both reports are copied verbatim below; the response is the
controller's rulings.

## Review

Scope: commit 2070205 against base 0c8f238, reviewed against
`.superpowers/sdd/m3/issue-53-brief.md`, `docs/north-star.md` (section 4,
the verdict rules) and the repo. Read: the full package diff,
`src/pager_duel/cli.py`, `src/pager_duel/match.py`, `src/pager_duel/referee.py`,
`src/pager_duel/tools.py`, `src/pager_duel/monitoring.py`,
`gates/checks/recording_schema.py`, the three changed test files,
`tests/fixtures/referee/regression.jsonl`, `recordings/m1/m1-first-match.jsonl`,
the m2 recordings, `docs/design.md` and `shop/standin/manifests.yaml`.

## What was checked and held up

- **The both-ends comparison is honest at item granularity.** `replica_regressions`
  (`src/pager_duel/cli.py:228`) names every unready Deployment
  (`workload-ready-replicas:<name>`) and `real_regressions`
  (`src/pager_duel/cli.py:243`) names every unhealthy monitoring component
  (`monitoring-health:<component>`). The match's subtraction
  (`src/pager_duel/match.py:496`, `[item for item in measured_now if item not in baseline]`)
  now works per item: deployment A already-unhealthy at the page and deployment B
  newly-unhealthy at the decision produce baseline `{…:A}` and measured `{…:A, …:B}`,
  so B survives the comparison. That is exactly the miss the issue reported.
- **judge validates every name that reaches a recording.** `judge`
  (`src/pager_duel/referee.py:150-156`) checks the part before the first colon
  against `REGRESSION_SURFACES` and raises `ValueError` on anything else.
  In `match.py` `judge` runs at line 497 before the verdict event is emitted
  at line 498, so a bad name raises before anything is recorded; on recompute,
  `recompute_verdict` (line 206) feeds every recording's `regressions` through
  the same judge, and the recording_schema gate recomputes every committed
  recording's verdict (`gates/checks/recording_schema.py:131-148`).
- **Bare names still validate.** `"...".split(":", 1)[0]` maps a bare name to
  itself, so old bare names pass. Pinned two ways: `test_judge_accepts_per_item_surface_names`
  asserts a bare `monitoring-health` still reaches the verdict, and the fixture
  `tests/fixtures/referee/regression.jsonl` holds the bare name
  `workload-ready-replicas` and recomputes (test_referee.py:113, in the passing
  suite). The only committed recording holding a verdict,
  `recordings/m1/m1-first-match.jsonl`, has `regressions: []`, so it recomputes
  either way; the m2 recordings hold no verdict events.
- **Tests fail before the fix.** Verified by running the base referee against the
  new test inputs: base judge raises
  `unknown regression surface 'monitoring-health:grafana'`, so
  `test_judge_accepts_per_item_surface_names` fails on the base. The base cli has
  only `_replica_regressions` returning the aggregate flag, so the new
  `test_replica_regressions_name_each_unready_deployment` and
  `test_real_regressions_name_each_unhealthy_component` (which call the public
  `cli.replica_regressions` / `cli.real_regressions`) fail on the base too.
  The `test_match.py` changes are renames of the injected lambda's return values;
  they pin the item form end-to-end (comparison, `regressions`,
  `regressions_baseline`, verdict `why`) but passed on the base as well — the
  fail-before evidence lives in the referee and cli tests, which is where the
  behavior changed.
- **Stand-in path consistent.** `_regressions` with `reader is None`
  (`src/pager_duel/cli.py:250-254`) returns the same per-item
  `replica_regressions`, so the naming shape is shared and no monitoring
  measurement is added to the stand-in. Nothing else references the old private
  names; `tests/cluster/` and `site/` contain no references to the surface names.
- **design.md matches the code.** The new Judge-paragraph lines name
  `workload-ready-replicas:adventure` and `monitoring-health:grafana` and state
  the hiding rationale, matching the implementation and the issue reference.
- **Nothing in the diff is outside the brief.** The `KubeClient` protocol import
  and the drop of the underscore prefixes exist to let the tests inject fakes at
  the cluster boundary; the fakes implement the full `tools.KubeClient` /
  `tools.MonitoringReader` protocols and assert the surface makes no other call.
  `regressions` stays `list[str]`; no schema or gate change.
- **Evidence run:** `uv run pytest --ignore=tests/cluster -q` → 373 passed,
  9 skipped. `uv run python gates/run.py` → all three gates pass.
  `uv run ruff format --check`, `uv run ruff check`, `uv run pyright` → clean.

## Findings

1. **Degree of worsening is still invisible (non-blocking).**
   Place: `src/pager_duel/match.py:496` (with the item naming in
   `src/pager_duel/cli.py:228-246`).
   Problem: the comparison subtracts item *names*, so it measures presence vs
   absence of unhealthiness, not how bad. An item unhealthy at the page that is
   *more* unhealthy at the decision (a Deployment at 1/3 ready becoming 0/3, a
   component degrading further) carries the same name at both ends and is
   subtracted away.
   What goes wrong: a match can be won while a surface that was already broken
   got worse during on-call — arguably "now worse" under the north star's rule.
   Why non-blocking: the issue's confirmed miss was the name-level hiding, which
   this fixes; degree comparison is a strictly larger change (the surfaces would
   need to carry a value, not just a name) and the brief scopes the fix to
   naming. Worth a follow-up issue.

2. **judge accepts empty or doubled item suffixes (non-blocking).**
   Place: `src/pager_duel/referee.py:151`.
   Problem: `name.split(":", 1)[0]` accepts `"monitoring-health:"` (empty item)
   and `"monitoring-health:a:b"` (colon inside the item) as valid.
   What goes wrong: nothing at runtime — these names can only be produced by the
   orchestration itself, the unknown-surface guard still fires on real typos, and
   the measurement code in `cli.py` cannot produce either form. A stricter check
   (non-empty item, single colon) would only harden against a future caller.
   Non-blocking: cosmetic.

3. **The brief's stand-in premise is inaccurate, the code is fine (non-blocking).**
   Place: brief constraint "The stand-in world has no Deployments" vs
   `shop/standin/manifests.yaml` (two `kind: Deployment` entries) and
   `src/pager_duel/cluster.py:16` (the stand-in installs those manifests).
   Problem: the stand-in does have Deployments, so its replica surface is not
   guaranteed empty.
   What goes wrong: nothing — the pre-change aggregate code also listed stand-in
   Deployments, so behavior is unchanged and the brief's actual requirement
   ("the stand-in path stays consistent", "only the naming shape is shared")
   holds. Noted so the next reader does not trust the brief's premise.
   Non-blocking: a documentation inaccuracy in the brief, not in the diff.

## Blocking findings

None. No blocking findings: the fix closes the reported miss, validation and
backward compatibility hold, the tests fail before and pin after (verified),
and the fast suite, gates, lint and types are green.

## Check

Scope: verify the three findings in `issue-53-review.md` against the change
set in `review-53-package.txt` (base 0c8f238, head 2070205), reproducing each
where possible. No findings added. All runs read-only against the repo;
the one scratch snippet lived in `/tmp/pager-duel/verify-53-check/` and is
deleted.

## Finding 1: degree of worsening is still invisible

Claim: `match.py:496` subtracts item *names*, so a Deployment that was already
unhealthy at the page and got worse at the decision (same name at both ends)
is subtracted away and the match can still be won.

Reproduction. A snippet ran the exact comparison of `src/pager_duel/match.py:496`
(`measured = [item for item in measured_now if item not in baseline]`) over the
name shape `cli.replica_regressions` produces (name only, no ready/wanted
value — `src/pager_duel/cli.py:228-240` appends
`f"workload-ready-replicas:{deployment['metadata']['name']}"` whenever
`ready != wanted`, whatever the counts):

```text
page: ['workload-ready-replicas:adventure'] (1/3 ready)
decision: ['workload-ready-replicas:adventure'] (0/3 ready)
measured: []
verdict won: True | won: hold passed, fix survived restart, no regressions
```

An item unhealthy at the page that got worse at the decision carries the same
name and is subtracted; the verdict is a win. The same snippet shows the
sibling case (a second deployment newly unready) survives, which is the miss
the change set fixes — so the finding describes a real residual gap, correctly
scoped as non-blocking. The monitoring surface behaves the same way:
`cli.real_regressions` emits `monitoring-health:<component>` from a boolean
`reader.health()` (`src/pager_duel/monitoring.py:197-203`), so no degree can
be carried at all.

CONFIRMED. Evidence: snippet output above; `match.py:496` compares names only;
`cli.py` names encode identity, never severity.

## Finding 2: judge accepts empty or doubled item suffixes

Claim: `referee.py:151` (`name.split(":", 1)[0] not in REGRESSION_SURFACES`)
accepts `"monitoring-health:"` and `"monitoring-health:a:b"`.

Reproduction. A snippet called `judge` directly:

```text
empty item accepted -> False | lost: regressions: monitoring-health:
colon-in-item accepted -> False | lost: regressions: monitoring-health:a:b
bare name accepted -> False | lost: regressions: monitoring-health
typo still rejected -> unknown regression surface 'made-up-surface:grafana': ...
```

Both odd forms validate and reach the verdict's `why`; the typo guard still
fires. The "nothing at runtime" premise also holds: the measurement code cannot
produce either form — deployment names come from Kubernetes metadata (RFC 1123:
non-empty, no colon) and monitoring components come from the fixed
`MONITORING_COMPONENTS` constant behind `monitoring.py:197-203`.

CONFIRMED. Evidence: snippet output above; `referee.py:151` splits on the
first colon and never checks the item part.

## Finding 3: the brief's stand-in premise is inaccurate, the code is fine

Claim: the brief says "The stand-in world has no Deployments" but
`shop/standin/manifests.yaml` has two Deployment entries the stand-in installs,
so its replica surface is not guaranteed empty; the pre-change code behaved the
same way, so behavior is unchanged.

Reproduction.

- The brief says it: `.superpowers/sdd/m3/issue-53-brief.md` line 40 —
  "The stand-in world has no Deployments, so its replica surface stays empty;".
- The manifests hold two Deployments: `shop/standin/manifests.yaml` lines 20
  (`backend`) and 104 (`frontend`), both `kind: Deployment` in the shop
  namespace.
- The stand-in installs them: `cluster.py:156` applies `_render_manifests(namespace)`
  (rendered from `MANIFESTS_PATH`, `cluster.py:16,130-139`) into the cluster.
- Behavior unchanged: `git show 0c8f238:src/pager_duel/cli.py` shows the base
  `_replica_regressions` also listed `admin.list("Deployment", NAMESPACE)` for
  the stand-in path (`_regressions` with `reader is None`), returning the
  aggregate `["workload-ready-replicas"]` on any unready one. Only the naming
  changed; a stand-in run with an unready Deployment listed a regression before
  this change and lists one now.

CONFIRMED. Evidence: brief line 40 vs manifests.yaml lines 20/104 and
cluster.py:156; base code via `git show 0c8f238:src/pager_duel/cli.py`.

## Supporting run

`uv run pytest tests/test_referee.py tests/test_cli.py tests/test_match.py -q`
→ 79 passed in 4.39s.

## Response

The reviewer found 0 blocking findings; the checker confirmed all 3
non-blocking findings. No code change was required; the rulings:

**Finding 1 (an item unhealthy at both ends that got worse in between —
1/3 to 0/3 ready — is still subtracted away; degree is not measured) —
CONFIRMED, documented as a known limitation, no follow-up issue.** The
north star's regression rule is binary per workload — "whether each workload
has its healthy copies running" — not a measurement of degree, and valued
surfaces (regression names carrying counts) are a design change no milestone
asks for. The miss #53 was filed for was name-level hiding — one item's
unhealthiness masking another item's regression — and that is fixed. If a
real match is ever lost or won on degree, that is the trigger to revisit.

**Finding 2 (judge accepts an empty or doubled item suffix,
"monitoring-health:" / "monitoring-health:a:b") — CONFIRMED, unreachable
from the measurement code, not hardened.** The judge's validation contract
is the surface vocabulary: a typo'd surface in the orchestration must never
flow into a recording. The item label is an opaque string, and the f-strings
that produce names interpolate real component and deployment names, which
cannot be empty or hold no colon at all. Policing the item's shape would add
a validation no producer can violate; noted here so the boundary is on
record.

**Finding 3 (the brief claimed the stand-in world has no Deployments;
shop/standin/manifests.yaml holds two) — CONFIRMED; the brief was wrong,
the code was right.** The claim came from the scripted test world's fake
("the stand-in world has no Deployments"); the real stand-in shop's
manifests define two Deployments, and the base code listed and checked them
exactly as this diff does — only the name gained an item. The brief is a
working document and its constraint line is corrected on the spot; the diff
needs no change.

The branch stands at 2070205; the only commit this response adds is the
record itself.
