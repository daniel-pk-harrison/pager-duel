# Review record: the Kubernetes client adapter (Task 10, PR 1 of 2)

This PR is the first of two splitting Task 10: it carries the real cluster
client adapter, the two-client wiring and the RBAC proof; the match state
machine, `load_break` and the break script are the second PR. The review
below happened before the review fixes, against the implementation commit
as first split (`f654e86`); the fixes amended it to `76fc6eb` (removing the
two functions that were dead code on this branch) and added `df3f6f3`.
One edit when copying the checker's report: its secrets-scan line quoted a
home-directory path pattern literally; it is reworded below, nothing else
changed.

## Review

# Review findings: feat/kube-client (f654e86) — Task 10, PR 1 of 2

Scope: the Kubernetes client adapter half of Task 10 — `src/pager_duel/kubeclient.py` (new), `agent_token`/`teardown` in `cluster.py`, the async-handler change and docstring updates in `tools.py`, the layout sentence in `docs/design.md`, and `tests/test_kubeclient.py`. The match state machine, `load_break` and the break script are PR 2 and are not judged here; their absence is not a finding.

Evidence base (all run read-only against the committed tree):

- `uv run pytest --ignore=tests/cluster -q` → "213 passed, 1 skipped in 34.94s"; the skip is `test_mcp_client_authenticates_as_agent` (no cluster up here).
- `uv run pytest tests/test_kubeclient.py -q` → "1 skipped in 0.04s".
- `uv run pyright` → "0 errors, 0 warnings, 0 informations". `uv run ruff format --check .` and `uv run ruff check .` → clean. `uv run python gates/run.py` → both gates pass.
- Library behaviour verified against the installed kubernetes 37.0.3 source, not memory: `RESTClientObject.request` passes the URL straight to the pool manager (a full host+path URL is correct) and streams the body (`preload_content=False`), so the `_request` `response.read()` is required and correct; dict bodies are `json.dumps`-ed; `contenttype_matches("application/merge-patch+json", "application", "json")` → True, so `patch` serialises; `RESTClientObject.__init__` reads `configuration.cert_file`/`key_file` at construction (rest.py:143-148); `load_kube_config` writes base64 cert data to temp files and sets `cert_file`/`key_file` (kube_config.py:509-523), which `build_clients` then clears before any `ApiClient` is constructed — the agent client's pool genuinely carries no client certificate, and `ssl_ca_cert` is untouched so TLS verification holds.
- `except subprocess.TimeoutExpired, OSError:` in the test (Python 3.15, PEP 758) compiles — `py_compile` clean, pyright clean. Not a finding.

## Findings

### 1. The RBAC proof test never runs in any CI job, so a wiring regression cannot fail a gate — BLOCKING

- **Place:** `tests/test_kubeclient.py:36-43` (the test and its skip guard), with `.github/workflows/ci.yml:80` (fast job: `uv run pytest --ignore=tests/cluster`) and `.github/workflows/ci.yml:156` (cluster job: `uv run pytest tests/cluster`).
- **Problem:** The test collects in the fast job but skips there — a fresh CI checkout has no `.cluster/` (gitignored, `.gitignore:13`) and no cluster. The cluster job brings a cluster up but runs only `tests/cluster`, which does not include this file. So the one automated proof of the two-client pin — the deliverable this PR exists for — executes on no machine that gates a merge. Secondary: when the test does run for real (owner's PC, fast suite), it is under `faulthandler_timeout = 120` with `faulthandler_exit_on_timeout = true` (`pyproject.toml:27-28`), which `tests/cluster/conftest.py:30-31` deliberately cancels for cluster tests; the test's own `finally` allows `kubectl delete namespace` up to 300 s (`test_kubeclient.py:75-80`), so one namespace stuck Terminating kills the whole fast-suite process mid-run with a thread dump.
- **Consequence:** Concretely: delete `agent_configuration.cert_file = None` / `key_file = None` (`kubeclient.py:184-185`) or pass the admin configuration to `make_server` in PR 2's `play_match`. The agent client then authenticates with the kind admin certificate — the agent is cluster-admin, Secrets readable, every namespace reachable — and the full CI suite stays green, because the only test that would catch it skips in the fast job and is not selected in the cluster job. North star §10 ("Neither agent can reach the host machine, other namespaces, or secrets. Cluster permissions enforce this") and design §18 lose their only enforcement point, and the recorded matches would claim a boundary that does not exist.
- **Fix direction:** Move the test to `tests/cluster/` and take the session `test_cluster` fixture (which creates the project's own kind cluster and writes `.cluster/kubeconfig` — the same path the test already uses). The CI cluster job already runs that directory whenever src or tests change, at no extra cost, and the conftest already cancels the faulthandler kill and skips cleanly where Docker is absent. The move also retires the guard helpers (`_ok`, `_project_cluster_up`) and the carry-over concern they encode (the guard proves *a* live API server is reachable, not the project's named cluster — flagged in the split report). The fix is ~15 net lines and this PR is at 294 counted lines against the 800 cap.

### 2. Every adapter method except `request` ships with zero test coverage, and nothing statically pins the two-protocol superset — non-blocking

- **Place:** `src/pager_duel/kubeclient.py:99-171` (`request`, `get`, `list`, `apply`, `patch`, `delete`, `restore`, `logs`, `events`, `_complete`); `tests/test_kubeclient.py` exercises only `request` and `build_clients`.
- **Problem:** The SSAR test goes through `KubernetesClient.request` (a raw pass-through) and never touches path construction, the 404→`None` mapping in `get`, create-or-replace with the live `resourceVersion` in `apply`, the `known_good` lookup in `restore`, or the `logs`/`events` paths. PR 2's `FakeClient` is a fake of the protocol, not the adapter, so it pins nothing here either. The split report confirms no adapter unit tests were ever written. Likewise, no test or type-checked assignment proves `KubernetesClient` satisfies both `snapshot.Client` and `tools.KubeClient` — pyright passes only because nothing assigns the class to either protocol.
- **Consequence:** A wrong plural in `_KIND_PATHS` (`kubeclient.py:30-36`), a dropped `quote(..., safe="")`, or a `get` that stops mapping 404 to `None` (which would turn `snapshot.apply_diff`'s "does not exist" refusals into crashes) passes every gate and surfaces only inside a real match, where the referee is mid-flight. The quoting requirement from the review checklist is implemented (verified at lines 104, 108, 127, 132, 138, 149, 155) but unpinned.
- **Why non-blocking:** the brief pins only the SSAR test; the tools layer validates names (`tools.py:122-130`) before they reach the client, so the quoting gap is defence-in-depth, not a live injection; and the natural home for stubbed-rest-client tests (path building, 404 mapping, restore lookup, a type-checked protocol assignment) is PR 2's `test_match.py` session, which is already branched. Recommend adding them there rather than reopening this PR.

### 3. `teardown` and `serves` are dead code on this branch — non-blocking

- **Place:** `src/pager_duel/cluster.py:174-176` (`teardown`), `src/pager_duel/kubeclient.py:46-49` (`serves`).
- **Problem:** Neither is called anywhere on `feat/kube-client`; `agent_token` is (via `build_clients`). `AGENTS.md`: "Build only what the current task needs. No unused code."
- **Consequence:** None at runtime; the risk is a dropped thread if PR 2 never lands. The split report explicitly declares both as PR 2 consumption (`play_match`'s default `teardown`, `_World.reset`'s `serves(kind)`), and PR 2 merges immediately after this one, so this is a record-keeping note, not a demand to cut them now.

## Checked, no finding

- **Superset shape:** `KubernetesClient` carries all four `snapshot.Client` methods (`snapshot.py:37-46`) and all eight `tools.KubeClient` methods (`tools.py:83-105`) with matching signatures and return types (`ResourceState` is `dict[str, Any]`).
- **Two-client pin mechanics:** the token is issued by `kubectl create token` as an argument array through `_kubectl` (`cluster.py:167-171`); `build_clients` takes `lifetime_s` as a required keyword (PR 2 supplies match time + ten minutes per the brief); the agent's `Configuration` is cleared of `cert_file`/`key_file` before its `ApiClient`/pool manager exists, so the Bearer token is the agent client's only credential and no admin identity leaks through the certificate (verified against the installed library source, above).
- **Every network call is bounded:** `_request` passes `_request_timeout=self._timeout_s` (30 s default, `kubeclient.py:90`) on all seven call sites.
- **Error semantics fit the consumers:** `get` returns `None` only on 404 (`snapshot.apply_diff` relies on that), other statuses raise `KubernetesError` with the HTTP status; `tools.on_call_tool` turns any of it into a readable tool error, never a protocol crash.
- **`restore`** strips top-level `status`, reuses `apply`, and therefore POSTs a recreate when the breaker deleted the resource — the repair the tool promises.
- **Async fix in `tools.py:426`:** `await asyncio.to_thread(handler, arguments)` keeps the loop free during blocking client calls; `_Refused`/`KeyError`/`TypeError`/`ValueError`/`Exception` raised in the worker thread still propagate to the same handlers; the fast suite (which drives `on_call_tool`) passes.
- **URL quoting** on every path parameter and `urlencode` on every query string (lines cited in finding 2); `logs` drops an empty container argument; `events` field-selects on `involvedObject.name`, which the agent's Role grants (`events` get/list, `cluster.py:28`).
- **The design.md sentence** (line 133) is a clarification consistent with the existing RBAC: the agent Role is namespace-scoped, the allowlist still refuses every write to the inventory, and the referee still re-checks the inventory at validation.
- **No secrets or private paths** in the diff; commit carries the credit line; PR size 294 counted lines.

## Verdict

**request-changes** — one blocking finding: the SelfSubjectAccessReview proof, this PR's central deliverable, skips in the fast CI job and is not selected by the cluster job, so a two-client wiring regression (including re-leaking the admin certificate into the agent client) passes every gate; moving the test onto `tests/cluster/`'s `test_cluster` fixture fixes it within this PR's size budget.

## Check

# Check of the review findings: feat/kube-client (f654e86)

Method: every finding reproduced against the committed tree at f654e86 with
read-only commands; library behaviour verified against the installed
kubernetes 37.0.3 in `.venv`, not memory. Spot-checks of the reviewer's
evidence base re-run here.

## Finding 1 — the RBAC proof test never runs in any CI job — CONFIRMED (blocking)

Commands and evidence:

- `rg -n "kubeclient|build_clients|agent_token" tests/ src/` — the only caller of
  `build_clients` in the whole repo is `tests/test_kubeclient.py`; no file in
  `tests/cluster/` references `kubeclient` at all.
- `.github/workflows/ci.yml:80` (checks job, Tests step):
  `uv run pytest --ignore=tests/cluster --durations=10 --durations-min=1`.
  This collects `tests/test_kubeclient.py`, but the guard skips it on a fresh
  CI checkout: `_project_cluster_up()` returns False at
  `KUBECONFIG.exists()` because `.cluster/` is gitignored (`.gitignore:13`,
  confirmed: the line `.cluster/` sits under the "Local state" comment). This
  holds whether or not the runner happens to have docker/kind/kubectl.
  `uv run pytest tests/test_kubeclient.py -q` here → "1 skipped in 0.04s".
- `.github/workflows/ci.yml:156` (cluster job): `uv run pytest tests/cluster`.
  That directory contains only `conftest.py`, `test_checks.py`, `test_cluster.py`
  (`ls tests/cluster/`), so `tests/test_kubeclient.py` is not selected there
  even though the cluster job does run for this PR (the `changes` job sets
  `cluster=true` for any non-docs/src/tests change, `ci.yml:39`).
- The regression scenario survives: deleting `agent_configuration.cert_file = None`
  / `key_file = None` (`kubeclient.py:184-185`, confirmed by `rg -n "cert_file|key_file"`)
  changes nothing any CI job executes, because the only test that exercises
  `build_clients`' credential handling skips in the fast job and is not selected
  in the cluster job. The cluster job's
  `test_agent_rbac_denies_what_the_design_denies` (`tests/cluster/test_cluster.py:128`)
  cannot catch it: it proves the Role manifest with `kubectl auth can-i --as`,
  which never touches the Python client's certificates or token.
- The mechanism the finding relies on is real in the installed library
  (kubernetes 37.0.3): `RESTClientObject.__init__` reads
  `configuration.cert_file`/`key_file` into `pool_args` at construction
  (`client/rest.py`, `pool_args = {... "cert_file": configuration.cert_file,
  "key_file": configuration.key_file, ...}`), and `load_kube_config` populates
  those from base64 cert data written to temp files
  (`config/kube_config.py`, `_load_cluster_info`: `self.cert_file =
  FileOrData(self._user, 'client-certificate', ...).as_file()` and the same for
  `client-key`). So an uncleared configuration genuinely hands the agent client
  the admin certificate.
- Secondary faulthandler claim, also confirmed: `pyproject.toml:27-28` sets
  `faulthandler_timeout = 120` and `faulthandler_exit_on_timeout = true`;
  `tests/cluster/conftest.py:30-31` cancels the dump per test
  (`faulthandler.cancel_dump_traceback_later()`), so the protection exists only
  in `tests/cluster/`. The test's `finally` allows `kubectl delete namespace`
  up to 300 s (`tests/test_kubeclient.py:74-79`; the finding cites 75-80,
  off by one line, immaterial), inside the test's own duration — a namespace
  stuck over 120 s would exit the fast-suite process.
- The fix direction is feasible as described: `tests/cluster/conftest.py`'s
  session `test_cluster` fixture writes the same `.cluster/kubeconfig` path the
  test already uses (`conftest.py:27`, `conftest.py:73-83`), names the cluster
  `pager-duel-test` (AGENTS.md-compliant), skips cleanly without Docker, and
  the faulthandler kill is already cancelled there.

No correction to the stated consequence.

## Finding 2 — adapter methods untested, superset unpinned — CONFIRMED (non-blocking)

- `tests/test_kubeclient.py` calls only `kubeclient.build_clients` and
  `client.request` (the `allowed` helper posts a SelfSubjectAccessReview).
  `rg -n "kubeclient" tests/` shows this file is the only test that imports the
  module — so `get`, `list`, `apply`, `patch`, `delete`, `restore`, `logs`,
  `events`, `_complete`, `_collection` and `serves` have zero test coverage
  anywhere, fast suite or cluster suite.
- Nothing pins the protocol superset: `rg` for assignments of `KubernetesClient`
  to `snapshot.Client` or `tools.KubeClient` finds none; the tests use
  `FakeKubeClient` (`tests/test_tools.py:49`, `tests/test_agents.py:71`).
  `pyrightconfig.json` runs strict mode over `src` and `tests`, but strict mode
  only checks protocol conformance at an assignment, which never happens — so
  the reviewer's statement that pyright passes because nothing assigns the class
  is accurate.
- The claimed dependencies are real: `snapshot.apply_diff` relies on
  `client.get` returning `None` (`src/pager_duel/snapshot.py:107,118`); the
  tools layer validates names before the client sees them
  (`src/pager_duel/tools.py:122-130`, `_NAME_RE` + `_name`, confirmed);
  quoting is implemented at exactly the cited lines (`kubeclient.py:104,108,127,
  132,138,149,155`, all `quote(..., safe='')`).
- The split report confirms "no adapter unit tests were ever written"
  (Judgment call 3: "No adapter unit tests existed to move").
- The non-blocking reasoning stands: the brief pins only the SSAR test, and the
  natural home for stubbed-adapter tests is PR 2's session.

## Finding 3 — `teardown` and `serves` are dead code on this branch — CONFIRMED (non-blocking)

- `rg -n "def serves|def teardown" src/` → `kubeclient.py:46`,
  `cluster.py:174`. `rg` for callers across `src/` and `tests/` finds none on
  `feat/kube-client` (the only other hits are docstrings/comments and
  `test_cluster.py`'s unrelated `..._serves_checks` name). `agent_token` is
  called, by `build_clients` (`kubeclient.py:182`).
- PR 2 consumption verified against the local `feat/match-state-machine` branch:
  `git show 650d9e2:src/pager_duel/match.py` imports `build_clients, serves`
  (line 26), calls `serves(kind)` (line 237) and `cluster.teardown(kubeconfig)`
  (line 384). So both functions are genuinely consumed one merge later.
- One correction to the finding's wording: the split report explicitly declares
  `serves` as PR 2 consumption (Judgment call 1) but never mentions `teardown`;
  the teardown consumption comes from the task brief ("tearing the cluster down
  in a `finally`") and branch 2's code. Immaterial — the substance ("PR 2
  consumes both") is true.

## Spot-checks of the reviewer's sound claims

- `uv run pytest tests/test_kubeclient.py -q` → "1 skipped in 0.04s". Matches.
- `uv run python gates/run.py` → "gate: no_home_paths / gate: strict_types /
  gates exit: 0". Matches.
- `uv run pytest --ignore=tests/cluster -q` → "213 passed, 1 skipped in 35.13s".
  Matches the reviewer's "213 passed, 1 skipped".
- No home-directory paths or secrets in the diff: a case-insensitive scan for
  home-directory patterns, Windows user paths, and key/secret/token strings over
  `.superpowers/sdd/m1/review-11e56c6..f654e86.diff` hits only the words
  "Secrets"/"secrets" in prose about the RBAC design and the `token=token`
  variable in `build_clients`. The `no_home_paths` gate also passes.
- Library claims re-verified in `.venv` (kubernetes 37.0.3): `contenttype_matches`
  pattern `'{type}/(?:[^+;]+\+)?{subtype}...'` matches
  `application/merge-patch+json` against `("application", "json")` (True);
  dict bodies are `json.dumps`-ed (`client/rest.py:307`); the request paths
  stream (`preload_content=False`, `client/rest.py:267`), so `_request`'s
  `response.read()` is required.

## Verdict

**request-changes stands.** Finding 1 is confirmed with its stated consequence
intact: the only test that exercises `build_clients`' two-client wiring skips
in the fast CI job and is not selected by the cluster job, so a credential
regression passes every gate; findings 2 and 3 are confirmed as filed, both
non-blocking.

## Response

All three findings were confirmed by the checker, so all three were fixed.
The fixes were applied by a fix agent against the brief above; its report is
summarized here with the evidence it cited.

**Finding 1 (blocking) — fixed.** `test_mcp_client_authenticates_as_agent`
moved from `tests/test_kubeclient.py` to a new `tests/cluster/test_kubeclient.py`
taking the conftest's session `test_cluster` fixture, so the CI cluster job
runs it. The exact wiring proof is kept: through the wired clients,
SelfSubjectAccessReview says the agent may get configmaps and may not get
secrets; the admin control passes both. The test's namespace is deleted in a
`finally`; the old runtime guards are gone and the fast suite no longer skips.

Failure proof, as required for a behavior-affecting fix — the moved test run
against a live kind cluster with the two `cert_file`/`key_file` clearing lines
in `build_clients` temporarily deleted:

```text
>           assert allowed(agent, "secrets") is False
E           AssertionError: assert True is False

tests/cluster/test_kubeclient.py:61: AssertionError
FAILED tests/cluster/test_kubeclient.py::test_mcp_client_authenticates_as_agent
1 failed in 38.23s
```

Lines restored, same command: `1 passed in 38.41s`. Teardown verified:
`kind get clusters` → "No kind clusters found.", kubeconfig removed, no kind
containers left.

**Finding 2 — fixed, in this PR rather than PR 2.** The reviewer suggested
deferring the adapter tests to PR 2's session; ruled against: PR 2 is already
at 689 counted lines against the 800 cap, and the tests belong with the code
they cover. `KubernetesClient.__init__` gained a keyword-only `rest` seam
(typed `object`, tests-only, behavior identical when absent) and
`tests/test_kubeclient.py` now carries five offline unit tests: the static
protocol-superset pin (verified to bite — renaming `logs` on the adapter makes
pyright report `Type "KubernetesClient" is not assignable to declared type
"KubeClient"`), URL-quoting of a path parameter, 404→`None` in `get`,
`restore` re-applying the known-good manifest without `status`, and `apply`
carrying the live `resourceVersion` on replace.

**Finding 3 — fixed.** `serves` and `teardown` moved off this branch (the
implementation commit amended `f654e86` → `76fc6eb`) and re-added inside PR
2's commit, where `match.py` consumes them. Both branches gate-green after
the move; PR 2 rebased via `--onto` (a plain rebase replayed the superseded
commit) to `9a55d8a`.

**Gates after the fixes** (`feat/kube-client` at `df3f6f3`): ruff format and
check clean; pyright 0 errors; `uv run pytest --ignore=tests/cluster -q` →
218 passed (the skip is gone, five unit tests added); `gates/run.py` exit 0.
Counted lines: 407 — over the 400 guideline by seven, the growth being the
review's own fix requirements; well under the 800 cap.

Nothing was left unfixed. Two notes carried forward: the full `tests/cluster`
suite was not re-run locally (only the moved module, twice — CI's cluster job
runs all of it), and the moved test's fixture chain builds the stand-in image
though the RBAC proof does not use the shop (existing conftest design;
splitting it would touch a shared seam for no CI saving).