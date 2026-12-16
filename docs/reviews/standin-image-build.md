# Review record: the CLI builds the stand-in image it loads

This is a follow-up fix, not a planned task: milestone 1's Task 12 (the
breaker probe) failed on a cold machine with `kind load` reporting the
stand-in image was not present locally, because no CLI code path built
it — only the cluster-test conftest did. The diff makes
`install_stand_in` build the image first.

The subagent reports below are copied as they were filed.
A scan for machine paths found none, so no edits were needed.
The Response section is the session's ruling on the findings.

## Review

Reviewed the diff (`src/pager_duel/cluster.py`, `tests/test_cluster.py`) against the north star and AGENTS.md.
Verdict: no blocking findings. Two non-blocking nits and two notes below.

### Finding 1: Build runs before the kubeconfig is validated (nit, does not block)

- Place: `install_stand_in` in `src/pager_duel/cluster.py`.
- Problem: the image is built before `_cluster_name_from_kubeconfig` checks that the kubeconfig points at a kind cluster this project owns.
- What goes wrong: on a cold machine given a wrong or foreign kubeconfig, the user waits for a full cold build (base-image pull plus build, minutes) before the command fails on the kubeconfig. Resolving the cluster name first would fail fast. No correctness or safety issue: the build is side-effect-free apart from a local image tag, and nothing is loaded or applied.

### Finding 2: A build failure surfaces as a raw traceback in the CLI (note, does not block)

- Place: `cmd_match` and `cmd_probe_breaker` in `src/pager_duel/cli.py`; `_run` in `src/pager_duel/cluster.py`.
- Problem: `_run` raises `RuntimeError` on any failed command. `cmd_match`'s outer handler catches only `(OSError, ValueError)`, and `cmd_probe_breaker` catches nothing, so a `docker build` failure prints a traceback instead of the clean `error: ...` line the CLI uses elsewhere.
- What goes wrong: ugly output only. The `finally` teardown still removes the cluster, so no cluster is leaked, and a missing `docker` binary raises `FileNotFoundError` (an `OSError`), which `cmd_match` does handle. This is pre-existing behaviour for the `kind load` and `kubectl apply` steps that follow; the diff adds one more failure point to the same path but does not introduce the pattern. Worth widening the caught types in a later pass, not here.

### Notes (checked, no action needed)

- **Double build in the cluster tests is harmless.** `tests/cluster/conftest.py` builds the same image (same context `shop/standin`, same tag) in a session fixture; the cluster tests then call `install_stand_in`, which rebuilds it. Measured on this machine: a warm rebuild takes 0.56 s on Docker's layer cache, matching the new docstring's claim. The fixture's session-end `docker rmi` still works, since every rebuild happens inside the session. The fixture is now partly redundant but still earns its place by guaranteeing cleanup; removing it would leave the built image orphaned.
- **Build context pollution is a non-issue.** `shop/standin/` holds untracked `__pycache__` and files the Dockerfile does not copy; the `COPY server.py catalog.json` line is an explicit list, so only those two tracked files land in the image.

### What was checked and passed

- **Every CLI install path is covered.** `rg` over `src/` finds exactly three callers of `install_stand_in`: `cmd_match` (cli.py:257), `cmd_probe_breaker` (cli.py:356) and `_setup_stand_in` used by `cmd_replay_break` (cli.py:211). All now build first. No other code path loads the stand-in image without going through this function.
- **The exact build command works from a cold state.** This machine had no `pager-duel-standin` image (the same cold state the bug report describes). Ran the command the new code issues, `docker build -t pager-duel-standin:test shop/standin`: exit 0, image named. The Dockerfile at `shop/standin/Dockerfile` copies `server.py` and `catalog.json`, both tracked in that directory, so the context is right.
- **The new test fails without the fix.** Reproduced the pre-fix `install_stand_in` (load, no build) against the test's fake runner: 0 build calls, 1 load call, so `assert len(built) == 1` fails. With the fix, `tests/test_cluster.py` passes (`1 passed in 0.01s`). The test pins the exact build argv, the build count, and the build-before-load order via call indices; it uses the module constants, so it contains nothing machine-specific.
- **No filename collision.** `tests/test_cluster.py` and `tests/cluster/test_cluster.py` coexist: the project runs pytest with `--import-mode=importlib`, and `--collect-only` over both files collects 3 tests with no import error.
- **Fast suite green.** `uv run pytest --ignore=tests/cluster -q`: 249 passed in 35.03s.
- **Types clean.** `uv run pyright`: 0 errors, 0 warnings, 0 informations.
- **Rules.** The change is minimal (one small function, one test, 46 lines) per "build only what the current task needs"; the docstrings explain why (kind can only load what Docker has; the cache makes always-build cheap), not what the code says; nothing in the diff carries private paths or machine details. The `tests/cluster/` suite was not run here (needs Docker cluster creation); per the repo's PR flow the full suite and the cluster match run once per head in CI.

## Check

Checked each finding in `standin-fix-findings.md` against the committed sources,
reproducing where possible.
No findings of my own.
The diff package matches the commit: comparing only changed lines of
`git diff 6ef5ddd..0a12f76` with the package's diff prints nothing
(`SAME-CHANGES`; only hunk context width differs).

### Finding 1 — Build runs before the kubeconfig is validated (nit)

Verdict: CONFIRMED as described (non-blocking nit).

Evidence, code: in `install_stand_in` (`src/pager_duel/cluster.py:150-154`)
`build_stand_in_image()` is called on the first line; the kubeconfig check
`_cluster_name_from_kubeconfig(kubeconfig)` runs on the second line, as an
argument to `kind load`.

Evidence, reproduction: a scratch script faked `cluster._run` with a foreign
context (`config view` answering `some-other-context`, empty `kind get clusters`)
and called `install_stand_in`:

```text
raised RuntimeError: /nonexistent/kubeconfig does not point at a kind cluster (context 'some-other-context')
call 0: docker build -t pager-duel-standin:test
call 1: kubectl --kubeconfig /nonexistent/kubeconfig config
docker build ran before the kubeconfig check failed: True
```

The full build runs before the command can fail on a wrong kubeconfig.
The finding's own assessment holds: no correctness or safety issue, ugly wait only.

### Finding 2 — A build failure surfaces as a raw traceback in the CLI (note)

Verdict: CONFIRMED as described (non-blocking note).

Evidence, code: `cluster._run` raises `RuntimeError` on any failed command
(`src/pager_duel/cluster.py:66-68`).
`cmd_match`'s outer handler catches only `(OSError, ValueError)`
(`src/pager_duel/cli.py:290`); `cmd_probe_breaker` has no `except` at all
(only `try`/`finally`, `src/pager_duel/cli.py:354-367`).

Evidence, reproduction: a scratch script made `cluster.build_stand_in_image`
raise the exact `RuntimeError` `_run` raises on a failed `docker build`, with
`cluster_up` and teardown stubbed so nothing external ran:

```text
=== cmd_match ===
RuntimeError: docker build -t pager-duel-standin:test . failed with 1:
ERROR: failed to solve
teardown ran in finally: []
=== cmd_probe_breaker ===
RuntimeError: docker build -t pager-duel-standin:test . failed with 1:
ERROR: failed to solve
teardown ran in finally: ['pager-duel']
```

Both print full tracebacks instead of the clean `error: ...` line.
(The empty teardown list for `cmd_match` is the repro passing `keep=True`, which
skips teardown by design, `cli.py:295`; the `finally` block is unconditional.)
The finding's other claims check out: a missing `docker` binary raises
`FileNotFoundError`, an `OSError` subclass, which `cmd_match` does handle;
the pattern predates this diff (`kind load` and `kubectl apply` raise the same way).

### Spot-checks of the reviewer's "checked and passed" claims

#### All three CLI install paths go through install_stand_in — CONFIRMED

`rg -n "install_stand_in" src/` finds the definition plus exactly three callers:
`cli.py:211` (`_setup_stand_in`, used by `cmd_replay_break` at `cli.py:325`),
`cli.py:257` (`cmd_match`), `cli.py:356` (`cmd_probe_breaker`).
`rg -n "docker" src/` shows the only image-load operation in `src/` is
`kind load docker-image` at `cluster.py:153`, inside `install_stand_in`.
No path loads the stand-in image without building first.

#### The new test fails without the fix — CONFIRMED

With the fix: `uv run pytest tests/test_cluster.py -q` → `1 passed in 0.03s`.
Pre-fix simulation (same fake runner as the test, build step removed, which is
exactly the 6ef5ddd body of `install_stand_in`):

```text
build calls: 0, load calls: 1
assert len(built) == 1 FAILED -> the new test fails without the fix
```

The test pins the build argv, the build count, and build-before-load order,
using only module constants.

#### Double build in the cluster tests is harmless — CONFIRMED (by reading)

`tests/cluster/conftest.py:56-69` builds the same context (`shop/standin`)
with the same tag in a session-scoped fixture and `docker rmi`s at session end;
every `install_stand_in` rebuild happens inside the session, so cleanup still
works. Warm rebuild timing on this machine: `time docker build -q -t
pager-duel-standin:test shop/standin` → `0.721 total` seconds, consistent with
the docstring's "near-instant" and the reviewer's measured 0.56 s.

#### Build context pollution is a non-issue — CONFIRMED (by reading)

`shop/standin/Dockerfile` copies an explicit list: `COPY server.py catalog.json ./`.
The directory holds `__pycache__` plus `checks.json` and `manifests.yaml`, none
of which the COPY line names.

#### No filename collision — CONFIRMED

`uv run pytest --collect-only -q tests/test_cluster.py tests/cluster/test_cluster.py`
→ `3 tests collected in 0.01s`, no import error.

#### Fast suite green and types clean — CONFIRMED

- `uv run pytest --ignore=tests/cluster -q` → `249 passed in 33.98s`
- `uv run pyright` → `0 errors, 0 warnings, 0 informations`

#### The exact build command works from a cold state — NOT RE-VERIFIED

The `pager-duel-standin:test` image already exists on this machine (built by
the reviewer's run), and this check may not remove images, so the cold build was
not repeated. The command and context the new code issues were verified correct
by the warm build above and the Dockerfile read.

### Overall verdict

Both findings are CONFIRMED exactly as filed — both are the reviewer's own
non-blocking classifications, and neither is a correctness or safety problem.
Both spot-checks of the reviewer's passed claims hold. The fast suite and
pyright are green at this commit. No blocking finding; the diff is sound to merge.

### Housekeeping note

During the Finding 2 repro the first draft of the script failed to stub one
call and briefly invoked the real `kind create cluster`; it exited non-zero but
left the `pager-duel` control-plane container running. It was deleted
(`kind delete cluster --name pager-duel`) and `kind get clusters` now reports
"No kind clusters found" — the machine is back to its pre-check state.
The corrected repro stubbed every external call.

## Response

Finding 1 was fixed, test-first, in `044dd74 fix(cluster): resolve the cluster before the cold build`: `install_stand_in` now resolves the cluster name before building, so a foreign kubeconfig fails immediately instead of after a full cold build. The new test `test_install_stand_in_resolves_the_cluster_before_building_it` failed before the fix with `AssertionError: assert not [['docker', 'build', '-t', 'pager-duel-standin:test', '.../shop/standin']]` (the build ran first) and passes after (`2 passed in 0.01s`).

Finding 2 was confirmed and is not fixed here, with reasons:

- The checker confirmed the pattern predates this diff: `kind load`, `kubectl apply` and `cluster_up` already raise the same `RuntimeError` tracebacks, and the review record for PR #23 explicitly noted and accepted that "the original `cluster_up` RuntimeError propagates out of `cmd_match` as a raw traceback". Fixing it here would widen the caught types on paths PR #23's loop already ruled on.
- The reviewer's own classification was "worth widening the caught types in a later pass, not here", and the build fix removes the most likely cold-machine failure this diff introduces.
- Widening the CLI's error handling deserves its own task with its own tests; it is recorded here rather than folded into a 61-line fix.

Gates after both commits (run by the session on the committed state):

```
uv run ruff format .        -> clean
uv run ruff check .         -> All checks passed!
uv run pyright              -> 0 errors, 0 warnings, 0 informations
uv run pytest --ignore=tests/cluster -q -> 250 passed in 35.32s   (was 249; +1 new)
uv run python gates/run.py  -> gate: no_home_paths / gate: strict_types pass
```

Counted size: 61 of 800. The cluster suite is untouched by this fix; CI runs it.