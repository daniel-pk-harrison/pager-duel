# Review record — the cluster lifecycle (feat/cluster-lifecycle, e73516b..3231095 + fix)

Two fresh subagents, one after the other: a reviewer read the diff against the
north star, the task brief and the design; a checker then tested each finding
and reproduced what it could. Neither saw the implementer's reasoning.

## Review

Verdict: one blocking finding; the rest non-blocking or minor.

**1. BLOCKING — the project's own 120 s faulthandler kill switch will fire
during cluster-test setup on a cold CI runner.** `pyproject.toml:22-23` sets
`faulthandler_timeout = 120` and `faulthandler_exit_on_timeout = true`. In the
project's pytest 9.2, the faulthandler plugin wraps the entire test item —
fixture setup included — in that timer with `exit=True`
(`_pytest/faulthandler.py:88-100`). The first cluster test's setup+call
contains: docker build (cold pull of `python:3.15-slim`), `kind create` (cold
pull of the ~400 MB-compressed `kindest/node` image + kubeadm init), `kind
load`, `wait_ready`. The CI cluster job has no docker or kind-image cache
step, and `helm/kind-action` with `install_only: true` installs binaries only.
On a cold runner that setup+call plausibly lands around or over 120 s; when it
crosses, pytest is killed mid-setup, the required `gate` fails with an opaque
thread dump, and there is no retry.

Evidence: the reviewer reproduced the mechanism with the project's own pytest —
a module fixture sleeping 8 s under `-o faulthandler_timeout=3
-o faulthandler_exit_on_timeout=true` exits pytest with code 1 and a traceback
dump during fixture setup. Locally warm, everything passes (2 passed in
38.70s); CI has never run this branch, so this is unproven on CI but the
mechanism is certain and the trigger likely. The fix must live in an
unprotected file — `ci.yml` and `gates/**` are protected, `pyproject.toml` is
not: either raise the timeout or re-arm the timer from a
`tests/cluster/conftest.py`.

Related budget note: even without the kill, the cold path estimates 3–6 min
inside the 10-min job, but the internal subprocess timeouts (build 600 s, kind
create 1200 s, load 900 s) sum far past the job budget — a hung run burns all
10 minutes and gets cancelled. Fails loudly, acceptable, but know it.

**2. Non-blocking — the RBAC test's mechanism is sound and proves what the
brief demands; coverage gaps are narrow.** `kubectl auth can-i --as
system:serviceaccount:shop:pager-duel-agent` issues a SelfSubjectAccessReview
with impersonation; the API server's authorizer evaluates the SA's full
identity (including its group memberships) against every applicable Role and
ClusterRole binding — the same final decision Task 10's token clients get.
Three caveats: only `get secrets` is proven denied (a stray `list secrets`
rule would slip through — none exists in `AGENT_ROLE_RULES`); cross-namespace
denial is untested (structurally guaranteed by the namespace-scoped Role);
token issuance/authentication is untested (Task 10's job). The `get
configmaps → yes` assertion is a good control proving the mechanism can answer
yes rather than blanket-denying. Commit 3231095's fix is correct and was
TDD-compliant: without `--subresource`, `can-i create pods` answers yes (the
Role allows pods create), so the test genuinely failed before it. The Role's
grants match design §10 exactly, with no secrets, no portforward/exec/attach/
proxy, no wildcards.

**3. Non-blocking — the fixture deletes a cluster the test did not create in
this run, deliberately.** `tests/cluster/test_cluster.py:489-491` deletes any
pre-existing `pager-duel-test` before creating its own. Commented (a killed run
leaves residue), the name is test-reserved, and `cluster_down` itself refuses
any name `kind get clusters` does not list, so no other cluster can be touched.
`kind get clusters` and `kind load` take no `--kubeconfig` (they act on docker
containers by name); every other kind/kubectl invocation names it.

**4. Minor — teardown and diagnostics gaps.** `install_stand_in`/`wait_ready`
run before the port-forward's try/finally; a failure there leaves objects, but
the module fixture's `cluster_down` wipes the cluster, so nothing escapes.
`forward.wait(timeout=10)` inside `finally` can raise `TimeoutExpired` and mask
the original failure. `_ok("docker", "info")` (line 389) has no timeout. The
`image` fixture's `docker build` uses `check=True` with `capture_output` — on a
CI failure the build's stderr is invisible.

**5. Minor — `_wait_for_port` catches only `OSError`** (line 415); an
`http.client.HTTPException` (IncompleteRead/BadStatusLine) would fail the test
instead of retrying. Low risk: `wait_ready` already guarantees Ready pods (the
frontend's readiness probe is `/healthz`), so the loop mostly waits for the
tunnel.

**6. Cosmetic.** `manifests.yaml` lacks a trailing newline. The stand-in
deployments run as root with no securityContext or resource limits (fine for an
ephemeral CI stand-in, worth revisiting before the real shop). 533 changed
lines exceeds the 400-line guideline but is under CI's 800 hard limit, and the
brief pins this scope.

### Checked and clean

Seven pinned signatures and both pinned test names match exactly; both tests
pass locally (2 passed in 38.70s) with `kind get clusters` showing nothing left
behind. Manifests match the brief: both deployments from Task 2's image,
`STANDIN_FAIL_CHECKOUT="false"` on the frontend, catalog ConfigMap wired via
`STANDIN_CATALOG=/etc/standin/catalog.json`, frontend and backend Services,
`STANDIN_BACKEND_URL` on the stable Service DNS name, `kind load` before apply,
`/healthz` in a readiness probe only, no liveness probe anywhere. Argument
arrays everywhere, no shell strings; subprocess timeouts on every call except
`_ok`. `kubectl auth can-i --subresource` exists in local v1.35.0 and in
kind-action's default v1.37.1; kind-action's `install_only` installs kubectl
before skipping cluster creation, so the tools fixture cannot silently skip in
CI. Gates, ruff, pyright and the fast suite (135) all pass. Commit messages
conventional with `Assisted-by:` lines.

## Check

All six findings CONFIRMED; the blocking one's chain verified end to end.

- **(a)** `pyproject.toml` lines 22–23 set the 120 s timeout and exit-on-timeout.
- **(b)** pytest 9.2.0's `faulthandler.py` lines 88–100: `pytest_runtest_protocol`
  is a wrapper that calls `faulthandler.dump_traceback_later(timeout, …,
  exit=exit_on_timeout)` before `yield` and cancels in `finally` — one timer
  per item covering setup, call and teardown. The local run's header confirms
  `configfile: pyproject.toml`, so the CI job picks these settings up too.
- **(c)** Reproduced with the project's own pytest: a module fixture sleeping
  8 s under `-o faulthandler_timeout=3 -o faulthandler_exit_on_timeout=true`
  printed `Timeout (0:00:03)!` with a stack through `pytest_runtest_setup` →
  `pytest_fixture_setup` → the sleeping fixture, and exited with code 1. The
  test body never ran.
- **(d)** `gates/protected.txt` line 6 protects `.github/workflows/ci.yml`;
  `pyproject.toml` is not listed. The ci.yml cluster job (lines 136–156) has
  exactly five steps — checkout, setup-uv, `helm/kind-action` with
  `install_only: true`, `uv sync --locked`, `uv run pytest tests/cluster` — no
  docker cache, no kind-image cache, `timeout-minutes: 10`. The changes job
  sets `cluster=true` whenever `tests/cluster` changed, so this PR's job runs,
  and the required `gate` fails on any cluster failure or cancellation.
  `gh run list --branch feat/cluster-lifecycle` is empty: CI has never
  exercised this branch.
- **(e)** The first item's setup+call chain sits inside that one timer: module
  fixture `image` (docker build, cold pull) → module fixture `test_cluster`
  (`kind create`, cold pull + kubeadm init) → test body (`kind load`, apply,
  `wait_ready` 180 s, port-forward, port wait up to 90 s).

Finding 2: `kubectl auth can-i` builds and POSTs a SelfSubjectAccessReview
(`pkg/cmd/auth/cani.go` lines 268–293); `--as` is impersonation (kubectl
help); `--subresource` exists in v1.35.0 and v1.37.1. `AGENT_ROLE_RULES`
matches design §10/§6: no secrets resource, subresources only `pods/log` and
`*/scale`, explicit lists, no wildcards. The three coverage gaps are accurately
stated. The TDD claim for 3231095 verified: the original test asserted
`allowed("create", "pods/portforward") == "no"` with no `--subresource`; kubectl
parses that as "the pod named portforward", the Role allows pods create, the
answer was yes, and the test genuinely failed before the fix.

Finding 3: verified in code — the pre-delete is commented and name-reserved;
`cluster_down` refuses names `kind get clusters` does not list; kind's load/get
commands take no kubeconfig flag (kind source cited).

Finding 4: all four claims check out against the committed code (install/
wait_ready before the try; `forward.wait` masking; `_ok` without timeout;
build stderr invisible on failure).

Finding 5: verified — the loop's only handler is `except OSError:`;
`HTTPException` derives from `Exception`, not `OSError`.

Finding 6: verified — `manifests.yaml` ends with `0` (no newline);
`rg "securityContext|resources:"` has no matches; the Dockerfile has no USER
line; 533 insertions, under the 800 cap.

Context note from the checker (not a finding): the checker's first cluster run
failed transiently — `kind load` reported "image not present locally" after a
successful build, and the RBAC test cascaded (the namespace is created by the
first test's install). A rerun passed cleanly (2 passed in 39.13s). Looks like
a transient docker-daemon hiccup on this box, not a code defect.

Supporting runs: fast suite 135 passed; pyright 0 errors; gates pass; cluster
tests 2 passed in 39.13s with `kind get clusters` showing nothing afterwards.

**Overall verdict: all six findings CONFIRMED — the blocking finding's kill
mechanism is proven end to end, and the remaining five are accurate as
written.**

## Response

**Finding 1 — fixed** (commit `fix(cluster): keep the hang-kill timer off the
slow cluster setup`). Proven test-first with the project's own tests: under
`-o faulthandler_timeout=3 -o faulthandler_exit_on_timeout=true`, the cluster
suite exited 1 with `Timeout (0:00:03)!` and a stack through
`src/pager_duel/cluster.py:58 _run` mid-setup — the exact cold-runner kill the
finding describes. The fix is a `tests/cluster/conftest.py` hook that cancels
the per-test timer for this directory only, keeping the 120 s hang-kill for the
fast suite (raising the global timeout would have given up that diagnostic for
every test to buy a number no slower than the CI job's own 10-minute kill).
After the fix, the same 3 s-timer command passed: `2 passed in 40.27s`,
`kind get clusters` → "No kind clusters found."

**Finding 2 — no action.** The reviewer and checker both concluded the
mechanism proves what the brief pinned; the narrow coverage gaps are either
structurally guaranteed (namespace-scoped Role) or pinned to Task 10 (token
issuance) in the plan. The `list secrets` gap is noted here: if a future change
adds rules to `AGENT_ROLE_RULES`, the denial list should grow with it.

**Finding 3 — no action.** Deliberate, commented, name-reserved, and the
checker confirmed no other cluster is reachable.

**Finding 4 — fixed** in the same commit: the image fixture now raises with the
build's stderr (a CI failure with the output swallowed is undiagnosable);
`forward.wait` in the `finally` catches `TimeoutExpired` and kills before
re-waiting, so a stuck port-forward cannot mask the test's own failure; `_ok`
has a 120 s timeout and treats a timeout as not-ok. These are failure-path
hardening with no success-path behavior change, mirroring the stderr-surfacing
pattern the implementer's own 3231095 commit established; the cluster suite
re-ran green afterwards (2 passed in 39.56s).

**Finding 5 — fixed**: `_wait_for_port` now retries on
`http.client.HTTPException` as well as `OSError`. Not separately testable —
the exception cannot be provoked deterministically through a healthy tunnel —
and the success path is unchanged.

**Finding 6 — fixed**: `manifests.yaml` ends with a newline. The
securityContext/resource-limits point is recorded for Task 13 (the real shop),
where the deployments stop being an ephemeral CI stand-in; adding them here
would be scope the brief does not pin. The 533-line size is noted in the PR
body; the brief pins these three files.

**Noted, not fixed — transient CI risk.** Two transient cluster-test failures
were observed across seven runs (the implementer's first-run `kubectl apply`
failure with stderr lost, the checker's `kind load` "image not present
locally"). Neither reproduced on rerun, and no retry was added on speculation;
if CI shows either again, the evidence will name the fix.

After the fixes: fast suite 135 passed; cluster suite 2 passed in 37.57s with
no cluster left; `ruff format --check` 32 files formatted; `ruff check` clean;
`pyright` 0 errors; `gates/run.py` exit 0.