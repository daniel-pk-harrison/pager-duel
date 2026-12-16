# Review record: PR 1 of Task 13 — one resource identity, stand-in hardening

Pull request: `feat(core): one resource identity and a hardened stand-in shop`,
the first of three stacked pull requests carrying Task 13 of `docs/plans/m1.md`.

Both subagent reports below were copied verbatim. A scan for machine-specific
paths (`/home/<user>`, Windows and macOS user directories) over both reports
found no literals; the one `/home/` mention is the reviewer quoting its own
grep pattern, with no username after it.
## Review

Reviewed the diff package `review-798d3a2..3275091.diff` (commits 59420e8 and 3275091)
against the north star, the task brief and the plan's Task 13, judging this PR on its own.
Later stacked-PR files (`shop/real/`, `install.py`, the flagd rule, live tests) are not
in the diff and were not judged.

Verdict: **no blocking findings. Two non-blocking findings below.**

## Findings

### 1. The "one spelling" claim is not fully realised in this diff (note, does not block)

- Place: `src/pager_duel/match.py` (`restart_workloads`), `src/pager_duel/snapshot.py`
  (`capture` and `_split`), versus the new `src/pager_duel/resources.py`.
- Problem: `resources.py`'s docstring says identities "are built and parsed here and
  nowhere else", but at this commit three inline spellings remain outside it:
  - `match.py` compares `f"Deployment/{name}" not in self.plan.inventory` — the same
    inventory comparison the referee's rule 5 makes, still built inline.
  - `snapshot.py`'s `capture` builds snapshot keys with `f"{kind}/{name}"`, and its
    `_split` parses them with its own `partition("/")` — a second parser that does not
    validate, while the new `parse_resource_id` has no production callers at all yet
    (only `tests/test_resources.py` uses it).
- What goes wrong: nothing today — every spelling is character-identical and the tests
  prove the rewired behaviour is unchanged. But the stated purpose of the change is that
  a future format change cannot desynchronise the inventory comparisons; a format change
  that misses `match.py` would desynchronise exactly the comparison the ruling cares
  about (restart-skipping an off-limits workload), and nothing downstream would catch it.
- Why not blocking: the controller ruling scoped the rewiring to `tools.py` and
  `referee.py`, both of which are done correctly and completely, and the remaining
  copies are provably identical spellings. Suggest rewiring `match.py` (and having
  `snapshot._split` delegate to `parse_resource_id`) in one of the stacked PRs or a
  small follow-up, so the docstring becomes true.

### 2. pyyaml lands in runtime dependencies while only a test imports it (note, does not block)

- Place: `pyproject.toml` (`dependencies`), `uv.lock`.
- Problem: at this commit no file under `src/` imports yaml (`git grep` over `src/` at
  3275091 is empty); the only consumer is `tests/test_standin_manifests.py`. Judged
  alone, a test-only import belongs in the `dev` dependency group.
- What goes wrong: a shipped runtime dependency that nothing at runtime uses. In
  practice this is harmless and self-correcting within the stack: the next PR's
  `install.py` does `import yaml` at runtime (verified at 293c7e1), so the main-
  dependency placement becomes correct one PR later. The range `>=6.0.5,<7` is sane:
  the lock resolves 6.0.5 (released 2026-12-15), and pyyaml was already present
  transitively via `kubernetes` and `langchain-core`, so this only makes it explicit
  and raises the floor. Not worth churn now; flagging so the placement is a decision,
  not an accident.

## What was checked and passed

- **Diff scope.** `git diff --stat 798d3a2 3275091` matches the package exactly: 8
  files, +152/-9. No `shop/real/`, `install.py`, referee flagd-rule or live-test files.
- **Rewiring preserves the spelling exactly.** `resource_id` is literally the same
  f-string `f"{kind}/{name}"` the old inline code used, in `tools.py` (six tool results
  and the `repair_restart_shop` skip) and `referee.py` (`touched`). The referee fixtures
  in `tests/fixtures/referee/*.jsonl` use `"Deployment/otel-collector"`-style inventory
  entries and pass unmodified. Remaining inline `f"{kind}/{name}"` strings in
  `tools.py`/`snapshot.py`/`kubeclient.py` are human-readable error messages, not
  comparisons — correct to leave.
- **Full fast suite green on this exact tree.** Extracted 3275091 to a scratch dir
  (`git archive`), `uv sync --frozen`, then
  `uv run pytest --ignore=tests/cluster -q`: **261 passed in 36.32s**.
- **Types and lint.** `uv run pyright`: 0 errors, 0 warnings, 0 informations.
  `uv run ruff check .`: All checks passed. `uv run ruff format --check .`: 79 files
  already formatted.
- **The manifest tests fail without the change.** Ran `tests/test_standin_manifests.py`
  against the pre-change `shop/standin/manifests.yaml` (798d3a2) in the scratch copy:
  `test_every_container_declares_resource_requests_and_limits` and
  `test_every_pod_runs_non_root_without_privilege_escalation` both FAILED,
  `test_every_deployment_exists` passed (a sanity pin, expected to pass before and
  after). The tree was restored afterwards. The tests pin exactly what the ruling
  demanded (requests, limits, memory limit, `runAsNonRoot`, no privilege escalation,
  read-only root filesystem) on every container of every Deployment.
- **`parse_resource_id` validation is honest.** Round-trip, dots and dashes, and the
  malformed set (`""`, `"Deployment"`, `"Deployment/"`, `"/frontend"`, `"Deployment/foo/bar"`,
  `"a/b/c"`) are all covered; the second-slash and empty-parts cases are the ones a real
  malformed inventory entry would hit.
- **The hardening does not break the stand-in shop's behaviour.** Read `server.py` at
  3275091: only the backend role calls `_seed_database`, and the backend now gets
  `STANDIN_DB_PATH=/tmp/standin-catalog.db` pointing at the emptyDir `/tmp` (writable for
  uid/gid 65534 via `fsGroup`); the frontend never touches a database, so it needs no
  `/tmp` mount or `fsGroup`. The catalog ConfigMap mount stays read-only and is
  world-readable, so nobody can read it. The frontend's readiness probe is
  `/healthz` (503s when the backend is down) and there is no liveness probe anywhere —
  matching the ruling, and the manifest carries the comment explaining why.
  `STANDIN_FAIL_CHECKOUT` and the in-memory cart are untouched. The image has no `USER`
  directive, but the pod security context pins `runAsUser: 65534` with `runAsNonRoot:
  true`, and `/app` copied by the build is world-readable. Per the task brief the
  cluster suite was not re-run here (the implementer reports 6 passed in 91s on this
  tree; CI reruns it).
- **Resource bounds.** requests 25m/48Mi, limits 500m/128Mi on both containers: ample
  for two `http.server` processes with a four-product SQLite table, and bounded as the
  ruling required.
- **No machine details.** `git diff 798d3a2 3275091 | grep /home/` is empty; the
  `no_home_paths` gate's pattern (also Windows and macOS user dirs) matches nothing in
  the diff. `gates/run.py` itself needs a git checkout and could not run from the
  scratch tree; its substance was covered directly (pyright for `strict_types`, the
  grep above for `no_home_paths`), and CI runs the gates on the real branch.
## Check

Checked each finding in `pr1-findings.md` against the committed sources, reproducing where possible.
No findings of my own are added here.

Note on the tree checked: the working checkout is at `f68faf0` (two stacked PRs on top), but
`git diff 3275091 HEAD --stat` shows `src/pager_duel/snapshot.py`, `src/pager_duel/match.py`,
`src/pager_duel/resources.py`, `tests/test_snapshot.py`, `tests/test_resources.py` and
`pyproject.toml` are all unchanged since 3275091, so source readings and test runs on the
working tree apply to this PR's code. Where a claim is commit-specific, it was read with
`git show 3275091:<file>` / `git grep ... 3275091`.

## Finding 1: the "one spelling" claim is not fully realised — CONFIRMED

- `src/pager_duel/resources.py` docstring, line 5: identities "are built and parsed
  here and nowhere else (design section 6)".
- `src/pager_duel/match.py:218` (`restart_workloads`): `if f"Deployment/{name}" not in
  self.plan.inventory:` — an inline joined-key spelling, outside `resources.py`.
- `src/pager_duel/snapshot.py:55` (`capture`): `snapshot[f"{kind}/{state['metadata']['name']}"]
  = state` — inline build.
- `src/pager_duel/snapshot.py:174-177` (`_split`): its own `key.partition("/")` with no
  validation — a second parser.
- `parse_resource_id` has no production caller at 3275091. Evidence:
  `git grep -n "parse_resource_id" 3275091` returns only `src/pager_duel/resources.py:17`
  (the def) and `tests/test_resources.py` (the tests).
- The finding's claim that the remaining copies are "provably identical spellings" is also
  confirmed — see the delegation-safety section below; `resource_id` and the two inline
  spellings are the same f-string, so no behaviour differs today.
- One small correction to the finding's wording: "`git grep` over `src/` is empty" (about
  yaml, finding 2) is not literally true — `src/pager_duel/cluster.py:15` contains the
  filename `manifests.yaml` as a path constant. The substance holds: no file under `src/`
  imports yaml at 3275091 (see finding 2).

## Finding 2: pyyaml in runtime dependencies, only a test imports it — CONFIRMED

- `pyproject.toml` at 3275091, `dependencies`: `"pyyaml>=6.0.5,<7"` (line 13).
- Only importer at 3275091: `git grep -n "import yaml\|from yaml" 3275091 -- src/ tests/`
  returns exactly `tests/test_standin_manifests.py:10`.
- `uv.lock` at 3275091 resolves pyyaml 6.0.5 (sdist upload-time 2026-12-15), and pyyaml was
  already transitive via `kubernetes` and `langchain-core` — verified in the lock: the two
  packages list `{ name = "pyyaml" }` among their dependencies.
- The self-correction claim holds: `src/pager_duel/install.py` at 293c7e1 has
  `import yaml` (line 23) and `yaml.safe_load(INVENTORY_PATH.read_text(...))` (line 287),
  so the main-dependency placement becomes correct one PR later, as the finding says.

## Delegation safety: `_split` → `parse_resource_id`, and the two inline spellings

### Every caller of `_split` and every producer of the keys it parses

`_split` is private to `snapshot.py` and is called only from `net_diff`
(`snapshot.py:68,72,76`). `net_diff` is called from:

1. `src/pager_duel/match.py:312` — both arguments are `capture(admin, plan.namespace)`,
   i.e. keys built by `capture` from live Kubernetes objects.
2. `src/pager_duel/cli.py:272` and `tests/cluster/test_match.py:64` call `capture(...)` but
   only take `.values()` (ResourceStates, not keys); neither feeds keys to `net_diff`.
3. `tests/test_snapshot.py` — every `net_diff` call passes snapshots produced by
   `capture(FakeClient(...))` or filtered from a `capture` result
   (`key.startswith("Deployment/")` at lines 118-119). No test builds a Snapshot dict
   literal with hand-written keys.
4. `tests/cluster/` — no `net_diff` or `_split` use (grep: only `capture(...).values()`).
5. `tests/real/` — no `net_diff`/`_split` use (grep empty; it uses `parse_resource_id` on
   inventory entries, a different path).

No fixture or recording file produces keys for `_split`:
- `tests/fixtures/referee/*.jsonl` hold joined keys only in the `inventory` list
  (`"Deployment/otel-collector"` style) and separate `"kind"`/`"name"` fields in diff
  entries. The referee consumes inventory by set comparison (`touched & inventory`,
  `referee.py:90`) — never via `_split`.
- `breaks/standin-wrong-port.json` is a Change array with separate `kind`/`name` fields;
  `load_break` validates dict keys, not joined strings.
- Recordings are write-only: `match.py` appends events; no code loads a recording back into
  a Snapshot or calls `net_diff` on stored data (grep over `src/` for `net_diff` finds only
  `match.py:312`).

### Could a reachable key be malformed?

No. The only producer is `capture`, and a key is `f"{kind}/{name}"` where:
- `kind` comes from the `KINDS` tuple (`"Deployment"`, `"Service"`, `"ConfigMap"`,
  `"NetworkPolicy"`) — never empty, never contains `/`.
- `name` is a Kubernetes object's `metadata.name`. The API server rejects any name that is
  not an RFC 1123 subdomain (`[a-z0-9]([-a-z0-9.]*[a-z0-9])?`), which cannot be empty and
  cannot contain `/`. Test fakes use names like `frontend`, `flags`, `deny-all` — also
  well-formed.

Empirical proof across the whole fast suite: a scratch pytest plugin replaced
`snapshot._split` with a strict version that delegates to `parse_resource_id` and asserts
the result equals the old partition parse, then ran the suite:

```text
PYTHONPATH=<scratch> uv run pytest --ignore=tests/cluster -q -p strict_split_plugin
276 passed, 5 skipped in 35.47s
[strict_split_plugin] distinct snapshot keys parsed: 7
  ConfigMap/flags, ConfigMap/ports, Deployment/frontend,
  NetworkPolicy/deny-all, NetworkPolicy/rogue, Service/frontend, Service/legacy
```

(The 5 skips are `tests/real/test_real_shop.py`, gated on `PAGER_DUEL_REAL_SHOP=1` — a
later PR's env-gated tests, not related. Baseline without the plugin: `276 passed,
5 skipped in 35.26s`.)

So on every key reachable in production code paths and the entire test suite,
`parse_resource_id` accepts the key and returns exactly what the old `_split` returned.
The divergence exists only for inputs nothing produces — demonstrated directly:

```text
key                    old _split              parse_resource_id
'Deployment'           ('Deployment', '')      ValueError
'Deployment/'          ('Deployment', '')      ValueError
'/frontend'            ('', 'frontend')        ValueError
'Deployment/foo/bar'   ('Deployment', 'foo/bar') ValueError
'a/b/c'                ('a', 'b/c')            ValueError
''                     ('', '')                ValueError
```

Answer: delegating `_split` to `parse_resource_id` changes behaviour on no input reachable
in production or tests. The old parse never encounters a malformed key because the only
producer is `capture`, whose keys are structurally well-formed (fixed `KINDS` prefix +
API-server-validated names), and no fixture, break script or recording feeds `_split`.

### Are the inline spellings character-identical to `resource_id`?

Yes, on every input, not merely every reachable one:
- `resource_id` is `return f"{kind}/{name}"` (`resources.py:14`).
- `capture` builds `f"{kind}/{state['metadata']['name']}"` (`snapshot.py:55`) — the same
  f-string mechanism, same `/` literal. Even for a hypothetical non-string `metadata.name`,
  both go through the same f-string formatting, so output is identical.
- `match.py:218` builds `f"Deployment/{name}"` with `name = str(resource["metadata"]["name"])`
  — identical to `resource_id("Deployment", name)`; the literal `"Deployment"` equals
  `KINDS[0]`. The production twin at `tools.py:312` already uses
  `resource_id("Deployment", name)` for the same inventory-membership test, so the two
  comparison sites are string-identical today.
- Corroboration: `install.py` (293c7e1) builds inventory entries with `resource_id`
  (lines 174-183), and the referee fixtures' `"Deployment/otel-collector"` entries match
  both spellings byte-for-byte.

## Overall verdict

Both findings CONFIRMED as written, with one wording correction (the yaml grep over `src/`
hits a filename constant in `cluster.py:15`, though no import exists — the substance of
finding 2 stands). Both remain non-blocking notes. The delegation fix the ruling is
weighing is behaviourally safe: `_split` → `parse_resource_id` changes nothing on any
reachable input (proved by whole-suite run under a strict delegating parser), and the two
inline spellings in `match.py` and `snapshot.capture` are character-identical to
`resource_id` on every input.
## Response

**Finding 1 — fixed in this pull request.** Ruling: complete the rewiring here,
because the commit subject of 59420e8 promises the identity is "shared
everywhere" and `resources.py`'s docstring says identities are "built and
parsed here and nowhere else"; leaving three inline spellings would make both
false. Commit e968794 ("refactor(core): match and snapshot join the shared
identity") rewires all three sites:

- `match.py` `restart_workloads` compares `resource_id("Deployment", name)`.
- `snapshot.py` `capture` builds keys with `resource_id(kind, ...)`.
- `snapshot.py` drops its private `_split`; `net_diff` parses keys with
  `parse_resource_id` at all three call sites.

The fix changes no behaviour, so no new failing test is required by the
review rules; the safety evidence is the checker's, quoted here:

- The checker proved `_split` is called only by `net_diff`, whose only
  snapshot producer is `capture` (fixed `KINDS` prefixes plus API-server-
  validated names), and ran the whole fast suite under a strict
  `parse_resource_id`-delegating parser: `276 passed, 5 skipped`, with all 7
  distinct snapshot keys identical under both parsers.
- The checker proved the two inline spellings are character-identical to
  `resource_id` on every input, not merely reachable ones.

Gate evidence at e968794 (pr1 head): `uv run ruff format .` (1 file
reformatted, 78 left unchanged), `uv run ruff check .` — All checks passed,
`uv run pyright` — 0 errors, 0 warnings, 0 informations,
`uv run pytest --ignore=tests/cluster -q` — **261 passed in 35.30s**,
`uv run python gates/run.py` — both gates pass, exit 0. The stacked branches
were rebased onto the new head: pr2 suite **266 passed in 35.15s**, pr3 suite
**276 passed, 5 skipped in 35.39s**, and `git diff 383b95c feat/real-shop-pr3`
shows only the rewiring plus the plan's ticked checkboxes.

**Finding 2 — no change.** Ruling: leave pyyaml in the main dependency group.
The checker confirmed the placement is only correct one PR later (install.py
imports yaml at runtime in PR 2), but the reviewer's own verdict was "Not
worth churn now; flagging so the placement is a decision, not an accident."
It is now a decision: PR 2's `install.py` is the first runtime consumer, and
moving the dependency between stacked PRs would only add a conflict surface.
The checker's wording correction is noted (the yaml grep over `src/` hits the
filename constant `manifests.yaml` in `cluster.py:15`, though no import
exists); the substance of the finding stands as recorded.