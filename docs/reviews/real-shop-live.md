# Review record: PR 3 of Task 13 — the real shop proven live

Pull request: `test(shop): the real shop proven live, with its install data`,
the third and last of the stacked pull requests carrying Task 13 of
`docs/plans/m1.md`.

Both subagent reports below were copied verbatim. A scan for machine-specific
paths (`/home/<user>`, Windows and macOS user directories) over both reports
found no literals.
## Review

Reviewer: fresh review subagent, 2026-12-16.
Scope: tests/real/ (conftest.py, test_real_shop.py), tests/test_install.py,
shop/real/install-record.json, shop/real/inventory.yaml, docs/plans/m1.md
checkboxes. Judged against docs/north-star.md and .superpowers/sdd/m1/task-13-brief.md
only. PR 1 and PR 2 (install.py, values.yaml, checks.json, the referee's flagd
rule, the flagd referee fixtures) are base, not under review.

Verdict: no blocking findings. 6 non-blocking findings.

## Findings

### 1. Dead branch: "OOMKilled" can never match the field it is read from (non-blocking)

- Place: tests/real/test_real_shop.py, the crash-loop scan in
  `test_real_shop_comes_up_healthy` (diff lines 427–435).
- Problem: the scan reads `state.waiting.reason` and tests it against
  `{"CrashLoopBackOff", "OOMKilled"}`. Kubernetes reports `OOMKilled` in
  `lastState.terminated.reason`, never in `waiting.reason`, so that half of the
  set is unreachable.
- What goes wrong: a single OOM kill with a low restart count would not be
  flagged. Nothing real slips through in practice: a crash loop crosses
  `restartCount > 3` almost immediately, and a workload that never becomes
  Ready fails the earlier `wait_ready`. So this is a misleading branch, not a
  hole in the proof.
- Blocks merge: no.

### 2. No fast test pins the real checks' names to the stand-in's names (non-blocking)

- Place: tests/test_install.py (whole file); shop/real/checks.json vs
  shop/standin/checks.json.
- Problem: the brief requires "the same ten check names mapped onto the demo
  frontend's actual routes". Nothing in the fast suite loads
  shop/real/checks.json and compares its names against the stand-in set;
  `load_checks` only enforces the count (10) and no duplicates, and the live
  test never compares names either.
- What goes wrong: a rename in one file and not the other passes every
  non-Docker check and is only noticed, if at all, on the owner's PC. The
  failure mode is a loud live-test failure, not a silent wrong verdict.
  Verified now: the two files carry the same ten names in the same order
  (see "What was checked").
- Blocks merge: no. One three-line test in tests/test_install.py would close
  it.

### 3. The OOM record and the values file the install actually uses are not cross-checked (non-blocking)

- Place: shop/real/install-record.json `oomWorkload.raisedLimit` vs
  shop/real/values.yaml `components.fraud-detection.resources.limits.memory`;
  tests/test_install.py `test_oom_workload_is_recorded_with_its_value_and_evidence`.
- Problem: the record is regenerated from install.py's constant
  `OOM_RAISED_LIMIT`, while the install's effect comes from values.yaml. The
  fast test checks the record's fields are present and different, not that the
  two agree.
- What goes wrong: an edit to values.yaml alone (say, 768Mi) leaves the
  committed record claiming a limit the install does not apply, and the record
  is what later tasks feed into match events. Currently consistent: both say
  512Mi (verified).
- Blocks merge: no.

### 4. The ticked plan checkboxes quote text the PR does not deliver (non-blocking)

- Place: docs/plans/m1.md, Task 13 Steps 2 and 3 (diff lines 31–36).
- Problem: Step 2's ticked text names `test_no_flagd_surface`, which does not
  exist — the flagd fallback (brief Step 1's own alternative path) inverted
  the test to `test_flagd_present_and_off_limits`, and the PR delivers five
  tests, not the four named. Step 3's ticked text quotes the commit message
  `feat(shop): the real demo shop, healthy and flags off`; the actual commit is
  `test(shop): the real shop proven live, with its install data`, and "flags
  off" now describes the opposite of the shipped state (flags on, kept and off
  limits).
- What goes wrong: a reader auditing the plan against `main` finds the
  checkbox does not match the tree. The substance of all three steps is
  delivered (install evidence in the record, the four brief tests in some form,
  a commit); only the quoted words are stale.
- Blocks merge: no.

### 5. Inventory matching is one-directional (non-blocking)

- Place: tests/real/test_real_shop.py `test_inventory_matches_the_install`.
- Problem: the test checks every inventory entry exists in the cluster
  (inventory → cluster). Nothing checks the other direction: that a fresh
  install created no monitoring-class workload, service, ConfigMap or Secret
  that the committed inventory omits.
- What goes wrong: an omitted entry is an allowlist and referee-rule-5 hole
  the live suite would be the only thing able to see, and it would not see it.
  Risk is low: the chart is pinned, the inventory is generated from
  `MONITORING_COMPONENTS` in code, and the committed files were regenerated
  byte-identically by that code (verified below), so the only drift path is
  chart-internal renames, which pinning rules out.
- Blocks merge: no.

### 6. A cluster left behind if `cluster_up` itself fails partway (non-blocking)

- Place: tests/real/conftest.py `real_cluster` (diff lines 307–318).
- Problem: `cluster.cluster_up` runs before the `try`, so if it raises after
  kind has partially created the cluster, the `finally` teardown never arms.
- What goes wrong: a stray cluster survives until the next run, which deletes
  a pre-existing `pager-duel-real` before creating a fresh one, so the leak is
  self-healing on the next run. The pattern is copied verbatim from
  tests/cluster/conftest.py `test_cluster`, and the brief's "teardown in a
  finally" is met for everything after creation.
- Blocks merge: no.

## What was checked and passed

- **Data files regenerate byte-identically from the PR 2 code.** Ran the
  install module's own generator in memory with the fresh-install secret set
  (`Secret/grafana`, `Secret/sh.helm.release.v1.otel-demo.v1`, as committed)
  and compared against the committed files:
  `record identical: True`, `inventory identical: True`. This proves the
  check names (`flagd.resources` == sorted `FLAGD_SURFACE`), the monitoring
  endpoint lists (equal to `MONITORING_ENDPOINTS` in both directions via the
  fast test), the fraud-detection values (512Mi raised, 300Mi default, matching
  values.yaml), and the file formats, all at once.
- **The gate skips cleanly without the env var.** `uv run pytest
  --ignore=tests/cluster -q` → `276 passed, 5 skipped in 35.27s`; the 5 skips
  are the tests/real tests. Collection imports tests/real/conftest.py and
  test_real_shop.py, which import `pager_duel.cluster` and `pager_duel.install`
  with no import-time side effects (read: install.py and cluster.py define
  constants and functions only). `.github/workflows/ci.yml` never sets
  `PAGER_DUEL_REAL_SHOP` (grep: no match), so CI cannot trigger the install.
- **No unintended cluster access.** The only cluster-touching fixtures
  (`real_cluster`, `real_shop`) depend on `opted_in`, which skips unless
  `PAGER_DUEL_REAL_SHOP=1` and Docker and kind/kubectl/helm are all present.
  The kubeconfig is the project's own `.cluster/kubeconfig` per AGENTS.md; no
  default-context use. Teardown deletes the cluster and its kubeconfig and
  asserts the cluster is gone; port-forward processes are terminated (and
  killed after 10 s) in a `finally`.
- **Check names match the brief.** `load_checks` on both files:
  `real names == standin names: True` — home, catalog-api, product-detail,
  product-detail-second, add-to-cart, view-cart, cart-persistence, checkout,
  checkout-again, health, in order. The real file parses and holds exactly ten
  unique names.
- **The live tests assert outcomes, not smoke, within what a live test can.**
  Healthy start waits for every pod Ready, scans for crash loops, then drives
  the real runner (`load_checks` + `run_round`) against a port-forward of
  `frontend-proxy:8080` until a full 10/10 round passes (600 s budget), with
  the observed-failure map asserted empty. Flagd test asserts the deployment
  and ConfigMap exist and `FLAGD_SURFACE` is a subset of the inventory
  (service existence via the inventory-existence test). Load-generator test
  asserts the deployment is absent. Record test pins chart version and
  namespace against the code constants and inventory equality.
- **No secrets or machine details in the committed data.** install-record.json
  and inventory.yaml carry Secret *names* only (never values), the project's
  own cluster name `pager-duel-real` (an AGENTS.md-sanctioned name), relative
  repo paths, and synthetic check data. No user paths, keys or host details
  (grep + full read of both files).
- **No protected files touched.** `git diff --stat f6ca4aa..e236696` lists six
  files, none in gates/protected.txt. PR size 527 insertions: above the 400
  guideline, under the 800 CI cap; 191 of those lines are the two data files.
- **Gates green.** `uv run pyright` → `0 errors, 0 warnings, 0 informations`.
  `uv run ruff check .` → `All checks passed!`. `uv run ruff format --check .`
  → `85 files already formatted`. Fast suite above.
- **Not run, per instructions:** tests/real and tests/cluster were not
  executed; no Docker, kind, Helm or kubeconfig touched; `PAGER_DUEL_REAL_SHOP`
  was not set. The claims that a fresh cluster yields all ten checks passing
  and zero fraud-detection restarts rest on the evidence recorded in
  install-record.json and values.yaml (2026-12-16, cluster pager-duel-real),
  which I could not independently reproduce here.
## Check

Checker: fresh check subagent, 2026-12-16.
Method: read-only. No Docker, kind, Helm, cluster or kubeconfig touched;
`PAGER_DUEL_REAL_SHOP` never set; tests/real and tests/cluster not run.
Allowed commands only: fast suite, pyright, ruff, git/grep/python readings,
and one in-memory regeneration script under a scratch directory (deleted).

Verdicts: findings 1-6 all CONFIRMED as non-blocking. Two wording
corrections below. The reviewer's "verified green" claims I spot-checked
(all four) reproduce exactly.

## Finding 1: dead "OOMKilled" branch in the crash-loop scan

Verdict: CONFIRMED (non-blocking).

The code reads only `state.waiting.reason`
(tests/real/test_real_shop.py, `test_real_shop_comes_up_healthy`):

```python
outer = cast("dict[str, Any]", state.get("state") or {})
inner = cast("dict[str, Any]", outer.get("waiting") or {})
reason: str | None = cast("str | None", inner.get("reason"))
if state.get("restartCount", 0) > 3 or reason in {"CrashLoopBackOff", "OOMKilled"}:
```

What Kubernetes actually reports for an OOM-killed container:

- CRI spec, `staging/src/k8s.io/cri-api/pkg/apis/runtime/v1/api.proto`
  line 1719 (fetched from kubernetes/kubernetes master): the container
  status `reason` field "Must be set to \"OOMKilled\" for containers
  terminated by cgroup-based Out-of-Memory killer" — i.e. the reason of a
  *terminated* container, carried with its exit state.
- Kubernetes docs on this PC (swe-notes/13482,
  content/en/docs/concepts/configuration/manage-resources-containers.md):
  `kubectl describe pod` shows the OOM kill as `Last State: Terminated,
  Reason: OOMKilled, Exit Code: 137`, with the container `Running` again.
- Kubernetes docs on this PC (swe-notes/15854, assign-memory-resource.md):
  `kubectl get pod -o yaml` shows `lastState.terminated.reason: OOMKilled`;
  the repeated-kill case shows the event `BackOff restarting failed
  container` — the waiting reason during backoff is CrashLoopBackOff.
- Kubernetes source (kubernetes/kubernetes master, fetched):
  `pkg/kubelet/container/sync_result.go` line 106 defines
  `ErrCrashLoopBackOff = errors.New("CrashLoopBackOff")`, produced by
  `doBackOff` in `pkg/kubelet/kuberuntime/kuberuntime_manager.go` line 2927
  for an *exited* container the kubelet is backing off restarting. That is
  the waiting reason path.
- GitHub code search over kubernetes/kubernetes: `OOMKilled` appears in
  kubelet production code only in `pkg/kubelet/kuberuntime/helpers.go`
  (init-container failure detection, reading `status.Reason`), plus tests
  and the CRI proto. No code path sets a waiting reason to "OOMKilled".

So `waiting.reason` can never equal "OOMKilled"; that half of the set is
dead, and the scan never reads `state.terminated` or `lastState.terminated`
at all. The reviewer's practical assessment is right: an OOM-killed
container under the default restart policy passes through
`waiting.reason = "CrashLoopBackOff"` (caught) and a single kill with a low
restart count is caught by the earlier `wait_ready` or later checks; the
dead member is misleading, not a hole.

Correction to the reviewer's wording: "Kubernetes reports OOMKilled in
lastState.terminated.reason, never in waiting.reason" is slightly narrow —
immediately after the kill and before any restart, the reason is in
`state.terminated.reason` (e.g. a `restartPolicy: Never` pod shows
`State: Terminated, Reason: OOMKilled`); it moves to
`lastState.terminated.reason` once the container restarts. The core claim
(never in `waiting.reason`, so the branch cannot fire) is unchanged.

## Finding 2: no fast test pins the real check names to the stand-in's

Verdict: CONFIRMED (non-blocking).

- The plan's Task 13 interface (docs/plans/m1.md) requires "the same ten
  check names mapped onto the demo frontend's actual routes".
- `rg -n "checks.json" tests/ --type py`: no fast test reads
  `shop/real/checks.json`. tests/test_checks.py, tests/test_standin_app.py
  and tests/test_match.py read only `shop/standin/checks.json`;
  tests/test_install.py never touches either file.
- `load_checks` (src/pager_duel/checks.py lines 106-120) enforces exactly
  ten checks and no duplicate names within one file; it compares nothing
  across files.
- The live test compares a count, not names: `assert len(passed) == 10`.
- Current state is consistent (verified): loading both files and comparing
  name lists gives `equal: True` — home, catalog-api, product-detail,
  product-detail-second, add-to-cart, view-cart, cart-persistence,
  checkout, checkout-again, health, in the same order.

## Finding 3: OOM record and values.yaml not cross-checked

Verdict: CONFIRMED (non-blocking).

- The record's `oomWorkload.raisedLimit` comes from install.py's constant
  `OOM_RAISED_LIMIT = "512Mi"` (src/pager_duel/install.py lines 146, 224),
  baked in by `_record()`.
- The install's actual effect comes from `shop/real/values.yaml`
  `components.fraud-detection.resources.limits.memory: 512Mi`, an
  independent literal.
- `test_oom_workload_is_recorded_with_its_value_and_evidence`
  (tests/test_install.py) asserts only that the fields are present,
  `defaultLimit != raisedLimit`, and the evidence is long enough.
- `rg` finds no test tying the record's limit to values.yaml or to the
  install's rendered manifest.
- Currently consistent: both say 512Mi (read from both files).

## Finding 4: ticked plan checkboxes quote text the PR does not deliver

Verdict: CONFIRMED (non-blocking), with one nuance.

- docs/plans/m1.md line 241, ticked Step 2, names
  `test_no_flagd_surface`. `rg -n "test_no_flagd_surface" --type py docs/`
  finds it only in the plan; it exists in no Python file. The tree's
  tests/real/test_real_shop.py holds five tests, not the four the Step 2
  text names, and the flagd test is inverted:
  `test_flagd_present_and_off_limits` asserts flagd *is* present (the
  design section 6 fallback the plan itself anticipated).
- Line 242, ticked Step 3, quotes the commit
  `feat(shop): the real demo shop, healthy and flags off`. `git log`:
  this PR is `test(shop): the real shop proven live, with its install
  data` (e236696); the base's Task 13 PR 2 is `feat(shop): the real demo
  shop install and the flagd refusal rule (#27)` (f6ca4aa). Neither
  matches the quoted message, and "flags off" is the opposite of the
  shipped state (install-record.json: `flagd.enabled: true`).
- Nuance the reviewer does not state: the plan text itself is unchanged by
  this PR — the diff only flips `- [ ]` to `- [x]` on the original wording.
  The staleness is in the pre-existing plan text being ticked as written,
  which is exactly what the finding says ("the quoted words are stale"),
  and the reviewer's own concession that the substance of all three steps
  is delivered is fair.

## Finding 5: inventory matching is one-directional

Verdict: CONFIRMED (non-blocking).

- `test_inventory_matches_the_install` builds
  `missing = [entry for entry in entries if not _try_get(...)]` — it checks
  every inventory entry exists in the cluster, inventory → cluster only.
- No test in tests/real/ or tests/test_install.py checks the reverse
  direction (a fresh install created nothing the inventory omits).
  `test_install_record_and_inventory_agree` only compares the two committed
  files against each other.
- The reviewer's risk assessment checks out: the inventory is generated
  from code constants (`_static_inventory()` over `MONITORING_COMPONENTS`
  and `FLAGD_SURFACE`) plus live secret names, the chart is pinned to
  0.43.1 in code and pinned by a fast test against the record, so the only
  drift path is a chart-internal rename under the same version.

## Finding 6: cluster left behind if cluster_up fails partway

Verdict: CONFIRMED (non-blocking); the failure window and the self-healing
claim both hold.

- tests/real/conftest.py `real_cluster`: `cluster.cluster_up(...)` runs
  before the `try`, so an exception from `kind create cluster --wait 180s`
  (which can fail after the node containers exist, e.g. on the wait or a
  later step) leaves no armed `finally`. The window is real.
- Self-healing verified in code: the fixture lists `kind get clusters`
  first and calls `cluster_down` on a pre-existing `pager-duel-real` before
  creating, and `cluster_down` (src/pager_duel/cluster.py lines 109-119)
  deletes whatever kind knows about and removes the kubeconfig — so the
  next run cleans up a half-created cluster. A failure of `kind delete`
  itself (e.g. Docker trouble) would defeat this, but that is outside the
  described claim.
- Same window in tests/cluster/conftest.py `test_cluster` (lines 73-83):
  `cluster_up` before `try`, same pre-delete.
- Correction to "copied verbatim": the logic is identical, but the real
  fixture inlines the `kind get clusters` subprocess call and asserts
  `CLUSTER_NAME not in listed.stdout.split()`, while tests/cluster uses the
  `_kind_clusters()` helper and a set membership assert. Same behavior,
  not verbatim text.

## Spot-checks of the reviewer's "verified green" claims

All four reproduce.

1. **Byte-identical regeneration.** Reproduced independently with an
   in-memory script (scratch directory, deleted after): rebuilt the record
   via `install._record()` and the inventory text via the same template
   `_write_data_files` uses, with the committed fresh-install secret set
   (`Secret/grafana`, `Secret/sh.helm.release.v1.otel-demo.v1`), and
   compared to the committed files. Output:
   `record identical: True`, `inventory identical: True`. Nothing written
   to the repository.
2. **CI cannot set the opt-in var.** `rg -n "PAGER_DUEL_REAL_SHOP"
   .github/` → no match (exit 1). Repo-wide, the name appears only in
   tests/real/conftest.py, tests/real/test_real_shop.py and one review
   record under docs/reviews/.
3. **The fast suite and gates.** `uv run pytest --ignore=tests/cluster -q`
   → `276 passed, 5 skipped in 35.32s`. `-rs` shows all five skips are
   tests/real/test_real_shop.py with the opt-in message. `uv run pyright`
   → `0 errors, 0 warnings, 0 informations`. `uv run ruff check .` →
   `All checks passed!`. `uv run ruff format --check .` → `85 files
   already formatted`.
4. **No protected files touched; size claim.**
   `git diff --name-only f6ca4aa..e236696` lists exactly six files, none
   matching a gates/protected.txt glob. `git diff --shortstat` → `6 files
   changed, 527 insertions(+), 3 deletions(-)`; the two data files carry
   147 + 44 = 191 of those lines, matching the reviewer's arithmetic.

Also re-verified while checking finding 2: real and stand-in check name
lists are equal in order (`equal: True`), matching the reviewer's claim.
## Response

All six findings were confirmed by the checker; none blocks. Four are fixed
in commit 438d2d5 ("fix(shop): the review fixes for the live shop tests");
two are carried with reasons.

**Finding 1 — fixed.** The crash-loop scan no longer tests `waiting.reason`
against `"OOMKilled"`. The checker verified from the CRI spec, the Kubernetes
docs and the kubelet source that no code path ever sets a waiting reason to
`OOMKilled` — it is a terminated reason (`state.terminated.reason`, moving to
`lastState.terminated.reason` after a restart). A comment at the scan now says
why the member is absent, so it is not re-added. Crash loops remain caught by
`CrashLoopBackOff` and the restart count; a single kill at a low count is
caught by the earlier `wait_ready`, as both subagents assessed.

**Finding 2 — fixed.** New fast test
`test_real_and_standin_checks_share_the_ten_names` in `tests/test_install.py`
pins the brief's requirement — the same ten check names mapped onto the real
routes — so a rename in one file fails in the fast suite instead of on the
owner's PC. It passes against the current tree by design: the checker and the
reviewer independently verified the two name lists are equal in order.

**Finding 3 — fixed.** New fast test
`test_the_oom_record_claims_the_limit_the_install_applies` reads the workload
name from the record, looks the component up in `values.yaml` and pins the
record's `raisedLimit` to the limit Helm actually applies. It also passes
against the current tree by design (both say 512Mi, verified); its purpose is
the drift path the finding names — an edit to `values.yaml` alone leaving the
record claiming a limit the install does not apply.

**Finding 4 — fixed.** The plan's ticked text now quotes the tree: Step 2
names the five tests that shipped, with the flagd test as it exists
(`test_flagd_present_and_off_limits`, Step 1's design section 6 fallback) and
the fifth (`test_install_record_and_inventory_agree`) included; Step 3 records
the three-PR landing and its real commit subject; the Interfaces block says
flagd stays enabled under the fallback instead of `components.flagd.enabled=false`.
The checker's nuance is respected: the staleness was the plan's original
wording being ticked as written — the substance of all three steps was
delivered, and the fix is words, not scope.

**Finding 5 — no change.** The inventory is generated from pinned code
constants (`_static_inventory()` over `MONITORING_COMPONENTS` and
`FLAGD_SURFACE`) plus live secret names; the chart is pinned to 0.43.1 in code
and by a fast test against the record; the committed files regenerate
byte-identically (both subagents reproduced this in memory). The only drift
path a reverse check would catch is a chart-internal rename under the same
version, which pinning rules out — and the referee enforces `FLAGD_SURFACE`
unconditionally from the diff regardless of the inventory, so the
consequential hole does not exist. A reverse live assertion would re-derive
the same fixed list against the cluster and cannot be run in this session;
the risk assessment both subagents reached is low, and the ruling stands.

**Finding 6 — no change.** The self-healing claim is verified in code: the
fixture pre-deletes a stray `pager-duel-real` before creating, and the next
run cleans a half-created cluster. The identical window exists in
`tests/cluster/conftest.py` and was accepted there in an earlier review;
changing only this fixture would diverge the two patterns for no gain, and
the brief's "teardown in a `finally`" is met for everything after creation.
The checker's wording correction ("copied verbatim" → same logic, different
helpers) is noted.

Gate evidence at 438d2d5 (pr3 head): `uv run ruff format .` — 85 files left
unchanged; `uv run ruff check .` — All checks passed; `uv run pyright` — 0
errors, 0 warnings, 0 informations; `uv run pytest --ignore=tests/cluster -q`
— **278 passed, 5 skipped in 35.03s** (the two new pins included; the five
skips are the env-gated live tests); `uv run pytest tests/test_install.py -q`
— **12 passed**; `uv run python gates/run.py` — both gates pass, exit 0.