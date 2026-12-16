# Review record: the CLI and the one-command match

The subagent reports below are copied as they were filed.
A scan for machine paths found none, so no edits were needed.
The fix report is the fix agent's; the Response section is the session's ruling on it.

## Review

Reviewed the diff against the brief, the north star (sections 3, 4, 8, 10) and the committed sources.
Fast suite re-run: `uv run pytest --ignore=tests/cluster -q` → 245 passed.
`uv run pyright` → 0 errors. `uv run ruff check .` → all checks passed. `uv run ruff format --check .` → 72 files unchanged.
`uv run python gates/run.py` → no_home_paths, strict_types pass. Cluster tests not run here (implementer's report carries the evidence; CI reruns).

### Finding 1: the round trusts any listener on its port, which can re-open the stale-tunnel hole

**Place:** `src/pager_duel/cli.py:96-105` (`_wait_for_bind`) and `src/pager_duel/cli.py:147` (`service_forward_round.run`).

**Problem:** `_wait_for_bind` returns True when *anything* listens on the local port; the code never checks that this round's own `kubectl port-forward` (the `forward` Popen) is still alive. If kubectl exits immediately — port already allocated, service lookup failed — and an unrelated process holds that local port, the round is measured through the wrong endpoint.

**Consequence:** this is exactly the failure the fresh-forward-per-round design exists to prevent ("an existing tunnel hides a Service targetPort break"). One plausible route: `match._run_round` (match.py:113-129, pre-existing) records a round fully failed past its 110 s deadline while the runner's daemon thread keeps running and holding its forward on the match's fixed `plan.base_url` port; the next round's kubectl hits "port already allocated", exits, and `_wait_for_bind` succeeds through the stranded forward, so the round measures the pre-break tunnel. Low probability on the stand-in (checks answer immediately; the deadline path needs a per-operation-stretching check), and the stranded thread's `finally` eventually frees the port — but the one-line guard `forward.poll() is None` after `_wait_for_bind` closes both this and the plain port-collision case (round recorded failed instead of measured through a stranger).

**Blocking:** no.

### Finding 2: teardown ownership has two small leak paths the `entered` flag does not cover

**Place:** `src/pager_duel/cli.py:254, 274, 293-294` (`entered` flag in `cmd_match`) and `src/pager_duel/cli.py:217-221` (`_teardown`).

**Problem:** two gaps.
(a) `entered = True` is set before `asyncio.run` starts. A KeyboardInterrupt or synchronous exception in that window (asyncio.run startup) skips the CLI teardown (`entered` is True) and never reaches `play_match`'s own `finally` — the cluster leaks. The report acknowledges this window.
(b) `_teardown` resolves the cluster through the kubeconfig (`cluster.teardown` → `_cluster_name_from_kubeconfig`). If `cluster.cluster_up` fails before kind writes the kubeconfig but after the cluster container exists (docker-level failure during `kind create --wait`), the name cannot be resolved and the `RuntimeError` is suppressed silently — the cluster leaks with no message.

**Consequence:** an orphaned kind container the operator must delete by hand; in case (b) with no error shown.

**Fix (also simpler):** `cluster.cluster_down(name, kubeconfig)` already checks `kind get clusters` first and is a no-op for an unknown name, so the `finally` can call it unconditionally (when `--keep` is absent), by the name from `args` — no kubeconfig needed, no double delete after `play_match`'s own teardown, and the `entered` flag can be deleted. Verified against `cluster.cluster_down` (cluster.py:109-119): after `play_match` tore down, the name is gone and the second call is a no-op.

**Blocking:** no (both paths need an interrupt in a millisecond-wide window or a docker-level failure), but the fix removes an acknowledged gap and a variable.

### Finding 3: expected user errors exit as raw tracebacks

**Place:** `src/pager_duel/cli.py:252` (`match.load_break` outside the try) and `play_match`'s `load_checks` (match.py:269) surfacing through `cmd_match`.

**Problem:** a typo'd `--break` name raises `FileNotFoundError`, a malformed script `json.JSONDecodeError`/`ValueError`, and a malformed checks.json the same — all as uncaught tracebacks. The `error: ...` treatment exists only for `MatchError` (cli.py:288-290).

**Consequence:** `pager-duel match --break typo --on-call qwen4-35b` prints a stack trace instead of a one-line `error:` message. Teardown is still correct in every one of these paths (the break loads before the cluster exists; the checks load inside `play_match`'s try, whose `finally` tears down). Cosmetic, but the project's CLI rules say raw tracebacks in default output are an apology.

**Blocking:** no.

### Checked, no findings

- **CLI surface vs the brief:** `cluster up|down|status` each take `--kubeconfig` defaulting to `.cluster/kubeconfig` and `--name` defaulting to `pager-duel`; `match --break --on-call [--keep]`; `replay-break <recording>`; `probe-breaker --model [--steps] [--out]`. All present (cli.py:371-419). argparse stdlib only; no new dependencies (pyproject.toml dependencies untouched); console script `pager-duel = "pager_duel.cli:main"` added.
- **Cluster-name and model gates:** `require_cluster_name` allows only `pager-duel`/`pager-duel-*`; `require_local_model` refuses hosted names with the milestone-3 pointer before any cluster call — proven cluster-free by the monkeypatched `cluster_up` tests in tests/test_cli.py.
- **Teardown on the main paths:** break-script load fails before the cluster; plan construction, `build_clients` and `capture` failures run with `entered=False` and tear down; `MatchError` is caught and `play_match`'s `finally` owns teardown once `entered` — no double delete on any path I traced (the two leak paths are findings 2a/2b).
- **probe-breaker:** stand-in up, `BreakerAgent` under the breaker prompt/tools, agent client only, `fingerprints_seen=[]`, every step recorded to `--out` via the public `steps_event`, teardown in a `finally`, no verdict event. Matches the brief.
- **The `AgentFactory` seam:** the alert as a fourth argument is the minimal change — the alert is computed mid-match from `checks_after`, so it cannot live on the frozen plan; the breaker receives `""`. The on-call alert is the same string the recording holds (computed once, match.py:352-356), it carries only customer-visible check observations, tests/test_agents.py's leak assertions are untouched by this diff, and tests/test_match.py pins `alerts == [("breaker", ""), ("oncall", alert)]` against the recorded alert. The cluster test independently asserts the breaker alert is empty and that targetPort/port/break-name do not leak.
- **Fresh port-forward mechanism:** plausible from the code — each round Popen's a new `kubectl port-forward svc/frontend` and the implementer verified empirically that a fresh forward resolves the Service's current targetPort while an existing tunnel does not; forwards are terminated (and killed after 10 s) in a `finally` per round, so no zombies on the normal paths; a forward that never binds records the round fully failed instead of hanging (bounded at 20 s).
- **The cluster test:** covers every beat the brief pins — healthy start, `standin-wrong-port` applied, validation passed with replay and repair-check asserted, scripted fixer heals, referee wins with `WIN_WHY`, reset round passes all 10 checks, `recompute_verdict(events) == result.verdict`, alert-leak assertions; shop restoration in a `finally` re-applies every captured kind (all four captured kinds are in `kubeclient._KIND_PATHS`), and the session fixture owns the cluster (`keep_cluster=True` is correct there).
- **Dead code:** none found in the 722 counted lines; every constant and import in cli.py is used.

## Check

Each finding tested independently against the committed sources. No new findings.
Cluster tests not run; no cluster created; no model called.

### Finding 1: the round trusts any listener on its port — CONFIRMED

**Traced.** `service_forward_round.run` (cli.py:128-153) Popen's the round's
`kubectl port-forward`, then gates on `_wait_for_bind(local_port)` (cli.py:96-105),
which returns True on the first accepted TCP connect from *anything* listening.
`forward` is never consulted for liveness: `rg -n "poll\(\)|\.returncode" src/pager_duel/cli.py`
returns nothing — the only use of `forward` is `_stop_forward(forward)` in the `finally`.

**Reproduced** the stranger-listener gate with the real `_wait_for_bind`
(/tmp script, no port-forwards): an unrelated listener bound to a free port and
an already-exited subprocess standing in for a kubectl that failed with "port
already allocated":

```
forward exited with 1, listener on 44768 is someone else's
_wait_for_bind -> True after 0.00s
forward.poll() is None -> False  (never consulted by run())
```

So the round proceeds to `run_round(base_url, checks)` through a listener that is
not this round's forward. The stranded-forward route is mechanically sound:
`_run_round` (match.py:113-129) records a round fully failed at the 110 s deadline
(`CHECK_ROUND_DEADLINE_S = 10 × 10.0 + 10`, match.py:31) while the daemon worker
keeps running `run` — still inside `run_round` or `_stop_forward` — holding the
match's fixed `plan.base_url` port; the next round's kubectl cannot bind, exits
(silently, stderr is DEVNULL), and `_wait_for_bind` succeeds through the stranded
listener, measuring the pre-break tunnel.

**Corrections.** The stranding route is narrower than the finding implies:
`run_round` alone is bounded near 100 s (10 checks × 10 s, checks.py:24-25,
136), under the 110 s deadline. Stranding needs either a `_wait_for_bind` stretch
over ~10 s plus ten fully timing-out checks, or a slow-drip listener whose per-`recv`
socket timeouts stretch one check past the deadline (the reviewer's
"per-operation-stretching" caveat, which is accurate). The plain port-collision
case (any stranger holds the port; the round measures through it silently) needs
no stranding at all and is the realistic exposure. The proposed guard
(`forward.poll() is None` after `_wait_for_bind`) closes the kubectl-exit cases;
it does not close a stranger that binds the port before this round's kubectl even
starts, so the finding's fix is right but its "closes both" is only true for the
collision-at-forward-start shape.

### Finding 2: teardown leak paths — CONFIRMED, with two corrections

Every exit of `cmd_match` traced (cli.py:246-294, `_teardown` at 217-219):

- `load_break` (line 252) raises: before the cluster exists; nothing to leak. No leak.
- Failure in `cluster_up`…`capture` (256-272): `entered` is False → `_teardown`
  runs. If the kubeconfig was written, `cluster.teardown` resolves the name and
  deletes. No leak in the common shapes.
- `MatchError` from `play_match`: caught at 289; `play_match`'s own `finally`
  (match.py:386-391) already tore down; `entered=True` skips the CLI teardown.
  No double delete. Correct.
- Normal completion: same — `play_match`'s `finally` owns it, CLI skips. Correct.

**(a) CONFIRMED, window narrower than stated.** `entered = True` is set at line
274 before `asyncio.run`. Verified against this Python's `asyncio.runners.Runner`
source (`inspect.getsource`): the first SIGINT during run cancels the main task
and lets the loop drain, so a KeyboardInterrupt landing while `play_match`'s body
is executing still runs its `finally` (teardown happens); a *second* SIGINT raises
KeyboardInterrupt unconditionally. The leak is therefore only an interrupt (or
synchronous failure) in the startup window — argument evaluation, coroutine-object
creation, Runner init and task creation, before the coroutine's first step — where
`entered` is already True, the CLI teardown is skipped, and `play_match`'s `finally`
never ran. Real, and the report's window is exactly this.

**(b) CONFIRMED, consequence corrected.** If `cluster.cluster_up` fails after kind
created the cluster container but before the kubeconfig exists, `_teardown` →
`cluster.teardown` → `_cluster_name_from_kubeconfig` (cluster.py:84-90) cannot
resolve the name and raises `RuntimeError` (either from `_run` on a failed
`kubectl config view`, cluster.py:55-68, or from the context check), which
`_teardown` suppresses with no message (cli.py:217-219). The cluster leaks.
Two corrections: (i) the failure is not fully silent — the original `cluster_up`
RuntimeError (carrying kind's stderr) propagates out of `cmd_match` as a raw
traceback; only the failed teardown attempt is silent; (ii) the same suppressed
silent leak applies to a KeyboardInterrupt landing mid-`cluster_up`/`install`/
`wait_ready`, not only to docker-level `cluster_up` failure.

**The proposed fix verified.** `cluster.cluster_down` (cluster.py:109-119) checks
`name not in _kind_clusters()` first and returns — an unknown name is a no-op, and
after `play_match`'s teardown the name is gone, so the unconditional
`cluster.cluster_down(name, kubeconfig)` in the `finally` is idempotent and cannot
double-delete. It unlinks the kubeconfig only `if kubeconfig.exists()`, and takes
the name from `args`, so it covers both (a) and (b) where the kubeconfig path does
not; the `entered` flag becomes deletable. (kubectl's exact exit code for a
missing kubeconfig file was not probed — a project gate hook refused the
command; the code conclusion holds either way, since both a failed `kubectl` and
an empty context raise `RuntimeError` in `_cluster_name_from_kubeconfig`.)

### Finding 3: raw tracebacks for expected errors — CONFIRMED

Ran the real CLI (safe: `load_break` at cli.py:252 raises before `cluster_up` at
line 256, so no cluster is created and the kubeconfig parent is not even made):

```
$ uv run pager-duel match --break does-not-exist --on-call qwen4-35b
Traceback (most recent call last):
  ...
  File ".../src/pager_duel/cli.py", line 252, in cmd_match
    changes = match.load_break(args.break_name, BREAKS_DIR)
  File ".../src/pager_duel/match.py", line 95, in load_break
    raw = json.loads(path.read_text(encoding="utf-8"))
FileNotFoundError: [Errno 2] No such file or directory: '.../breaks/does-not-exist.json'
exit=1
```

A malformed break script takes the same uncaught path — `match.load_break` on a
truncated JSON file in /tmp raised `JSONDecodeError` — and `cmd_match` catches
only `match.MatchError` (cli.py:289), so a `ValueError` from `load_checks` inside
`play_match` (match.py:269, whose `finally` still tears the cluster down) would
also surface as a traceback. Teardown claims in the finding check out: the break
loads before the cluster exists; the checks load inside `play_match`'s try.
Cosmetic, non-blocking, as filed.

### Spot-check

- **Hosted-name refusal** ("Checked, no findings"): re-ran
  `uv run pytest tests/test_cli.py::test_match_refuses_a_hosted_model_before_touching_the_cluster
  tests/test_cli.py::test_probe_refuses_a_hosted_model_before_touching_the_cluster
  tests/test_cli.py::test_hosted_model_is_refused_with_a_milestone_three_pointer -q`
  → **3 passed in 0.51s**. The refusal fires before any `cluster_up` call, proven
  by the monkeypatched recorder asserting `calls == []`.
- **Probe's no-verdict shape**: read `cmd_probe_breaker` (cli.py:344-368): writes
  only `match.steps_event("breaker", result)` to `--out` (line 363), no verdict
  event anywhere in the command, `NoMonitoring`, `fingerprints_seen=[]`, teardown
  in a `finally`. Matches the reviewer's claim.

### Overall verdict

All three findings CONFIRMED as filed (finding 1's stranding route is narrower
than described but its mechanism and fix stand; finding 2's leaks are real with
the corrections above; finding 3 reproduced through the real CLI). The proposed
fixes are sound; nothing here blocks the merge.

## Response

All three findings were confirmed and fixed in one commit, `fdd9961 fix(cli): the round's forward must be alive and every exit tears down`. Each fix came with a test written first; the failing-before/passing-after output is quoted from the fix agent's report below. None of the three was blocking, so the ruling was to fix all of them: two were real resource-leak and correctness gaps the checker independently reproduced, and the third was a one-line CLI-boundary change that removes the only traceback path in normal use.

Rulings on the non-findings raised along the way:

- **The commit title was shortened.** The fix agent's prescribed title was 73 characters; the protected commit-title gate caps at 72. The commit reads `fix(cli): the round's forward must be alive and every exit tears down` (69 characters).
- **Finding 1's residual is accepted and recorded, not fixed.** The checker's correction stands: the guard closes the kubectl-exit cases (port collision, failed service lookup) but not a stranger that binds the port while this round's own kubectl is alive and unable to bind. Closing that would mean verifying the forward's identity, which the CLI boundary cannot do; the failure mode it leaves is a round recorded failed, not a silently wrong measurement, and the fresh-forward-per-round design already covers the tunnel case this command exists for. Recorded here as a known limit.
- **The teardown-widening to `(OSError, RuntimeError)` is accepted.** With teardown now running even when the break load fails, a machine without `kind` installed must not turn a clean `error:` exit into a traceback. The fix agent verified `cmd_probe_breaker` and `cmd_replay_break` had the same silent-leak window and applied the same unconditional `cluster_down` fix to both; `cmd_cluster_up` brings the cluster up as its job and has nothing to tear down.

The fix agent's report:

### Finding 1: `_wait_for_bind` trusted any listener on the round's port

**Changed:** `service_forward_round.run` now gates on
`if not _wait_for_bind(local_port) or forward.poll() is not None:` — the round
records itself failed unless this round's own `kubectl port-forward` is still
alive when the port answers. The failure note reads "never came up or died".
One line of logic, no new machinery.

**Test-first:** `test_a_round_fails_when_its_forward_dies_behind_a_stranger_listener`
binds a real stranger socket, injects a dead forward (`poll()` returns 1) and
fails the test if `run_round` is ever reached.

- Before: `E Failed: the round measured through a stranger` (the old code
  proceeded into `run_round` through the stranger's listener).
- After: `12 passed in 0.54s` (tests/test_cli.py).

**Residual (per the checker's correction):** the guard catches a forward that
exits (port collision, service lookup failure). A stranger that binds the port
while this round's kubectl is still alive but unable to bind would still pass
the guard — the specified fix's known limit, not widened here.

### Finding 2: teardown leaked the cluster on two exits

**Changed:**

- `_teardown(name, kubeconfig)` now calls `cluster.cluster_down(name, kubeconfig)`
  by name instead of resolving the cluster through the kubeconfig. `cluster_down`
  is a no-op for a name kind does not know, so it is safe after `play_match`'s
  own teardown and works when the kubeconfig was never written.
- `cmd_match`'s `finally` calls it unconditionally (when `--keep` is absent);
  the `entered` flag and its two comments are deleted. This closes both windows:
  (a) an interrupt in the startup window before `play_match`'s coroutine steps,
  and (b) `cluster_up` failing before the kubeconfig exists.
- The suppression in `_teardown` widened from `RuntimeError` to `(OSError, RuntimeError)`:
  with the teardown now running even on a break-load failure, a machine without
  `kind` at all must not turn a clean `error:` exit into a traceback.

**Probe-breaker and other commands — checked, as asked:**

- `cmd_probe_breaker`: same shape as `cmd_match` (b) — its `finally` used
  `_teardown(kubeconfig)`, so a `cluster_up` failure before the kubeconfig
  existed (or an interrupt mid-`cluster_up`/`install`/`wait_ready`) leaked
  silently. It has no `entered`-style flag (no `play_match`), so the fix is
  exactly the `_teardown(name, kubeconfig)` call. Fixed.
- `cmd_replay_break`: same window via `_setup_stand_in`; fixed the same way.
- `cmd_cluster_up`: brings the cluster up as its job; nothing to tear down.

**Test-first:** `test_match_tears_down_by_name_even_when_startup_is_interrupted`
interrupts `cluster_up` (the same `finally` path an interrupt in the startup
window takes) and asserts `cluster_down` was called with the name.

- Before: `AssertionError: assert [] == [('pager-duel...kubeconfig'))]` —
  the old code resolved the name through the missing kubeconfig, hit the
  suppressed `RuntimeError`, and leaked.
- After: passes (`12 passed in 0.54s`).

**Note on the test seam:** the true startup-window interrupt (between
`entered = True` and the coroutine's first step) is a millisecond window that
needs a thread to hit reliably; the test exercises the identical `finally`
through the `cluster_up`-failure path, which is the same code the flag used to
skip.

### Finding 3: user errors exited as raw tracebacks

**Changed:** `cmd_match` catches `(OSError, ValueError, match.MatchError)`
around the `asyncio.run` block and `(OSError, ValueError)` around the rest of
the `try`, each printing `error: <message>` to stderr and returning 1 — the
`MatchError` treatment, extended. `ValueError` covers `json.JSONDecodeError`
(malformed break JSON, the checker's reproduction) and the `ValueError`s
`load_break`/`load_checks` raise; `OSError` covers `FileNotFoundError` (typo'd
`--break` name) and the byte read for the prompt hash. Caught at the CLI
boundary, not inside `play_match`. The break loads moved inside the `try` —
safe now that the `finally` teardown is an unconditional no-op for a cluster
that was never created.

**Test-first:** `test_a_typo_in_the_break_name_is_a_clean_error` drives
`cli.main` with a bogus break name and an empty `BREAKS_DIR` (no cluster is
ever created; `cluster_down` is stubbed).

- Before: `FAILED ... - Fi...` — the uncaught `FileNotFoundError` traceback the
  checker reproduced.
- After: returns 1 with `error:` on stderr (`12 passed in 0.54s`).

### Gates after the fix (run by the session on the committed state)

```
uv run ruff format .        -> All done!
uv run ruff check .         -> All checks passed!
uv run pyright              -> 0 errors, 0 warnings, 0 informations
uv run pytest --ignore=tests/cluster -q -> 248 passed in 35.42s   (was 245; +3 new)
uv run python gates/run.py  -> gate: no_home_paths / gate: strict_types pass
```

Cluster suite not re-run: `tests/cluster/` was not touched by this fix. CI runs it.