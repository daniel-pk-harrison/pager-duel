# Review record: the allowlisted MCP tool server

Task 8 of the milestone 1 plan is ~1040 counted lines, over the 800-line pull
request cap, so it is two pull requests at the module seam: the model adapter
merged first with its own record (`docs/reviews/models-adapter.md`); this one
carries the tool server (`src/pager_duel/tools.py`).

Both subagent reports below are copied as written. One edit: the reviewer's
"enforcement verified" summary contained a literal home-directory path prefix
in its own sentence about their absence; the phrase was reworded so the
committed file passes the no-home-paths gate. No finding changed.

## Review

Reviewed read-only. Evidence: `uv run pytest tests/test_tools.py -v` (5 passed
in 0.38s), `uv run pytest --ignore=tests/cluster -q` (204 passed),
`uv run ruff format --check .` / `ruff check .` / `pyright` (all clean),
`uv run python gates/run.py` (exit 0), and a set of adversarial probes run in
memory against the real server through the real MCP client (`mcp.Client(server)`),
recording what reached the fake `KubeClient` and `MonitoringReader`.

Enforcement verified end to end, no blocking escape found:

- Per-side handler map built only from `_SIDE_TOOLS` (tools.py:371-373):
  unknown or wrong-side names are refused before any handler runs
  (`"K8s_Get"`, `k8s_exec`, and an on-call `k8s_apply` all refused;
  probe-confirmed).
- The mcp low-level `Server` performs no argument validation against
  `inputSchema` (checked in the installed 2.3.0 source), so `_check_unknown`
  (tools.py:387) plus the per-handler checks are the only validation — and
  they are in place: extra arguments refused, required arguments checked with
  `_str`/`_need`, `replicas` rejects bool and float.
- Kind allowlist is exact and case-sensitive (`"deployment"`, `"Secret"`
  refused).
- `k8s_apply` refuses a stated `metadata.namespace` that differs (including
  `"Shop"`, `"shop "`), refuses a missing or non-string name, and refuses
  inventory kinds/names; a `namespace: null` manifest is treated as unstated
  and applied to the server namespace, which is correct.
- Inventory writes refused for every write tool on both sides, including
  `repair_restart_shop` skipping inventory Deployments (probe-confirmed
  against the fake).
- `repair_scale` and `repair_rollout_restart` enforce the Deployment-only
  rule; both check the inventory.
- Monitoring: the endpoint list is per tool and exact-matched on the path
  before `?` (tools.py:139-145). Cross-tool confusion refused (a Jaeger path
  on `metric_query`, a Prometheus path on `trace_query`), absolute URLs and
  `//` refused, traversal subpaths like `/jaeger/ui/api/v3/traces/abc`
  refused. Refusals happen before the reader is called (probe-confirmed:
  `reader.calls` empty until an on-list query).
- Logging: one `log.info` after every outcome, including refusals and generic
  errors (tools.py:398). `_json` escapes control characters, so model-supplied
  arguments cannot inject log lines. No Secret can be read or written (kind
  gate + inventory), and model API keys never flow through tool arguments or
  results, so nothing sensitive rides a logged call.
- Tests are hermetic: in-memory `Client(server)`, fakes only, injected clock,
  no sleeps, no network, no ordering dependence. Each pinned test can fail:
  the allowlist test asserts `client.calls == []` and the exact tool surfaces;
  the monitoring test asserts `reader.calls == []` before the on-list queries
  and the exact reader call list after; the inventory test asserts every
  refusal per side and the restart-shop skip; the writable test asserts the
  exact client calls.
- Lockfile additions are the mcp + kubernetes transitive closure at the stated
  versions (mcp 2.3.0, kubernetes 37.0.3, httpx 0.29.0). No home-directory
  paths in the diff; gates pass.

### Findings

1. **Resource names are passed to the client unvalidated.**
   Place: `src/pager_duel/tools.py` — `k8s_get`/`k8s_patch`/`k8s_delete`/
   `k8s_logs`/`repair_restore`/`repair_scale`/`repair_rollout_restart` take
   `name` through `_str`, which only checks "non-empty string"
   (tools.py:109-112).
   Problem: names containing `/`, `..`, spaces or newlines pass every check and
   reach the `KubeClient` verbatim (probe:
   `k8s_patch kind=Deployment name="frontend/../etc"` →
   `('patch', 'shop', 'frontend/../etc', {})` recorded on the fake client).
   Consequence: if Task 10's adapter interpolates the name into a URL path
   without quoting — the generated kubernetes python client does not URL-encode
   path parameters — the request path could leave the `/namespaces/shop/`
   segment. It is still not a confirmed cross-namespace write: the API server
   rejects malformed names and the agent RBAC is scoped to `shop` (the design's
   stated boundary, design section 18). But the server's own "writes stay
   inside" guarantee should not depend on a downstream client's encoding.
   Blocking: no — hardening; fix here (a DNS-1123 subdomain regex on every name
   argument, ~5 lines) before Task 10 wires the real client, and make Task 10's
   review confirm quoting either way.

2. **Optional arguments are not type-validated.**
   Place: `src/pager_duel/tools.py:218-225` (`k8s_logs`, `k8s_events`).
   Problem: `container` and the optional `name` on `k8s_events` bypass `_str`;
   the SDK validates nothing. Probe: `container={"a": 1}` and `name=5` both
   reached the client.
   Consequence: type-confused values travel to the client boundary; a sloppy
   adapter could interpolate them into a path or query. Same class as finding
   1, smaller blast radius.
   Blocking: no — validate optionals the same way as required ones.

3. **Patch bodies are not inspected.**
   Place: `src/pager_duel/tools.py:200-209` (`k8s_patch`, reached by
   `repair_patch`).
   Problem: any dict passes, including `metadata.namespace` or `metadata.name`
   changes (probe: `{"metadata": {"namespace": "kube-system"}}` reached the
   client).
   Consequence: the Kubernetes API makes namespace and name immutable on an
   existing resource, so there is no escape today; the model can still express
   the intent and the server forwards it. Cheap to refuse patches that touch
   `metadata.namespace`/`metadata.name` for symmetry with `k8s_apply`'s
   stated-namespace check.
   Blocking: no.

4. **`Pod` is a writable kind the inventory cannot cover.**
   Place: `src/pager_duel/tools.py:42` (`ALLOWED_KINDS`),
   `src/pager_duel/snapshot.py:33` (`KINDS` excludes Pod).
   Problem: the breaker may delete or patch Pods, and Pod names are
   auto-generated, so the install-time inventory (written at install, design
   section 6) cannot enumerate the Pods of monitoring Deployments; the
   referee's snapshot diff also never sees a Pod.
   Consequence: mid-match, the breaker can knock a Prometheus or Jaeger pod
   over. The Deployment controller recreates it, so this is transient
   disruption, not a durable write, and rule 5's independent recheck does not
   cover it. Consider dropping `Pod` from the writable set (keep it for
   `k8s_get`/`k8s_list` reads) or recording the decision and its reason in the
   design doc, as AGENTS.md requires for silent points.
   Blocking: no.

5. **The chart-derived endpoint claim is not verifiable in this repo yet.**
   Place: `src/pager_duel/tools.py:11-13` (docstring) and
   `MONITORING_ENDPOINTS` (tools.py:45-54).
   Problem: the docstring states as fact that "the v3 trace paths are the only
   ones Jaeger 2.21+ serves in this chart (`base_path: /jaeger/ui`)", but the
   monitoring install (Task 13, `shop/real/`) does not exist yet, so nothing in
   the repo confirms the paths, and the log store `/_search` should be
   cross-checked against the design's named store (OpenSearch).
   Consequence: a wrong entry here over-refuses on-call monitoring — a
   functional failure Task 14's real tests would catch — not a security hole,
   because the list is the first gate and the reader enforces its own copy
   derived from the install record (design section 10). Action: verify or
   soften the docstring claim, and reconcile this list with Task 13's install
   record when it lands.
   Blocking: no.

6. **The inventory entry format is an unenforced cross-task contract.**
   Place: `src/pager_duel/tools.py:132-136` (`_check_write`) and tools.py:275
   (`repair_restart_shop`).
   Problem: refusals hinge on exact `f"{Kind}/{name}"` string matches against a
   `frozenset[str]` that Task 13 will populate from `shop/real/inventory.yaml`.
   No code, gate or test ties the two formats together yet.
   Consequence: if Task 13 writes entries in a different casing or shape (say
   lowercase kinds), every inventory refusal silently no-ops — the security
   boundary fails open — and only the referee's rule-5 recheck would notice,
   after the fact. When Task 13 lands, add a shared constant or a gate that
   checks the inventory file's format.
   Blocking: no.

7. **`test_every_call_is_logged` pins less than its name claims.**
   Place: `tests/test_tools.py:187-202`.
   Problem: it exercises two `k8s_get` calls (one allowed, one refused) and
   would fail if logging were removed, but it does not cover a refused tool
   name, a monitoring call, or the generic error path.
   Consequence: a future refactor that moves logging into one branch could keep
   this test green while dropping other calls. Enforcement is a single
   `log.info` at tools.py:398 today, so the risk is regression-only. Add one
   refused-name and one monitoring call to the same test.
   Blocking: no.

8. **Blocking client calls run inside the async handler.**
   Place: `src/pager_duel/tools.py:378-388` (`on_call_tool` is `async def`,
   handlers are synchronous), and tools.py:270-280 (`repair_restart_shop` does
   a list plus N sequential patches).
   Problem: the real kubernetes client performs blocking HTTP; called directly
   from the async handler it stalls the server's event loop for the duration.
   House rules say wrap blocking I/O in `asyncio.to_thread`.
   Consequence: with one agent per server and one in-flight call, impact is
   small, and the design keeps the client synchronous (as `snapshot.Client`
   is). Note it for Task 10's wiring rather than restructure here.
   Blocking: no.

### Verdict

approve — 8 findings, 0 blocking, 8 non-blocking (findings 1, 2, 3 are cheap
hardening in this module and should ideally land here or in Task 10's review;
4, 5, 6 are cross-task follow-ups to record; 7, 8 are test/robustness notes).

## Check

Checked read-only against the reviewer's 8 findings. Evidence is commands run
in this session. Baseline first: `uv run pytest tests/test_tools.py -v` →
**5 passed in 0.39s**. Installed versions match the reviewer's claim:
`mcp 2.3.0`, `kubernetes 37.0.3`, `httpx 0.29.0`.

### Finding 1 — Resource names passed to the client unvalidated — CONFIRMED

`_str` (tools.py:109-112) checks only "non-empty string"; a probe through the
real MCP client recorded the value verbatim on the fake client:

```text
k8s_patch name="frontend/../etc" -> error=False {"patched": "Deployment/frontend/../etc"}
k8s_delete name="a\nb"           -> error=False {"deleted": "ConfigMap/a\nb"}
client calls: [('patch', 'Deployment', 'shop', 'frontend/../etc', {}), ('delete', 'ConfigMap', 'shop', 'a\nb')]
```

Stated consequence is accurate, including its own hedge: the escape depends on
a downstream client's encoding, the API server rejects malformed names, and
RBAC is scoped to `shop` (design section 18). A name variant with trailing
space (`"otel-collector "`) also passes the exact inventory match, but
Kubernetes DNS-1123 naming means it addresses a different (rejected) resource,
not the inventory one. The proposed DNS-1123 regex hardening is sound.

### Finding 2 — Optional arguments not type-validated — CONFIRMED

Probe:

```text
k8s_logs {"name": "frontend", "container": {"a": 1}} -> ('logs', 'shop', 'frontend', {'a': 1})
k8s_events {"name": 5}                               -> ('events', 'shop', 5)
k8s_events {"name": {"x": 1}}                        -> ('events', 'shop', {'x': 1})
```

All reached the client; the MCP layer performs no `inputSchema` validation
(also confirmed: a wrongly-typed required argument reached `k8s_events` rather
than being refused at the protocol). Same class as finding 1, correctly rated
non-blocking.

### Finding 3 — Patch bodies not inspected — CONFIRMED

Probe:

```text
k8s_patch patch={"metadata": {"namespace": "kube-system"}} -> ('patch', 'Deployment', 'shop', 'frontend', {'metadata': {'namespace': 'kube-system'}})
k8s_patch patch={"metadata": {"name": "other"}}            -> ('patch', 'Deployment', 'shop', 'frontend', {'metadata': {'name': 'other'}})
```

The server forwards both; the reviewer's stated consequence (Kubernetes makes
namespace and name immutable, so no escape today, but the intent passes
through) matches the code path at tools.py:200-209.

### Finding 4 — `Pod` is a writable kind the inventory cannot cover — CONFIRMED

Code: `ALLOWED_KINDS` includes `"Pod"` (tools.py:42); `snapshot.KINDS` is
`("Deployment", "Service", "ConfigMap", "NetworkPolicy")` (snapshot.py:33).
`rg -n "Pod"` over `docs/design.md` and `docs/north-star.md` returns nothing —
the decision to make Pod writable is recorded nowhere, which AGENTS.md requires
for silent points. Probe against the real server:

```text
ALLOWED_KINDS: ['ConfigMap', 'Deployment', 'NetworkPolicy', 'Pod', 'Service']
snapshot KINDS: ('Deployment', 'Service', 'ConfigMap', 'NetworkPolicy')
list Pod is_error: False | delete is_error: False | patch is_error: False
client calls: [('list', 'Pod', 'shop'), ('delete', 'Pod', 'shop', 'otel-collector-7d9f-x2k1p'),
               ('patch', 'Pod', 'shop', 'otel-collector-7d9f-x2k1p', {'spec': {'nodeName': ''}})]
```

A breaker lists Pods, finds a monitoring Pod by its generated name and deletes
or patches it: the inventory holds `Deployment/otel-collector` (written at
install from the chart's component map, which names components, not generated
Pod names) and `_check_write` is an exact `f"{kind}/{name}"` match. Consequence
as stated holds: transient disruption (the Deployment controller recreates the
Pod), and the referee's rule-5 snapshot diff never sees a Pod change because
the snapshot does not cover the kind.

### Finding 5 — Chart-derived endpoint claim not verifiable in this repo — CONFIRMED, with the repo evidence the finding asked for

What the repo holds:

- `shop/` contains only `standin/` (the synthetic CI shop). `shop/real/` does
  not exist; Task 13 in `docs/plans/m1.md` is where `shop/real/values.yaml`
  and `inventory.yaml` are created.
- `rg -i "base_path|/jaeger|api/v3|/_search|2\.21"` over the repo (minus the
  diff and the module itself) finds no chart values, no install record, and no
  other mention of `base_path` or a Jaeger version. The only repo support for
  the v3-only claim is north-star.md:132 ("The trace store's older API was
  missing... only its v3 API answered") and design.md:135.
- The design names the log store OpenSearch (design.md:125); `/_search` is the
  OpenSearch/Elasticsearch search endpoint, so the entry is *consistent* with
  the named store, but nothing in the repo confirms the deployed path.

So the docstring states "Jaeger 2.21+" and "`base_path: /jaeger/ui`" as fact
with no repo artifact behind them. The stated consequence is right and the
check verified its direction: every entry is exact-matched, so a wrong entry
over-refuses (functional failure, caught by Task 14's real tests); it cannot
under-refuse, because the server performs no HTTP itself and all listed paths
are query endpoints. One nuance the finding understates: until Task 14 lands,
this list is the *only* gate — the reader's own copy does not exist yet. That
does not change the security rating, since no code in this module makes network
calls.

### Finding 6 — Inventory entry format is an unenforced cross-task contract — CONFIRMED, with the stated consequence corrected

Code: `_check_write` (tools.py:132-136) and `repair_restart_shop` (tools.py:275)
hinge on exact `f"{Kind}/{name}"` matches against a `frozenset[str]`.
`rg -i inventory` over `src/`, `gates/`, `tests/` finds the format consumed by
`referee.py:64,89` (`not touched & inventory`) and nothing that ties a YAML
file's shape to it; `gates/checks/` holds only `no_home_paths.py` and
`strict_types.py`; `shop/real/inventory.yaml` does not exist. The contract is
indeed unenforced.

Correction: the finding says "only the referee's rule-5 recheck would notice,
after the fact". It would not. Rule 5 compares the *same-format* frozenset
(`referee.py:89`), so a YAML written in a different casing or shape makes the
intersection empty and rule 5 passes silently too — both the allowlist and the
referee fail open together. Task 13's planned `test_inventory_matches_the_install`
checks that inventory entries *exist in the cluster*, not that their string
form matches what `tools.py` and `referee.py` compute. The fail-open gap is
wider than the finding states, which strengthens the recommended follow-up
(shared constant or gate when Task 13 lands).

### Finding 7 — `test_every_call_is_logged` pins less than its name claims — CONFIRMED

tests/test_tools.py:187-202 exercises exactly two `k8s_get` calls (one allowed,
one refused for kind) and asserts on their records. It covers no refused tool
name, no monitoring call, and no generic-error path. The current enforcement is
a single `log.info` after the try/except (tools.py:398), so all paths log
today; the risk is regression-only, as stated. Non-blocking, correctly rated.

### Finding 8 — Blocking client calls run inside the async handler — CONFIRMED

`on_call_tool` is `async def` (tools.py:378) and every handler is synchronous;
`repair_restart_shop` (tools.py:270-280) does one `list` plus N sequential
`patch` calls per Deployment. With a real (blocking) kubernetes client wired in
by Task 10, each call stalls the event loop for its duration. The house rule
(asyncio.to_thread for blocking I/O in `async def`) applies; the reviewer's
rated impact (one agent per server, one in-flight call, small) is fair, and
noting it for Task 10 rather than restructuring here is the right call for this
PR.

### Spot-checks of the approve verdict

**No input route escapes (verified, 43 adversarial shapes, 0 escapes).** A
scratch probe drove the real server through the real `mcp.Client`, covering all
four requested shape families:

- *Casing*: tool names `K8s_Get`, `K8S_APPLY`, `"k8s_get "` (trailing space);
  kinds `deployment`, `"Deployment "`, `secret`, `Secrets`; endpoint
  `/API/V1/QUERY`; namespace `Shop`, `"shop "`, `""`.
- *Missing/bad metadata*: `resource` with no `metadata`, `metadata: null`,
  `metadata: "oops"`, `metadata.name` as `5` and as `""`; monitoring query
  `{}` (missing).
- *Nested/alternative spellings*: `namespace` smuggled as an extra argument on
  `k8s_get`/`k8s_list`; `container`/`method`/`extra` extras on read and
  monitoring tools; absolute URL and `//` prefixes; traversal subpaths
  `/jaeger/ui/api/v3/traces/abc`, `/jaeger/ui/api/v3/traces/../exec`,
  `/_search/../admin`; cross-tool paths (Jaeger path on `metric_query`,
  Prometheus path on `log_query`); `namespace: 7` (int) on a manifest;
  wrong-side tools both directions.

Result: `refusal shapes: 43, escapes: 0`, `client calls after adversarial
pass: []`, `reader calls after adversarial pass: []`. Controls behaved as
documented: a manifest stating `namespace: "shop"` or `namespace: null`
applies to the server namespace, and the on-list metric query reaches the
reader with its query string intact.

**The five pinned tests can fail (verified, 7 in-memory mutations, all
caught).** A scratch probe mutated `pager_duel.tools` at runtime, ran the
committed test functions, and restored:

```text
baseline: all five pass unmutated
m1 endpoint-gate-open vs monitoring test:      FAILS as required
m2 merged-sides vs allowlist test:             FAILS as required
m3 inventory-open vs inventory test:           FAILS as required (k8s_apply)
m4 logging-removed vs logging test:            FAILS as required
m5 kind-gate-open vs allowlist test:           FAILS as required
m6 restart-shop-no-skip vs inventory test:     FAILS as required
m7 deny-everything vs writable test:           FAILS as required
restored: all pass again
```

Each of the five tests has at least one mutation that breaks it, so none is
vacuous. No tracked file was edited; `git status` is clean.

### Verdict on the review

All 8 findings CONFIRMED (finding 6's consequence corrected: rule 5 fails open
with the allowlist, it is not a backstop). No blocking finding. The reviewer's
approve verdict stands: the enforcement claims it relied on held under 43
adversarial shapes and 7 mutations.

Noted, out of scope: `k8s_get`/`k8s_list` can read inventory resources
(monitoring ConfigMaps, for example) inside `shop`; the brief and design
section 6 speak of reads of the monitoring stack being "limited to the fixed
read-only query endpoints", which is at least ambiguous against in-namespace
`k8s_get` reads — worth a sentence in the design when Task 10 wires the client.

## Response

No blocking finding; the checker confirmed all 8 and the approve verdict
stands. Six findings are fixed here; two are carried to the tasks that own
them, with reasons.

Pre-fix evidence: the three new behaviour tests were run against the committed
code before the fix — `3 failed, 5 passed in 0.43s` (names reaching the client
verbatim, patches moving a resource, Pod writes succeeding). The strengthened
logging test is a pinning addition and passed before the fix too. After the
fix: `uv run pytest tests/test_tools.py -q` → `8 passed in 0.40s`; full fast
suite `207 passed in 34.02s`; `uv run pyright` → `0 errors, 0 warnings, 0
informations`; `uv run python gates/run.py` → exit 0.

### Fixed

- **Finding 1.** Every `name` argument — required and the manifest's
  `metadata.name` — now passes `_name`, a DNS-1123 subdomain check (lowercase
  alphanumerics, `-` and `.`, ≤253 chars), so a name can never be a path or
  carry injected text. Pinned by `test_resource_names_are_dns_subdomains`
  (`"frontend/../etc"`, `"a\nb"`, `"Upper"`, `"frontend "`, `"-lead"`,
  `"trail-"`, `""` all refused; valid names still go through). The carry to
  Task 10 stands regardless: the real client must quote URL paths, because the
  generated kubernetes client does not encode path parameters.
- **Finding 2.** The optional `container` on `k8s_logs` and the optional `name`
  on `k8s_events` are type-checked the same way as required arguments. Same
  test pins it (`container={"a": 1}`, `name=5`, `name="a b"` refused; an
  absent name still allowed).
- **Finding 3.** `_check_patch` refuses a patch whose top-level `metadata`
  touches `name` or `namespace`, for symmetry with `k8s_apply`'s
  stated-namespace check. A `spec.template.metadata` restart stamp is not
  affected. Pinned by `test_patches_cannot_move_a_resource`.
- **Finding 4.** Decision: `Pod` stays readable but is refused on every write
  (`_check_write`), recorded in the module's comment and docstring. Reason:
  Pod names are generated, so the install-time inventory cannot enumerate them,
  and the referee's snapshot (`snapshot.KINDS`) never sees a Pod — a write the
  referee cannot audit should not be allowed. Reads stay because `k8s_logs` is
  pod-scoped and inspection needs them. No task or design asks for Pod writes
  (no mention of Pod in the plan, design or north star). Pinned by
  `test_pods_are_readable_but_not_writable`.
- **Finding 5.** The docstring no longer states the chart-derived paths as
  verified fact: it says the list is derived from the shop's monitoring chart,
  that Task 13's install record is the authority, that Task 14's reader
  enforces its own copy on top, and that a wrong entry can only over-refuse.
  Reconciling the list with the install record is Task 13's job when
  `shop/real/` lands (carried in the plan's ledger).
- **Finding 7.** `test_every_call_is_logged` now also covers a refused tool
  name and a monitoring call, so a refactor that moves logging into one branch
  cannot keep it green while dropping other calls.

### Not fixed here, with reasons

- **Finding 6 (inventory format contract).** The fix belongs to Task 13, which
  creates `shop/real/inventory.yaml`: a shared constant or gate tying the file's
  entry format to the `f"{Kind}/{name}"` string `tools.py` and `referee.py`
  compute, plus a test on the real file. The checker's correction makes the
  carry stronger — rule 5 fails open *together with* the allowlist, so nothing
  downstream catches a format mismatch at all. Carried to Task 13 in the plan
  ledger and the task brief's follow-ups.
- **Finding 8 (blocking calls in the async handler).** Restructuring the
  handler to `asyncio.to_thread` (or making the client async) is wiring work
  that belongs to Task 10, which supplies the real client; the reviewer
  recommended noting it there rather than restructuring speculatively, and the
  checker agreed. With one agent per server and one in-flight call the impact
  is small meanwhile. Carried to Task 10 in the plan ledger.
- **The checker's out-of-scope note** (in-namespace `k8s_get` reads of
  inventory resources vs the design's "fixed read-only query endpoints"
  wording): recorded here; the design sentence is to be written when Task 10
  wires the client, as the checker suggested.