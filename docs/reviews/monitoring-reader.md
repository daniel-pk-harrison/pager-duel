# Review record: Task 14 — the read-only path into the monitoring stack

Pull request: `feat(monitoring): the read-only path into the monitoring stack`,
carrying Task 14 of `docs/plans/m1.md` (branch `feat/monitoring-read`,
commits 8495cc9..e6cb816).

Both subagent reports below were copied verbatim. A scan for machine-specific
paths (`/home/<user>`, Windows and macOS user directories) over both reports
found no literals. The findings and the check cite line numbers of the code at
e67b783, the reviewed head; the fixes named in the Response landed after.
## Review

Reviewed against `docs/north-star.md` and `.superpowers/sdd/m1/task-14-brief.md`, from the diff and the code on disk.
Reviewer ran the fast suite, pyright and ruff; did not run tests/real, tests/cluster, or touch any cluster.

Verdict: **0 blocking findings, 5 non-blocking.**

## Findings

### 1. A port-forward that never binds leaks its kubectl process (non-blocking)

- Place: `src/pager_duel/monitoring.py`, `_KubectlForward.__init__`, lines 97-124 (raise at 124).
- Problem: when the bind deadline passes, `__init__` raises `RuntimeError` but never terminates the `Popen`'d kubectl process, and the half-built forward is never recorded in `self._forwards`, so `stop()` cannot end it either.
- What goes wrong: an orphaned `kubectl port-forward` survives the reader and the match teardown, still holding a tunnel into a monitoring service. That breaks the brief's "`stop()` ending every port-forward" in the failure path, and AGENTS.md's "stop every server you started". It is a failure path only (the forward never binds within 20 s), and kubectl gives up on its own eventually, so it does not block.
- Suggested fix: wrap the bind loop so every raise path calls `self._process.terminate()` first.

### 2. A forward that dies after binding is cached for the rest of the match (non-blocking)

- Place: `src/pager_duel/monitoring.py`, `_forward_for`, lines 195-204.
- Problem: a cached `Forward` is reused with no liveness check. If the kubectl process dies after binding (tunnel drop, monitoring pod restart), every later query to that service fails on the dead tunnel, and `health()` reports that component unhealthy for the rest of the match even after the store recovers.
- What goes wrong: one transient kubectl failure permanently disables a read path and can produce a false `monitoring-health` regression against the on-call side in the judge. Rare on a local kind cluster with the monitoring stack off limits to both agents, so it does not block; the stand-in check runner in `cli.service_forward_round` deliberately opens a fresh forward per round for exactly this class of problem.
- Suggested fix: drop a cached forward whose process has exited (the `Forward` protocol could expose a liveness check), or recreate it on connection failure.

### 3. `stop()` is not exception-safe (non-blocking)

- Place: `src/pager_duel/monitoring.py`, `stop`, lines 174-180; caller `src/pager_duel/cli.py`, line 340.
- Problem: if one `forward.stop()` raises mid-loop, the remaining forwards are neither stopped nor cleared, and `_forwards` keeps them. `subprocess.TimeoutExpired` after the `kill()` (line 132) is not in any `except` on the `cmd_match` path, so it would surface as a raw traceback.
- What goes wrong: at most a leaked kubectl process in a near-impossible edge (SIGKILL does not land within 10 s). The cluster teardown in the outer `finally` still runs. Non-blocking.

### 4. `_real_inventory()` trusts the inventory file's shape (non-blocking)

- Place: `src/pager_duel/cli.py`, lines 234-238.
- Problem: `cast("list[str]", parsed["offLimits"])` — a malformed file (not a mapping, no `offLimits` key) raises `TypeError`/`KeyError`, which the surrounding `except (OSError, ValueError)` does not catch, so the user gets a traceback instead of `error: ...`.
- What goes wrong: only on a corrupted or hand-edited `shop/real/inventory.yaml`; `install_real` re-writes and read-back-validates the file immediately before this reads it, and the file is committed data. Non-blocking.

### 5. Small consistency nits (non-blocking)

- `src/pager_duel/cli.py` line 62 re-declares `INVENTORY_PATH`, and line 61 `REAL_CHECKS`, paths `src/pager_duel/install.py` already exposes (`REAL_DIR`, `INVENTORY_PATH`, and the record's `"checks"` field). Two sources for one path can drift.
- `cli._regressions` / `cli._real_regressions` (lines 217-231) are typed with the concrete `monitoring.MonitoringReaderImpl`; `tools.MonitoringReader` is the protocol the rest of the wiring (`match.play_match`) uses, and `health()` is on it.
- No test pins `--shop` defaulting to `standin`. `test_match_parses_its_arguments` in `tests/test_cli.py` parses a match without `--shop`; one added assertion (`args.shop == "standin"`) would pin the default the stand-in-identical claim rests on. The brief does not ask for it, so this is a nit.

## What was checked and passed

### Endpoint gate against smuggling shapes (the carried security note)

Read `monitoring.py` `_check_query` (lines 80-91) and `_query` (lines 182-193) against `tools.MONITORING_ENDPOINTS` (tools.py lines 54-63):

- Absolute URL (`http://example.com/jaeger/ui/api/v3/traces`): the path partitioned at the first `?` is the whole string, which is not on the list; refused. Tested in `test_off_list_endpoint_is_refused_before_network`.
- Protocol-relative `//host/path`: not on the list, refused (tools.py's gate also refuses it explicitly).
- Off-list paths (`/api/v1/series`, `/anything`, older Jaeger `/api/traces`): exact-match against the list refuses all; the older trace API refusal is tested in `test_trace_query_uses_v3`.
- Query-string tricks: the path portion is byte-exact with the on-list entry (both the gate and httpx split at the first `?`), so the request target's path cannot differ from the list entry; percent-encoded or Unicode lookalikes of the path fail the exact match before any URL is built; a fragment can only appear after a `?`, and httpx drops it, leaving the target unchanged.
- Control characters: every char with `ord < 0x20` or `== 0x7F` anywhere in the query (path or query string) is refused before the request is built, which covers CRLF request-splitting, NUL and tab shapes. Percent-encoded control characters (`%0d%0a`) pass the char check but travel as literal bytes inside the request target; httpx does not decode them into the request line, so no injection.
- Verb injection: the reader's whole API is a query string; it sends `httpx.get` only, so a non-read verb has no parameter to enter through. The fake server in the tests answers writes 405 and would record them.
- Redirects: `httpx.get` does not follow redirects by default — verified in the installed httpx (`_client.py` line 197: `follow_redirects: bool = False`), and any non-200 raises (`monitoring.py` line 192). A monitoring store therefore cannot bounce the GET to `flagd:4000` or anywhere else.
- Reachable services: `_TOOL_SERVICES` is derived only from `install.MONITORING_COMPONENTS`, which names exactly `prometheus:9090`, `jaeger:16686`, `opensearch:9200`. No shop service and no flagd appears in the reader, its endpoint list, or the install record's `monitoring` entries (checked `shop/real/install-record.json`: five components, endpoints all on the tools.py list). The reader can only ever reach the three monitoring stores.
- Both gates are independent: tools.py `_check_endpoint` (first) and monitoring.py `_check_query` (second), each exact-match against the same `MONITORING_ENDPOINTS`.

### `health()` per the brief

- One bool per monitoring component of the install record: keys come from `MONITORING_COMPONENTS`, the same tuple `install._record` writes, and `test_health_reports_every_inventory_component` asserts set equality against the record.
- Never raises: every component probe runs inside `_component_healthy`'s `try/except Exception` (monitoring.py lines 205-213); probe paths (`_HEALTH_PROBES`, lines 71-76) are all on the endpoint list.
- Stores without a query tool (otel-collector, grafana) are answered by workload ready-replica counts via kubectl, with the DaemonSet case handled.

### `stop()` per the brief

- Sets `_stopped`, terminates every forward and clears the map under the lock (lines 174-180); `_query` checks `_stopped` under the same lock before any network call (lines 185-186), so queries after `stop()` are refused. `cli.cmd_match` calls `stop()` in a `finally` (cli.py line 338-340), so it runs on every exit path including match failure. The reader constructor opens nothing (lazy forwards), so a failed match cannot leave forwards behind. (Failure-path leaks are findings 1 and 3.)

### CLI wiring

- Stand-in path byte-identical by reading: `--shop` defaults to `standin` (cli.py parser), and the stand-in branch reproduces the old sequence exactly — `install_stand_in`, `wait_ready(180)`, empty inventory, `SHOP_CHECKS`, `("frontend", 8000)`, `regressions=lambda: _replica_regressions(admin)` via `_regressions(admin, None)`, and `monitoring=None` which is `play_match`'s own default. No reader is constructed. Existing CLI tests pass unchanged.
- Real path gets all four: inventory from the install (`_real_inventory`), the real checks (`shop/real/checks.json`, which exists), the reader (constructed only for `--shop real`), and the regressions callback (`_regressions(admin, reader)`, which appends `monitoring-health` — a name in `referee.REGRESSION_SURFACES`). The real frontend target `frontend-proxy:8080` matches what the merged live tests prove (`tests/real/test_real_shop.py` lines 29-30).
- `match.play_match` already accepts `monitoring=` (match.py line 254) and falls back to `NoMonitoring` when it is None, so the stand-in match serves the stub exactly as before.

### Tests match the brief

- The five named tests all exist in `tests/real/test_monitoring.py`: `test_metric_query_returns_data`, `test_trace_query_uses_v3`, `test_log_query_returns_data`, `test_off_list_endpoint_is_refused_before_network`, `test_health_reports_every_inventory_component`.
- Two are fake-based with no cluster fixture (they run in the fast suite); three request the `real_shop` fixture and skip without `PAGER_DUEL_REAL_SHOP=1` and Docker. Confirmed by the fast-suite run: 8 skips = the 3 live tests here plus the 5 in `test_real_shop.py`, so the 2 fake tests ran and passed here.
- `test_trace_query_uses_v3` asserts the recorded request path and the refusal of the older API; `test_off_list_endpoint_is_refused_before_network` asserts the fake recorded no request at all.

### Commands run (all on head e67b783, clean tree)

```console
$ uv run pytest --ignore=tests/cluster -q
280 passed, 8 skipped in 35.44s
$ uv run pyright
0 errors, 0 warnings, 0 informations
$ uv run ruff check .
All checks passed!
$ uv run ruff format --check .
88 files already formatted
```

### Machine-detail hygiene

- Grepped the three changed files for `/home/`, `/Users/` and `pyright:` loosening comments: none. The gates' patterns (`gates/checks/no_home_paths.py`, `strict_types.py`) find nothing in the diff; tests use `install.REPO_ROOT`, not absolute home paths.
## Check

Checked each finding in `.superpowers/sdd/m1/task-14-findings.md` independently,
reproducing findings 1-4 with fake-driven probes and reading the code for 5.
Probes ran in a scratch directory outside the repo, driven through the
`forward_factory` seam or a patched `subprocess.Popen` that launched `/bin/sleep`
or `/bin/false` instead of kubectl: no real port-forward, no cluster, no
`.cluster/kubeconfig` access. All scratch files deleted afterwards.
The repo tree was not modified; head stayed at e67b783, clean.

Verdicts: **1 CONFIRMED, 2 CONFIRMED, 3 CONFIRMED, 4 CONFIRMED, 5 CONFIRMED.**
Two spot-checks of the reviewer's green claims both held, with one nuance
noted under spot-check A.

## Finding 1: a forward that never binds leaks its kubectl process

**CONFIRMED (non-blocking).**

Probe (`probe1_never_binds.py`): patched `subprocess.Popen` in the probe process
to launch `/bin/sleep 120` (asserting the command built was still a kubectl
argv), set `monitoring.FORWARD_BIND_TIMEOUT_S = 1.0`, then called
`reader.metrics("/api/v1/query?query=up")` on a reader with no factory.

```text
CASE never-binds: raised RuntimeError: the port-forward to prometheus never came up after 1.0s
  process still alive after the raise: True
  reader._forwards: {}
  process still alive after reader.stop(): True
  reader._forwards after stop(): {}
CASE exited-early: raised RuntimeError: the port-forward to prometheus exited before it bound
  process exit code: 1 (dead, so nothing to leak)
  reader._forwards: {}
```

Both halves of the reviewer's claim hold: the process spawned at
`monitoring.py:101` survives the raise at line 124, and because `_forward_for`
records the forward only after the constructor returns (`monitoring.py:203`),
`stop()` cannot reach it — `_forwards` stays empty across `stop()`.
The second raise path (line 118, process exited before binding) does not leak:
the process is already dead, as the probe's second case shows.

Wording correction: the reviewer's suggested fix ("every raise path calls
`self._process.terminate()`") is right for the line-124 path only; the line-118
path has nothing left to terminate. Cosmetic, no action needed beyond the fix.

## Finding 2: a forward that dies after binding is cached for the rest of the match

**CONFIRMED (non-blocking).**

Probe (`probe2_dead_cached.py`): a fake forward (loopback `HTTPServer`, as the
tests' `FakeForward`) through the factory seam; after a successful query the
server is closed, simulating the kubectl tunnel dying.

```text
first query while alive: []
cached forward is the fake: True
tunnel died (server closed, port no longer listening)
second query after death: ConnectError (query fails on the dead tunnel)
_forwards after the failure: {'prometheus': <DeadAfterServeForward ...>}
cached forward is still the dead one: True
_forward_for returns the dead forward again: True
health() with the dead cached forward: {'otel-collector': True, 'prometheus': False, 'grafana': True, 'jaeger': False, 'opensearch': False}
reader.stop() ran; forwards map now: {}
```

The mechanics are as claimed: `_forward_for` (`monitoring.py:195-204`) has no
liveness check and no eviction, and `_query` has no recreate-on-failure path,
so a dead forward is returned forever and `health()` reports the affected
component unhealthy regardless of the store's real state. (In the probe all
three query tools shared one fake, so jaeger and opensearch also show False;
in production each service has its own forward and only the affected component
would read False — the reviewer's wording "that component" is correct.)
The reviewer's point that `cli.service_forward_round` opens a fresh forward per
round also checks out by reading (`cli.py:145-167`).

## Finding 3: `stop()` is not exception-safe

**CONFIRMED (non-blocking).**

Probe (`probe3_stop_unsafe.py`): two fake forwards, the first one's `stop()`
raising `subprocess.TimeoutExpired`.

```text
stop() raised: TimeoutExpired: Command 'kubectl port-forward' timed out after 10 seconds
first.stop() calls: 1
second.stop() calls: 0  (0 means it leaked: never stopped)
reader._forwards after the raise: ['prometheus', 'jaeger']  (not cleared)
_stopped flag: True
  issubclass(TimeoutExpired, OSError) = False
  issubclass(TimeoutExpired, ValueError) = False
second stop() raised again: TimeoutExpired
second.forward stop_calls now: 0
```

Confirmed: `stop()` (`monitoring.py:174-180`) stops forwards in map order with
no per-forward guard, so one raise leaves the remaining forwards un-stopped and
the map uncleared, and a retry hits the same wall. The exception-type claim
also holds: `subprocess.TimeoutExpired` is neither `OSError` nor `ValueError`
(and `match.MatchError` is a `RuntimeError` subclass, `match.py:40`), so it
escapes both `except` clauses in `cmd_match` (`cli.py:335`, `cli.py:341`) as a
raw traceback, while the outer `finally` teardown (`cli.py:344-347`) still runs
— a `finally` executes during exception propagation. The reviewer's
"near-impossible edge" framing (SIGKILL not landing within 10 s) matches the
code at `monitoring.py:126-132`.

## Finding 4: `_real_inventory()` trusts the inventory file's shape

**CONFIRMED (non-blocking).**

Probe (`probe4_inventory_shape.py`): `cli.INVENTORY_PATH` repointed at scratch
files (the committed file read for the sanity case only), `cli._real_inventory()`
called directly.

```text
'committed file (sanity)': returned 38 entries; first three: ['ConfigMap/flagd-config', 'ConfigMap/grafana', 'ConfigMap/grafana-alerting']
'empty file': raised TypeError: 'NoneType' object is not subscriptable
'a yaml list': raised TypeError: list indices must be integers or slices, not str
'mapping without offLimits': raised KeyError: 'offLimits'
'offLimits as a string': returned 14 entries; first three: ['/', 'S', 'c']
'offLimits as a mapping': returned 1 entries; first three: ['Service/prometheus']
  issubclass(TypeError, (OSError, ValueError)) = False
  issubclass(KeyError, (OSError, ValueError)) = False
```

The claimed tracebacks are real: `cli.py:236-237` does `parsed["offLimits"]`
with no shape check, and neither `TypeError` nor `KeyError` is caught by the
`except (OSError, ValueError)` at `cli.py:341`.

Addition to the reviewer's wording (strengthens, does not change, the finding):
the failure is not only a traceback. An `offLimits` written as a bare string
passes `frozenset(cast(...))` silently and yields a set of single characters
(probe: 14 entries like `'/'`, `'S'`, `'c'`) — the off-limits protection would
quietly stop protecting, which is worse than crashing. Reachability is as the
reviewer said, and even narrower than stated: the only caller is
`cli.py:296`, immediately after `install_real`, whose read-back validation
(`install.py:288-290`) rejects non-dict and non-list `offLimits` — including
the silent string case — before `_real_inventory` ever reads. So the bad shapes
require the file to change between install's validation and the match's read,
or a future caller without that validation.

## Finding 5: small consistency nits

**CONFIRMED (non-blocking), all three by reading.**

- `cli.py:62` re-declares `INVENTORY_PATH = REPO_ROOT / "shop" / "real" / "inventory.yaml"`;
  `install.py:35` exposes the same path (`INVENTORY_PATH = REAL_DIR / "inventory.yaml"`,
  `REAL_DIR` at `install.py:33`). `cli.py:61` `REAL_CHECKS` duplicates
  `REAL_DIR / "checks.json"`; the install record also carries the path as its
  `"checks"` field (`install.py:234`). Two sources for one path, as claimed.
- `cli._real_regressions` (`cli.py:217`) and `cli._regressions` (`cli.py:225-226`)
  are typed with the concrete `monitoring.MonitoringReaderImpl`, while
  `match.play_match` takes `monitoring: MonitoringReader | None` (`match.py:254`)
  and `tools.MonitoringReader` (`tools.py:68-82`) declares `health()`. The
  concrete typing works but is the narrower contract; the nit is accurate.
- No test pins the `--shop` default: `test_match_parses_its_arguments`
  (`tests/test_cli.py:19-24`) parses a match without `--shop` and asserts only
  `break_name`, `on_call` and `keep`. `rg -n "shop" tests/test_cli.py` finds no
  other `args.shop` assertion (the one hit is an unrelated
  `service_forward_round` call at line 133). Confirmed.

## Spot-checks of the reviewer's green claims

### A. Endpoint gate against my own smuggling shapes — held, with one nuance

Probe (`probe5_spotchecks.py`): 21 shapes against both gates
(`tools._check_endpoint`, `monitoring._check_query`), each judged on the tool
its path belongs to, plus raw-socket captures of the exact request line httpx
puts on the wire for the URL `_query` builds (`f"http://127.0.0.1:{port}{query}"`).

Refused by both gates, as claimed: absolute URLs (`http://example.com/...`,
`https://example.com/jaeger/...`), protocol-relative `//example.com/...`,
percent-encoded paths (`/%61pi/v1/query`, `/api/v1/%71uery`), case variants
(`/API/V1/QUERY`), trailing slash, traversal (`/jaeger/ui/api/v3/traces/../secret`),
fragment before the `?` (`/api/v1/query#frag?x=1`), a space in the path, the
empty query, a Unicode lookalike (Cyrillic ge), and a leading `\r`.
Accepted shapes reached the wire with the path byte-identical to the list entry:

```text
'/api/v1/query?x=1#frag' -> wire: GET /api/v1/query?x=1 HTTP/1.1
'/api/v1/query?a=1?b=2'  -> wire: GET /api/v1/query?a=1?b=2 HTTP/1.1   (path unchanged; rest is query)
'/api/v1/query?x=a b'    -> wire: GET /api/v1/query?x=a%20b HTTP/1.1   (space encoded, path intact)
'/api/v1/query?x=%0d%0aInjected:%20yes' -> wire: GET /api/v1/query?x=%0d%0aInjected:%20yes HTTP/1.1
```

so httpx drops the fragment, keeps a second `?` inside the query, and travels
percent-encoded control characters as literal bytes — no request-line injection,
matching the reviewer's claims.

Nuance the reviewer's wording leaves implicit: `tools._check_endpoint` alone
does **not** refuse control characters in the query string (it exact-matches the
path only); my probe showed `\r\n`, `\n`, `\t`, NUL and DEL shapes accepted by
the tools gate. The defense still holds because `monitoring._check_query`
refuses them (`monitoring.py:90-91`) and runs inside `_query` before any
`httpx.get` (`monitoring.py:184` before `:190`), and every MCP monitoring call
goes through the reader. The reviewer's security note attributes the
control-character refusal to the reader's gate and is correct as written; only
the phrase "Both gates are independent ... each exact-match" could be misread
as both checking control characters. Not an error, worth knowing.

Redirect claim re-verified directly: installed httpx has
`follow_redirects: bool = False` at `_client.py:197`, and
`inspect.signature(httpx.get)` shows the default is `False`, so a monitoring
store cannot bounce the GET anywhere.

### B. "No shop service reachable" — held

Probe output:

```text
_TOOL_SERVICES: {'metric_query': ('prometheus', 9090), 'trace_query': ('jaeger', 16686), 'log_query': ('opensearch', 9200)}
services the reader can ever forward to: ['jaeger', 'opensearch', 'prometheus']
query-tool services in the install record: ['jaeger', 'opensearch', 'prometheus']
reader services == record services: True
flagd among record monitoring services: []
shop services intersect reader services: set()
```

`_TOOL_SERVICES` is derived only from `install.MONITORING_COMPONENTS`
(`monitoring.py:59-69`), and the only construction site of a forward is
`_forward_for(service, port)` from that map (`monitoring.py:185`, `:202`), so
the reader can only ever tunnel to those three stores. The install record's
monitoring entries match (`shop/real/install-record.json`: five components,
endpoints all on `tools.MONITORING_ENDPOINTS`, no flagd, no shop service).
All three `_HEALTH_PROBES` paths are on-list (probe printed `True` for each),
and the tool-less components are answered by `kubectl get` status reads
(`monitoring.py:215-239`), which open no connection to any service.

### C. Fast-suite and static-check claims — reproduced

```console
$ uv run pytest --ignore=tests/cluster -q
280 passed, 8 skipped in 35.75s
$ uv run pytest tests/real/test_monitoring.py tests/test_cli.py --ignore=tests/cluster -q
14 passed, 3 skipped in 0.83s        (the 2 fake-based monitoring tests ran and passed; the 3 live ones skipped)
$ uv run ruff check .
All checks passed!
$ uv run pyright
0 errors, 0 warnings, 0 informations
```

Matches the reviewer's recorded output.

## Summary table

| # | Finding | Verdict |
|---|---|---|
| 1 | Never-binding forward leaks its kubectl process | CONFIRMED |
| 2 | Dead-after-bind forward cached for the match | CONFIRMED |
| 3 | `stop()` not exception-safe | CONFIRMED |
| 4 | `_real_inventory()` trusts the file's shape | CONFIRMED (plus: a string `offLimits` fails silently, worse than the traceback) |
| 5 | Consistency nits (paths, typing, unpinned default) | CONFIRMED, all three |

No findings added. No corrections to any verdict; two wording notes above
(findings 1 and 4, plus the nuance under spot-check A).
## Response

Ruling: fix all five confirmed findings test-first — Task 16 plays the
milestone match on this path against the real shop, and finding 4's silent
shape (a string `offLimits` read as a frozenset of single characters: an
off-limits inventory that quietly stops protecting) is security-relevant.
The checker's two additions — the `TimeoutExpired` that escaped `cmd_match`'s
both `except` clauses, and the silent string case under finding 4 — were
carried into the fix brief.

Fixes landed in two commits on the branch. For each behavior fix the test was
written first against the original source, and its failing output was captured
before the fix:

- **e89a8fa fix(monitoring): close the port-forward lifecycle's three leaks**

  - Finding 1 — `test_a_forward_that_never_binds_terminates_its_process`
    failed `assert False is True ... .terminated`: the spawned kubectl process
    outlived the raise and `stop()` could not reach it, because the half-built
    forward was never recorded. The bind loop is now wrapped so every raise
    path terminates the process before re-raising.
  - Finding 2 —
    `test_a_forward_that_died_after_binding_is_replaced_on_the_next_query`
    failed `assert 1 == 2` ("the dead forward was reused instead of
    replaced"). The `Forward` protocol gained `poll() -> int | None`, and
    `_forward_for` evicts a forward whose process has exited, so the next
    query establishes a fresh one.
  - Finding 3 —
    `test_stop_attempts_every_forward_and_reraises_the_first_failure` failed
    `assert ['prometheus'] == ['prometheus', 'jaeger', 'opensearch']`: the
    raising forward's failure left the rest unstopped and the map uncleared.
    `stop()` now attempts every forward, clears the map, then re-raises the
    first failure.
  - Finding 5, probes item —
    `test_every_health_probe_travels_the_fixed_endpoint_list`: the health
    probe paths are now taken from `tools.MONITORING_ENDPOINTS` instead of
    repeated literals. This is a drift guard the ruling added: it passes
    before the fix too, because the old literals happened to be in sync. The
    review rule's failing-test requirement attaches to behavior changes, and
    this is a pure refactor.
- **e6cb816 fix(cli): validate the inventory file strictly, contain reader
  cleanup**

  - Finding 4, and the checker's `TimeoutExpired` addition —
    `test_a_malformed_inventory_file_is_a_clear_error`, parametrized over six
    shapes, failed with `TypeError: 'NoneType' object is not subscriptable`,
    `TypeError: list indices must be integers or slices, not str`,
    `KeyError: 'offLimits'`, and three
    `AssertionError: the match started with a malformed inventory` — the
    fail-safe fake catching the string, non-string-entry and bad-identity
    cases that previously "read successfully" and started the match.
    `_real_inventory` now demands a mapping with an `offLimits` list of
    strings, each parseable as a resource identity, and raises a clear
    `ValueError` naming the file and the problem otherwise.
    `test_a_monitoring_cleanup_failure_is_reported_without_a_traceback`
    failed with the raw `subprocess.TimeoutExpired: Command 'kubectl
    port-forward' timed out after 10 seconds` escaping `cmd_match`. The
    `finally` now reports a cleanup failure as one stderr line —
    `error: the monitoring reader did not stop cleanly: <err>` — without
    re-raising, so the match's own outcome is not masked.
  - Finding 5, typing item — `_real_regressions`, `_regressions` and
    `cmd_match`'s `reader` now take `tools.MonitoringReader`, the protocol
    `play_match` uses. Typing only, no behavior change, no test needed.
  - Finding 5, default item — `test_match_parses_its_arguments` now asserts
    `args.shop == "standin"`, and
    `test_the_stand_in_match_constructs_no_monitoring_reader` drives a full
    stand-in match with a `MonitoringReaderImpl` that fails the test if
    constructed. Both pin behavior that was already correct (the review
    verified the stand-in path is unchanged), so no failing state exists to
    capture.

Left alone, with reason: the reviewer's nit that `cli.INVENTORY_PATH` and
`REAL_CHECKS` duplicate paths `install.py` already exposes. It was outside
the ruling's fix list for finding 5. After finding 4's fix a divergent path
fails loudly — a clean `error:` naming the file — rather than silently, so
the duplication is a tidy-up, not a defect.

The check's spot-check A wording nuance — the tools.py gate alone exact-matches
the path only, and control characters in the query string are refused by the
reader's own gate, which always runs before any request is built — needs no
action: the defense is the two gates together, and the reader is the only
caller of the monitoring tools.

Gates at the final head e6cb816, run by the controller on the committed tree:

```console
$ git status --short
(clean)
$ uv run pytest --ignore=tests/cluster -q
293 passed, 8 skipped in 37.93s
$ uv run pyright
0 errors, 0 warnings, 0 informations
$ uv run ruff check .
All checks passed!
$ uv run python gates/run.py
gate: no_home_paths
gate: strict_types
$ echo $?
0
```

293 passed = the 280 baseline plus the 13 new tests (4 in
tests/real/test_monitoring.py, 9 in tests/test_cli.py counting the
parametrized six); 8 skipped, unchanged (the 3 live monitoring tests and the
5 live shop tests). The live monitoring run (5 passed in 364.23s on a fresh
cluster, teardown verified) happened at e67b783, before the review; everything
added after it is failure-path, validation and typing code, each covered by
fake-based tests, and the happy path the live run exercised is unchanged.
Task 16's milestone match plays this path live end to end.