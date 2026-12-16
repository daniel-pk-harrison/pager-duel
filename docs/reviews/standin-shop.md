# Review record — the stand-in shop (feat/standin-shop, af02be6..b9524e3 + fix)

Two fresh subagents, one after the other: a reviewer read the diff against the
north star, the task brief and the design; a checker then tested each finding
and reproduced what it could. Neither saw the implementer's reasoning, except
that the checker was pointed at the implementer's report for the one finding
where the two accounts contradicted each other.

## Review

Verdict: no blocking findings. Five non-blocking findings, most severe first.

**1. `/healthz` conflates process liveness with backend reachability —
`shop/standin/server.py:114-118`.** `/healthz` returns 503 whenever the
backend is unreachable. If Task 3 wires this as a Kubernetes liveness probe,
any backend fault — including a breaker killing the backend — makes the
frontend pod crash-loop during a match. The restarts also wipe the in-memory
cart, adding churn to check results mid-validation. `observability.md` is
explicit: don't fail liveness on a dependency outage. Task 3 should use
`/healthz` as readiness only, or the server needs a separate process-up
endpoint. Related Task 3 note from the same reading: the plan for Task 3 lists
only a `frontend` Service, but this server needs a stable
`STANDIN_BACKEND_URL` — pod IPs change on restart, so a backend Service (or
equivalent stable address) is required or the stand-in will silently 503
everything after a backend restart.

**2. `STANDIN_ROLE` silently defaults to `frontend` — `shop/standin/server.py:26`.**
A deployment missing the env var starts as a frontend pointed at
`127.0.0.1:8000`: every route 503s except `/checkout`, which answers 200. That
looks like a fault, not a misconfiguration, and would confuse Tasks 3/4
debugging. The code already fails fast on an invalid role (line 216) but not a
missing one; `architecture.md` says "fail fast at startup (missing config =
crash)". Task 3's manifest pins the env, so nothing breaks today.

**3. False claim in the seeding comment — `shop/standin/server.py:50-51`.**
The comment says "on Python 3.15 an explicit transaction under autocommit=True
is silently dropped by commit()". The reviewer could not reproduce it: with
`sqlite3.connect(..., autocommit=True)`, an explicit `begin immediate` + insert
+ `commit()` committed normally (row present after commit, tested on this
repo's Python 3.15.0). The project's Python rule says to wrap writes in
`begin immediate … commit` under `autocommit=True`; the code skips that on the
strength of a claim that doesn't hold. Functionally harmless here (three
idempotent `INSERT OR REPLACE`s at startup), but a wrong technical claim in
committed code should be fixed or removed.

**4. Ungraceful failure on stale cart entries — `shop/standin/server.py:203-205`.**
`_send_cart` uses `next(p['name'] for p in products ...)` with no default. The
cart holds product ids and is never cleared; a breaker that edits the catalog
ConfigMap to drop `widget` (a legal in-namespace change) leaves stale ids in
the cart, and `GET /cart` then raises `StopIteration` inside a generator →
`RuntimeError` → the handler thread dies and the client gets a connection reset
instead of an HTTP error. Check behavior is still deterministic
(`cart-persistence` fails, which is a valid break signal), so this only makes
evidence uglier. Same family: `_read_body` (line 100) raises an unhandled
`ValueError` on a malformed `Content-Length`; the checks never send one.

**5. Cosmetic: missing trailing newlines in `Dockerfile`, `catalog.json`,
`checks.json`.** The repo's format gate covers only Python, so nothing catches
these. Also, running the backend outside a container writes
`shop/standin/standin-catalog.db` into the repo, which `.gitignore` does not
cover.

### What the reviewer checked and verified

- Pinned values: the ten names and order in `checks.json` match the brief
  exactly; the shape `{name, method, path, body, expect:{status, contains,
  json_path}}` matches, and `test_checks_json_holds_the_ten_pinned_checks`
  asserts the exact key sets. Fault contract implemented as pinned:
  `STANDIN_FAIL_CHECKOUT=true` makes only `POST /checkout` return 503; the test
  asserts exactly `{checkout, checkout-again}` fail, and it passed.
- Fault differentiation: backend outage fails 8 of 10, the checkout fault
  fails exactly 2, a wrong `targetPort` fails all ten — distinguishable
  signatures for Tasks 4/10. All client and frontend→backend connections are
  fresh per request, matching the north star's "open connections hide faults"
  lesson.
- Test hygiene: fresh connection per check, polling-with-timeout readiness (no
  fixed sleeps), uuid-named containers/network, free ports published on
  127.0.0.1 only, backend not published, cleanup in `finally`. Ran the suite
  (`timeout 600 uv run pytest tests/test_standin_app.py -v` → 3 passed in
  20.70s) and confirmed zero leaked containers, networks or images.
- Tooling: `uv run ruff check .` → All checks passed; `ruff format --check` →
  28 files already formatted; `uv run pyright` → 0 errors; `gates/run.py` →
  pass. Docker base `python:3.15-slim` builds.
- Types in `shop/` by reading (pyright does not cover it — `pyrightconfig.json`
  includes only src, tests, gates and .claude/hooks, and that file is
  protected): no type errors found; the PEP 695 type alias and the PEP 758
  paren-less except are valid on 3.15.
- Security: loopback-only publication matches the container guidance; product
  data is `html.escape`d; no file serving or path traversal; no secrets or
  private paths committed.
- State coupling for later tasks: the checks are order-dependent
  (`cart-persistence` needs the earlier `add-to-cart` in the same round), which
  the design's hold period and Task 4's full-sequence runner are consistent
  with. `view-cart`/`cart-persistence` and `checkout`/`checkout-again` share
  routes so those pairs always fail together — the names are brief-pinned, so
  there is nothing to change here.

## Check

Environment: this repo's venv, Python 3.15.0, sqlite 3.54.0.

**Finding 1 — CONFIRMED** (behavior and plan-gap both accurate;
forward-looking, nothing to fix in this diff). Ran the server with
`STANDIN_BACKEND_URL` pointing at a dead port: `/`, `/healthz`, `/api/catalog`,
`/cart`, `/product/widget` all answer 503 `backend unavailable` while
`POST /checkout` answers 200. The plan's Task 3 (docs/plans/m1.md) prescribes
the catalog ConfigMap and the `frontend` Service only — no probes, no backend
Service, no `STANDIN_BACKEND_URL` wiring anywhere — so the reviewer's
description of the plan is accurate. The 503-when-backend-down behavior is
deliberate: a backend outage must fail the `health` check or the outage would
go unobserved.

**Finding 2 — CONFIRMED** (non-blocking, as rated). Launched with `STANDIN_ROLE`
removed from the environment entirely → log `standin frontend listening on
port 47176`, silently frontend, no error. With an unreachable backend: every
GET route 503s, `POST /checkout` answers 200 — exactly "looks like a fault,
not a misconfiguration".

**Finding 3 — REJECTED.** The comment is accurate; the implementer's claim
holds. Ran the implementer's scenario (autocommit=True, CREATE TABLE, BEGIN
IMMEDIATE, insert, commit(), close, read from a fresh connection):
`in_transaction after commit: True`, `new connection sees: []` — same with
`executemany`, the seed's shape. Ran the reviewer's minimal version: identical
outcome (`in_transaction after commit: True`, `rows after close: []`). The
reviewer's "could not reproduce" does not hold on this machine. Under 3.15.0,
`commit()` does not commit an explicit transaction opened under
autocommit=True: `in_transaction` stays True and the write is rolled back at
close. The committed comment states something true, and skipping the explicit
BEGIN is the correct choice on this Python.

**Finding 4 — CONFIRMED for the stale-cart claim; the `_read_body` addendum is
rejected.** Reproduced end to end with real server processes: add `widget` to
the cart, kill the backend, replace the catalog with one lacking `widget`,
restart the backend, then `GET /cart` → `RemoteDisconnected`, and the frontend
log shows the handler thread dying with `RuntimeError: generator raised
StopIteration` at `_send_cart` (server.py:203), exactly as described. The
server itself survives — `ThreadingHTTPServer` kills only the thread. The
addendum is wrong: `POST /cart/add` with `Content-Length: abc` returns
`status 400 body b'expected a JSON body with an id'` because the `ValueError`
from `int()` is caught by `_add_to_cart`'s except clause (server.py:157). It is
handled, not unhandled.

**Finding 5 — CONFIRMED** (cosmetic). `tail -c 1 | od -c`: Dockerfile ends
`]`, catalog.json ends `}`, checks.json ends `]`, all with no newline.
`.gitignore` has no `standin-catalog.db` entry and `server.py:30` defaults
`DB_PATH` into the repo. The format gate is Python-only.

Supporting runs: `uv run pytest tests/test_standin_app.py -v` → 3 passed in
20.83s; `uv run python gates/run.py` → both gates pass.

**Overall verdict: the five findings stand as written except Finding 3, which
is rejected — the committed comment is true.**

## Response

**Finding 1 — no change to this diff; the constraint is now written into the
plan.** The checker confirmed it is a gap in Task 3's prescription, not a
defect here. `docs/plans/m1.md`'s Task 3 now requires a `backend` Service
(the frontend's `STANDIN_BACKEND_URL` must point at a stable address, because
pod IPs change on restart) and states that `/healthz` may feed a readiness
probe but never a liveness probe — it 503s when the backend is down, and a
liveness probe would crash-loop the frontend during any backend fault, wiping
its in-memory cart mid-match.

**Finding 2 — fixed** (commit `fix(shop): fail fast on missing role and
malformed backend URL`). Test-first: `test_missing_role_fails_fast` failed
before the fix — the server started anyway ("the server started with no
STANDIN_ROLE; it must fail fast instead of defaulting to frontend", after a
10 s timeout) — and passes after. `STANDIN_ROLE` no longer defaults to
`frontend`; `main()` exits with a clear message for any value that is not
`frontend` or `backend`.

**Finding 3 — no action; the checker rejected it.** Both reproductions show
the data loss is real on Python 3.15.0 with sqlite 3.54.0: `commit()` does not
commit an explicit transaction opened under `autocommit=True`. The comment
stays. (The project's usual `begin immediate … commit` advice cannot be
applied blindly on this Python.)

**Finding 4 — the stale-cart claim is confirmed but not fixed; the addendum is
rejected.** Reason: reproducing it requires mutating the catalog, which is
outside the pinned fault contract; the observable outcome stays deterministic
(`cart-persistence` fails — a valid break signal) and only one request thread
dies; and a fix plus its test would need catalog-mutation test machinery for a
marginal evidence-quality gain. The `_read_body` part of the finding is
factually wrong — the `ValueError` is caught and answered with a 400 (the
checker reproduced it).

**Finding 5 — fixed.** Trailing newlines added to `Dockerfile`, `catalog.json`
and `checks.json`; `shop/standin/standin-catalog.db` added to `.gitignore`.

**One more fix, found while responding, not from the subagents.** The editor's
type checker flagged a real `reportArgumentType` at the old `server.py:72`:
`urlsplit().hostname` is `str | None` but `http.client.HTTPConnection` takes
`str`. The repo's pyright cannot see it because `shop/` is outside
`pyrightconfig.json`'s include, and that file is protected — both subagents
read `shop/` by eye and found no error, so this one escaped. Fixed test-first:
`test_malformed_backend_url_fails_fast` failed before the fix (the server
started with `STANDIN_BACKEND_URL=not a url` and only would have failed at the
first request) and passes after; the backend URL is now parsed once at startup
into typed host and port, exiting with a clear message when malformed. An
issue asks the owner to add `shop/` to the pyright include.

After the fixes: `uv run pytest --ignore=tests/cluster -q` → 135 passed;
`uv run ruff format --check .` → 28 files already formatted; `uv run ruff
check .` → All checks passed; `uv run pyright` → 0 errors, 0 warnings;
`uv run python gates/run.py` → exit 0.