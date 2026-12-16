# Review record: PR 2 of Task 13 — the real shop install and the flagd refusal rule

Pull request: `feat(shop): the real demo shop install and the flagd refusal rule`,
the second of three stacked pull requests carrying Task 13 of `docs/plans/m1.md`.

Both subagent reports below were copied verbatim. A scan for machine-specific
paths (`/home/<user>`, Windows and macOS user directories) over both reports
found no literals.
## Review

Reviewed diff: `76e2496..9000119` (`.superpowers/sdd/m1/review-76e2496..9000119.diff`),
judged against `docs/north-star.md` and `.superpowers/sdd/m1/task-13-brief.md` (same
text as `docs/plans/m1.md` lines 233-241). PR 3 (live-cluster tests, generated
`inventory.yaml` / `install-record.json`, plan checkboxes) is not in this diff and its
absence is not judged.

Verdict: **blocking findings: 0, non-blocking: 4.**

## Findings

### 1. Non-blocking — dead constants in `src/pager_duel/install.py` (lines 35-36 of the new file: `CHECKS_PATH`, `KUBECONFIG`)

`CHECKS_PATH = REAL_DIR / "checks.json"` and `KUBECONFIG = REPO_ROOT / ".cluster" / "kubeconfig"`
are defined but never used in this commit: `install_real` takes its `kubeconfig` as a
parameter, and nothing anywhere imports `pager_duel.install` yet (verified with
`rg -n "pager_duel.install|install_real" -g '*.py'` — only the module itself matches).
The north star and AGENTS.md say "no unused code". If PR 3's `tests/real/` imports these
two, they become used and the finding dissolves; as committed, they are dead. Fix is one
line each (delete, or use: e.g. read checks.json back through `load_checks` in
`install_real`, the way `inventory.yaml` is read back).

### 2. Non-blocking — the flagd fault switches are also reachable over HTTP, where no diff exists (cross-task note)

`src/pager_duel/referee.py` lines 45-51 and 104: rule 5 is diff-based and covers
`Deployment/flagd`, `Service/flagd`, `ConfigMap/flagd-config` unconditionally — verified
correct and complete for everything a snapshot diff can see. But the chart gives flagd a
`flagd-ui` sidecar (chart 0.43.1 `values.yaml`, `components.flagd.sidecarContainers`,
service port 4000), and `templates/_objects.tpl`'s service template puts that sidecar
port on `Service/flagd` (`tcp-service-0`). The flagd pod's init container copies
`demo.flagd.json` from `ConfigMap/flagd-config` into an emptyDir that `flagd-ui` mounts
writable at `/app/data`, and flagd serves flags from that emptyDir. So an in-namespace
HTTP client can flip the demo's fault switches through `flagd:4000` without touching any
Kubernetes resource — invisible to rule 5.

What goes wrong because of it: in practice a flag-flip-only break is rejected anyway
(it produces no diff, so the replay cannot reproduce the failure and
`replay_same_failure` fails), so the judging stays honest. But the north star's
"the demo's built-in fault switches ... are off limits to both agents" is then enforced
only accidentally, at replay, not at the boundary. The right home for this is the
tool-server allowlist task: no raw HTTP, shell, or port-forward tools, and the
monitoring reader's fixed endpoint list must never be pointed at in-cluster shop
services. Noted here so the tool task sees it; it is a design-section-6 fallback gap,
not a defect in this diff, which implements the fallback exactly as the design words it.

### 3. Non-blocking — inventory determinism holds only for a fresh cluster (`src/pager_duel/install.py`, `_secret_names` and the module docstring, lines 3-7 and 180-182)

The docstring claims "a fresh install regenerates them identically". `_secret_names`
captures every Secret in the namespace, which includes Helm's release secret
`sh.helm.release.v1.otel-demo.v<N>`; `install_real` runs `helm upgrade --install`, so
re-running it on an existing cluster adds a revision and the regenerated `inventory.yaml`
diverges from the committed one (one extra Secret entry, reordered nothing — the list is
sorted). On a fresh `pager-duel-real` cluster the claim holds. A one-clause comment
("identical on a fresh cluster; a re-run on a reused cluster adds a release secret")
would keep the claim exact. Behavior need not change.

### 4. Non-blocking — missing trailing newlines in `shop/real/checks.json` and `shop/real/values.yaml`

Both new files end without a newline (`\ No newline at end of file` in the diff).
Cosmetic; no gate catches it (`ruff format --check` does not cover these files).

## What was checked and passed

- **Brief interface**: `install_real(kubeconfig: Path) -> None` exists with that exact
  signature; Helm install pins chart `opentelemetry-demo` **0.43.1** (`CHART_VERSION`),
  namespace `shop`, `--create-namespace`, `--values shop/real/values.yaml`. Chart
  `appVersion: 3.2.0` confirmed against the chart tag's `Chart.yaml`
  (raw.githubusercontent.com, tag `opentelemetry-demo-0.43.1`).
- **The flagd decision follows the brief's fallback**: the brief's Step 1 allows keeping
  flagd with evidence; `values.yaml` records the evidence (cart reads block 8-15 s past
  the runner's 10 s deadline — consistent with `checks.py`'s `REQUEST_TIMEOUT_S = 10.0`),
  the resources go into the inventory (`_static_inventory` seeds from `FLAGD_SURFACE`,
  so inventory and refusal cannot drift), and the referee rule plus Task-6 fixture and
  tests are added in this diff, which the brief requires "before this task can complete".
- **Rule 5 is unconditional and covers the flagd surface**: `referee.py` line 104 computes
  `off_limits = inventory | FLAGD_SURFACE` inside `validate_break` — no caller can bypass
  it; `touched` is built from the diff for every op. `FLAGD_SURFACE` = the three resources
  the chart actually renders for flagd: verified against chart 0.43.1 —
  `templates/flagd-config.yaml` hardcodes `kind: ConfigMap, name: flagd-config`;
  `component.yaml` + `_objects.tpl` render `Deployment/flagd` and `Service/flagd` for the
  `flagd` component; the release has a single shared ServiceAccount
  (`templates/serviceaccount.yaml`), so there is no per-flagd ServiceAccount surface.
- **Tests for the rule**: `tests/test_referee.py` parametrizes over `sorted(FLAGD_SURFACE)`
  with an empty inventory (each member refused), a negative control (ordinary `cart`
  diff still validates), and the `flagd-touch` fixture proves refusal when the recording's
  inventory names no flagd resource. All pass.
- **Checks match the brief**: the ten names in `shop/real/checks.json` are exactly the
  stand-in shop's ten names in the same order (compared programmatically:
  `same: True`), and the file parses through the project's own loader:
  `load_checks(Path('shop/real/checks.json'))` → `10 checks parsed OK`. Routes are the
  demo frontend's `/api/...` paths with the demo's real product ids; `checkout-again`
  expects the demo's empty-cart 500, which is fixed, deterministic behavior. Live-route
  truth rests on the brief's port-forward evidence, which I could not re-run (constraint:
  no cluster, no `tests/real`).
- **Monitoring inventory names verified against the chart's own rendered examples**
  (tag `opentelemetry-demo-0.43.1`, `examples/default/rendered/`):
  `DaemonSet/otel-collector-agent`, `Service/otel-collector`, `ConfigMap/otel-collector-agent`;
  `Deployment/prometheus`, `Service/prometheus`, `ConfigMap/prometheus`;
  `Deployment/grafana`, `Service/grafana`, and all 17 grafana ConfigMaps
  (14 from the demo chart's `grafana-config.yaml` + `grafana`, `grafana-config-dashboards`,
  `grafana-sidecar-reload` from the grafana subchart rendering — set comparison found no
  missing and no extra names); `Deployment/jaeger`, `Service/jaeger`,
  `ConfigMap/ui-config`, `ConfigMap/user-config`; `StatefulSet/opensearch`,
  `Service/opensearch`, `Service/opensearch-headless`, `ConfigMap/opensearch-config`.
  Every name in `MONITORING_COMPONENTS` matches.
- **OOM evidence consistent with the chart**: chart 0.43.1 defaults
  `components.fraud-detection.resources.limits.memory: 300Mi` (values.yaml line 574 of
  the chart), matching `OOM_DEFAULT_LIMIT` and the comment; the 512Mi override keys onto
  the same path Helm merges.
- **Install record cannot drift from the tool server**: `_record` builds `endpoints`
  from `tools.MONITORING_ENDPOINTS` and all three tool keys (`metric_query`,
  `trace_query`, `log_query`) exist there; the trace endpoints are all
  `/jaeger/ui/api/v3/...`, matching the record's `traceApi` claim.
- **Runtime against PR 3's data**: `_record` and `_static_inventory` are deterministic
  (fixed tuples, `sorted()` throughout, `json.dumps(indent=2)`); the inventory.yaml writer
  emits plain `offLimits:` list items and `install_real` reads the file back through
  `yaml.safe_load` and fails loudly on a bad write. `pyyaml` is a declared dependency
  (`pyproject.toml`: `pyyaml>=6.0.5,<7`). Nothing in this diff reads files PR 3 creates,
  so it cannot break when they land.
- **Machine-detail hygiene**: `git diff 76e2496..9000119 | grep -inE "/home/|[A-Za-z]:[/\\\\]Users|/Users/|daniel|harrison|private IPs|emails"` — no hits
  (the only regex match was `FLAGD_SURFACE`'s dot; `customer@example.com` is the
  synthetic checkout address, and `example` is on the hygiene gate's stand-in list).
  `pager-duel-real` is the project's own cluster name, allowed by AGENTS.md.
- **Commands run** (permitted set):
  - `uv run pytest --ignore=tests/cluster -q` → `266 passed in 35.37s`
  - `uv run pyright` → `0 errors, 0 warnings, 0 informations`
  - `uv run ruff check .` → `All checks passed!`; `ruff format --check shop/real/ src/pager_duel/ tests/` → `42 files already formatted`
  - `shop/real/checks.json` parsed through `load_checks` (10 checks OK)
  - Read-only chart verification via the chart tag's raw files and rendered examples;
    no cluster, no Docker, `tests/cluster` and `tests/real` not run.
- **Style/docstrings**: module and function docstrings in `install.py` match what the
  code does (the one imprecision is finding 3's "identically" scope). The referee
  docstring for rule 5 accurately describes the unconditional check. Comments explain
  decisions, not code.

## Check

Checked the four findings in `.superpowers/sdd/m1/pr2-findings.md` against
diff `76e2496..9000119` (commit 9000119) and PR 3's branch `befa3e8` where the
finding asks for it. No cluster, no Docker, `tests/cluster` and `tests/real`
not run. Chart facts verified read-only against
`raw.githubusercontent.com/open-telemetry/opentelemetry-helm-charts`,
tag `opentelemetry-demo-0.43.1`.

## Finding 1 — dead constants `CHECKS_PATH` and `KUBECONFIG` in install.py

**Verdict: CONFIRMED, with a correction.** The finding survives, but only for
`CHECKS_PATH`: PR 3 does use `install.KUBECONFIG`, so half of the reviewer's
dissolve clause applies and half does not.

Evidence:

```sh
git grep -n -E "CHECKS_PATH|KUBECONFIG" 9000119 -- '*.py' | grep install.py
# 9000119:src/pager_duel/install.py:35:CHECKS_PATH = REAL_DIR / "checks.json"
# 9000119:src/pager_duel/install.py:36:KUBECONFIG = REPO_ROOT / ".cluster" / "kubeconfig"
```

Every other hit at 9000119 is another file's own local constant of the same
name (`cli.py`, `tests/cluster/*`, `.claude/hooks/guard.py`); nothing imports
`pager_duel.install`. `git grep "from pager_duel.install|install_real" 9000119
-- '*.py'` matches only install.py itself. So as committed, both constants are
dead — the reviewer's core claim and their grep are right.

The correction: PR 3 is not neutral for the two constants.

```sh
git grep -n -E "CHECKS_PATH|KUBECONFIG" befa3e8 -- 'tests/real/*.py'
# befa3e8:tests/real/test_real_shop.py:26:CHECKS_PATH = install.REPO_ROOT / "shop" / "real" / "checks.json"
# befa3e8:tests/real/test_real_shop.py:35:        ["kubectl", "--kubeconfig", str(install.KUBECONFIG), ...
# befa3e8:tests/real/test_real_shop.py:56,91,148: also use install.KUBECONFIG
# befa3e8:tests/real/conftest.py:27:KUBECONFIG = install.REPO_ROOT / ".cluster" / "kubeconfig"
# befa3e8:tests/real/conftest.py:69:    install.install_real(KUBECONFIG)
```

PR 3's `test_real_shop.py` reads `install.KUBECONFIG` directly (four
call sites), so `KUBECONFIG` becomes used when the stack lands — the reviewer's
"the finding dissolves" applies to it. But no file in PR 3 uses
`install.CHECKS_PATH`: `test_real_shop.py:26` builds its own path from
`install.REPO_ROOT`. `CHECKS_PATH` stays dead after the whole stack merges, so
the finding cannot be dismissed on PR-3 grounds; deleting (or using) that one
constant is the real fix. Non-blocking, as the reviewer scored it.

## Finding 2 — flagd reachable over HTTP via the flagd-ui sidecar, invisible to rule 5

**Verdict: CONFIRMED as a cross-task note, with a correction on which task it
belongs to.** The diff facts and the chart mechanism are both right; the
"tool-server allowlist task" is already done and already satisfies half the
ask. The actionable half belongs to Task 14.

Diff facts (verified in `src/pager_duel/referee.py` at 9000119):

- Rule 5 is diff-based: `touched = {resource_id(change["kind"], change["name"])
  for change in diff}`, then `"inside_shop": not touched & off_limits`. An HTTP
  write that changes no Kubernetes resource cannot appear in `touched`. Correct.
- The flagd check is unconditional: `off_limits = inventory | FLAGD_SURFACE`
  is computed inside `validate_break`, so no caller can bypass it. Correct.
- `FLAGD_SURFACE` is complete for what the chart renders as named resources
  for flagd: `templates/flagd-config.yaml` hardcodes `kind: ConfigMap, name:
  flagd-config`; `templates/component.yaml` renders `otel-demo.deployment` and
  `otel-demo.service` per component, so `Deployment/flagd` and `Service/flagd`;
  the release has one shared `templates/serviceaccount.yaml`, no per-component
  ServiceAccount. Three resources, three surface members. Correct.

Chart mechanism (verified against chart 0.43.1 sources):

- `values.yaml` line 1005ff: `components.flagd.sidecarContainers` defines the
  `flagd-ui` sidecar with `service.port: 4000`; `mountedEmptyDirs` gives flagd
  an emptyDir `config-rw` at `/etc/flagd`, and the sidecar mounts the same
  emptyDir at `/app/data` (writable — no `readOnly` on the mount).
- The flagd container runs `--uri file:./etc/flagd/demo.flagd.json`, i.e. it
  serves from that emptyDir; init container `init-config` copies
  `demo.flagd.json` from `ConfigMap/flagd-config` into it. All as the finding says.
- `_objects.tpl`'s sidecar service block renders
  `- port: {{ .service.port}} / name: tcp-service-{{ $i }}`, so port 4000 is on
  `Service/flagd` — the reviewer's `tcp-service-0` naming is exact.
- flagd-ui's HTTP API is unauthenticated and writes: the demo's own
  `src/flagd-ui/lib/flagd_ui_web/router.ex` exposes `post "/write"` and
  `post "/write-to-file"` under `/api`, and chart PR #1367's description states
  "flagd-ui can write it, and flagd will pick it up instantly and distributes
  the new flag changes". So an in-namespace HTTP client can flip the fault
  switches through `flagd:4000` with no Kubernetes diff. The mechanism is real.

Correction on task attribution: the reviewer says "the right home for this is
the tool-server allowlist task: no raw HTTP, shell, or port-forward tools".
That task is Task 8, and it is already merged — `src/pager_duel/tools.py`
exposes only `k8s_get/k8s_list/k8s_apply/k8s_patch/k8s_delete/k8s_logs/k8s_events`,
`metric_query/trace_query/log_query` and the `repair_*` set: no raw HTTP,
shell or port-forward tool exists today. The remaining actionable half — the
monitoring reader's fixed endpoint list must never name in-cluster shop
services — is Task 14, which is still unchecked in `docs/plans/m1.md` and does
have that property by design (it queries Prometheus/Jaeger/OpenSearch only).
One residual path the note should name instead: an agent can still `k8s_apply`
a helper pod that curls `flagd:4000`; that helper Deployment is itself in the
diff and in the replay, so rule 3 catches the flip-only case exactly as the
finding concedes. Fairness of judging is not at risk; the north star's "off
limits to both agents" line is enforced at the boundary only through the
existing allowlist and RBAC. The note is worth carrying into Task 14's review,
not into a change in this diff. Non-blocking, as scored.

## Finding 3 — inventory determinism holds only for a fresh cluster

**Verdict: CONFIRMED as a doc-precision note; no behavior change needed.
Correction: the docstring already says "fresh install", so the gap is narrower
than the finding's headline implies.**

The code path (verified in `src/pager_duel/install.py`, diff lines and working
tree agree):

- `install_real` runs `helm upgrade --install ... --namespace shop`
  (diff lines 427-447), then
  `_write_data_files(_static_inventory() + _secret_names(kubeconfig))`.
- `_secret_names` runs `kubectl get secrets -o jsonpath={.items[*].metadata.name}`
  and inventories **every** Secret in the namespace. Helm's release secrets
  `sh.helm.release.v1.otel-demo.v<N>` live in that namespace.
- Helm's documented behavior: `helm upgrade` on an existing release stores a
  new revision secret `...v<N+1>` and keeps the previous ones (within
  `--history-max`, default 10). So re-running `install_real` on a reused
  cluster adds at least one Secret to the regenerated `inventory.yaml` (and to
  the record's `inventory`), which then diverges from the committed file. The
  mechanism is real; it could not be run here because no cluster is permitted,
  but it follows directly from the code plus Helm's documented storage model.

Correction to the wording: both the module docstring ("Both files are
committed; a fresh install regenerates them identically") and the
`_write_data_files` docstring already scope the claim to a *fresh install*.
A re-run of `helm upgrade --install` over an existing release is not a fresh
install, so the claim as written is not false — what is missing is a warning
that `install_real` is re-runnable on a used cluster and its output would then
differ. The reviewer's suggested one-clause comment is the right size of fix.
Practical exposure is low: PR 3's conftest brings up a fresh
`pager-duel-real` cluster per run. Non-blocking, as scored.

## Finding 4 — missing trailing newlines in checks.json and values.yaml

**Verdict: CONFIRMED.**

```sh
tail -c 1 shop/real/checks.json | xxd -p   # 5d  (']')
tail -c 1 shop/real/values.yaml | xxd -p   # 69  ('i', end of "512Mi")
```

Neither file ends in a newline, matching the diff's `\ No newline at end of
file` markers. Cosmetic; `ruff format --check` does not cover `.json`/`.yaml`
outside its scope. Non-blocking, as scored.

## Spot-checks of the reviewer's "verified green" claims

1. **Rule 5 unconditional and covers the flagd surface** — PASS. Read
   `src/pager_duel/referee.py`: `FLAGD_SURFACE` is exactly the three ids;
   `off_limits = inventory | FLAGD_SURFACE` is computed inside
   `validate_break` with no alternate entry point; `tests/test_referee.py -k
   flagd` → `5 passed` (the three parametrized refusals, the negative control,
   the fixture test). Chart-side completeness re-verified independently under
   finding 2 above.
2. **checks.json content** — PASS with the reviewer's own stated limit.
   Programmatic comparison: `load_checks("shop/real/checks.json")` parses 10
   checks; the ten names equal the stand-in's ten names in the same order
   (`same: True`). The live-route claims (real product ids, `checkout-again`
   expecting the empty-cart 500) cannot be checked without a cluster; the
   reviewer said so and I could not do better either.
3. **Test suite, types, lint** — PASS. `uv run pytest --ignore=tests/cluster -q`
   → `266 passed in 34.91s`; `uv run pyright` → `0 errors, 0 warnings, 0
   informations`; `uv run ruff check .` → `All checks passed!`. Matches the
   reviewer's numbers exactly.
4. **Monitoring inventory names vs the chart** — PASS on spot-check. The
   rendered examples at tag `opentelemetry-demo-0.43.1` contain the component
   directories the inventory names (grafana, jaeger, opensearch, prometheus,
   opentelemetry-collector) and the spot-checked ConfigMap names match
   `MONITORING_COMPONENTS` exactly: `prometheus/cm.yaml` → `ConfigMap/prometheus`,
   `opensearch/configmap.yaml` → `ConfigMap/opensearch-config`,
   `grafana/configmap.yaml` → `ConfigMap/grafana`. I did not re-run the
   reviewer's full 17-grafana-ConfigMap set comparison.
5. **OOM evidence and endpoint record** — PASS. Chart 0.43.1 `values.yaml`
   shows `components.fraud-detection.resources.limits.memory: 300Mi` (the
   repo's override to 512Mi keys onto the same path); `tools.py`
   `MONITORING_ENDPOINTS` has all three tool keys and every trace endpoint is
   a `/jaeger/ui/api/v3/...` path, so `_record`'s `traceApi` claim and its
   generated `endpoints` hold.

## What could not be verified without a cluster

- The live frontend routes and product ids in `checks.json`, the `checkout-again`
  500, the flagd-disable and fraud-detection OOM field evidence in
  `values.yaml` (all rest on the 2026-12-16 install the reviewer also could not
  re-run), and the Helm re-run divergence in finding 3 (verified from code and
  Helm's documented behavior, not by running it). Per the constraint, no
  cluster, Docker or `.cluster/kubeconfig` was touched.
## Response

All four findings were confirmed by the checker; none blocks. Fixes land in
commit cb7f20b ("fix(shop): the review fixes for the real shop install"); the
flagd-ui note is carried forward instead of changed here. None of the fixes
changes behavior, so no new failing test is required by the review rules; the
suite evidence below covers the tree.

**Finding 1 — fixed, with the checker's correction.** `CHECKS_PATH` is deleted:
the checker proved no file in this PR or in stacked PR 3 uses it (PR 3's
`test_real_shop.py` builds its own path from `install.REPO_ROOT`), so it would
stay dead after the stack merges — unused code is against the north star.
`KUBECONFIG` stays: PR 3's `tests/real/test_real_shop.py` reads it at four call
sites, and deleting it would break test collection the moment PR 3 lands.

**Finding 2 — no change to this diff; carried into Task 14.** The checker
confirmed the mechanism (flagd-ui's unauthenticated `POST /api/write` on port
4000 of `Service/flagd`, verified against chart 0.43.1 sources) and corrected
the attribution: the tool-allowlist task (Task 8) is already merged and exposes
no HTTP, shell or port-forward tool. The actionable half is Task 14's
monitoring reader, which must never name in-cluster shop services; this record
is the note's home, and the carry goes into Task 14's dispatch.
The residual path the checker names — an agent applying a helper pod that curls
`flagd:4000` — is caught by replay rule 3, because the helper's own Deployment
is in the diff.

**Finding 3 — fixed.** One clause added to the module docstring: a re-run on a
used cluster differs, because Helm's release secrets accumulate and the
inventory grows past the committed file. The fresh-install claim itself was
already scoped, per the checker's correction.

**Finding 4 — fixed.** Both files now end with a newline; verified by their
last byte (`0a` each).

Gate evidence at cb7f20b (pr2 head): `uv run ruff format .` — 81 files left
unchanged; `uv run ruff check .` — All checks passed; `uv run pyright` — 0
errors, 0 warnings, 0 informations; `uv run pytest --ignore=tests/cluster -q` —
**266 passed in 35.20s**; `uv run python gates/run.py` — both gates pass, exit
0. PR 3 rebased onto the fixed head (127c983): parity against its old head
befa3e8 is the record file plus exactly these three fixes, and its suite is
**276 passed, 5 skipped in 35.00s**.