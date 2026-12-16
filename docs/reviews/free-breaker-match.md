# Review record — the free-breaker match mode (milestone 2, task 1)

Branch `feat/free-breaker-match`, range f58b34f..8226610 (4 commits: adc2e8a the failing
tests, ed6c58d the implementation, 26ef812 the factory assertions through the cmd_match
wiring, 8226610 the cluster test and the task's plan ticks). Reviewed per AGENTS.md with
two fresh subagents, one after the other. The reviewer received the diff (a review
package of the range), the task brief, the north star and the plan's Global Constraints —
not the implementer's report. The checker received the findings, the diff and the spec:
it reproduced each finding, added none of its own, and re-ran the reviewer's green claims
on the same checkout. Both reports are copied below word for word (each one's top heading
removed); both were written to the session's git-ignored scratch directory before being
copied here. One deviation from word-for-word: the check report's quoted private-path scan
pattern contained a literal home-directory path and the machine's username; they are
replaced with `<home-path>` and `<username>` so this record stays free of machine details.

## Review

Reviewed range: f58b34f..8226610 (4 commits). Read: the diff, the task brief,
docs/north-star.md, the m2 plan's Global Constraints, AGENTS.md, and the repo
sources (match.py, cli.py, agents.py, cluster.py, tests). Checks run on this
checkout: `uv run ruff format --check .` (97 files formatted),
`uv run ruff check .` (all passed), `uv run pyright` (0 errors, 0 warnings),
`uv run pytest tests/test_match.py tests/test_cli.py -q` (35 passed),
`uv run pytest --ignore=tests/cluster -q` (321 passed, 8 skipped),
`uv run python gates/run.py` (exit 0). Cluster tests were not run: Docker is
outside this reviewer's allowed commands.

## Findings

### 1. The brief's factory test is folded into the cmd_match wiring test

Place: tests/test_cli.py:162-197 (commit 26ef812).

Problem: the brief asks for two tests in tests/test_cli.py — a factory test
(`_free_agent_factory(plan).make("breaker", ...)` returns a `BreakerAgent`,
`make("oncall", ...)` an `OncallAgent`) and a cmd_match test. Only the cmd_match
test exists; the factory assertions ride inside it as isinstance checks on the
factory cmd_match hands to `play_match`. Commit 26ef812 documents the reason:
pyright strict (`reportPrivateUsage`) refuses a test module reaching into
`cli._free_agent_factory`.

Consequence: none today — the wiring test proves the same three facts (no
script load, `break_name=None` with `breaker_model=LOCAL_MODEL`, breaker gets a
`BreakerAgent` and on-call an `OncallAgent`), through the public surface
instead. The deviation is deliberate and recorded in the commit message.

Blocks: no.

### 2. No test pins that the BreakerAgent is built from the plan's values

Place: tests/test_cli.py:196-197; src/pager_duel/cli.py:215-221.

Problem: the isinstance assertions cannot tell
`max_steps=plan.breaker_max_steps, wall_clock_s=plan.wall_clock_s,
fingerprints_seen=sorted(plan.fingerprints_seen)` from hardcoded defaults
(40, 1200.0, `[]`). The implementation is exactly what the brief specifies, so
the code is right; it is simply unpinned by a test.

Consequence: every plan field currently holds its constructor default, so no
behavior differs today. The gap bites in Task 2, when `--seen` populates
`fingerprints_seen`: a factory that silently ignored
`plan.fingerprints_seen` would keep every test green while the breaker never
learns its earlier breaks, weakening the repeat rule's visibility. One
extra assertion (e.g. a plan with `fingerprints_seen=frozenset({"x"})` or
`breaker_max_steps=7` checked against the built agent, or a fake adapter/loop
recording its arguments) would close it.

Blocks: no.

### 3. Pre-existing: the on-call factory never passes the plan's limits to OncallAgent

Place: src/pager_duel/cli.py:222 (free) and cli.py:203 (scripted twin).

Problem: both factories construct `OncallAgent(...)` without
`max_steps=plan.oncall_max_steps` or `wall_clock_s=plan.wall_clock_s`, so the
agent runs its constructor defaults (60 steps, 1200 s) while the match event's
`limits` block reports the plan's values. This change copies the milestone-1
scripted factory verbatim, as the brief requires ("as today"), so it is not a
regression introduced here.

Consequence: none while the plan defaults equal the constructor defaults
(they do: 60/1200.0). If a later task varies `plan.oncall_max_steps`, the
recording's `limits` would misreport what the agent enforced.

Blocks: no (out of scope for this change; noted so a later task does not
inherit the mismatch silently).

### 4. The "free" label collides with a hypothetical script named `free`

Place: src/pager_duel/match.py:299-300.

Problem: `break_label` maps `None` to the literal `"free"`, and nothing reserves
that name: a `breaks/free.json` script would produce the identical recording
name pattern and the same `"break": "free"` event value as a real free match,
making the two indistinguishable in recordings.

Consequence: only if someone commits a break script named `free`. No such
script exists and the load path does not reject the name. A one-line reservation
in `load_break` or the CLI would close it.

Blocks: no.

### 5. The cluster test was not run here — cannot verify from diff

Place: tests/cluster/test_match.py:167-235.

Problem: none established. The test follows the brief exactly: the named test,
exactly two differences from `test_scripted_match_on_the_stand_in`
(`break_name=None`; breaker acts through the RBAC-scoped `agent` client),
fixer stays `_ScriptAgent(admin, invert_diff(changes))`, and it asserts
validation passed, verdict won, recording exists and names itself `-free.jsonl`
with `"break": "free"` in the match and break events. The agent Role grants
`update`/`patch` on services (src/pager_duel/cluster.py:26-31), so the
breaker's identity can perform the wrong-port change; no RBAC change was needed
or made.

Consequence: whether it actually passes against a live kind cluster is not
established by this review — Docker was outside the allowed commands. Needed to
confirm: `timeout 900 uv run pytest tests/cluster/test_match.py -q` on a machine
with Docker, or the CI cluster run's log.

Blocks: no (recorded as cannot-verify, per review rules).

## Spec compliance against the brief

- `MatchPlan.break_name: str | None`, position kept, docstring updated: PASS
  (src/pager_duel/match.py:58-67).
- `play_match` with `None`: skips `load_break` via `_load_break_if_scripted`
  (match.py:112-115, 303), records as `{ts}-free.jsonl` and writes
  `"break": "free"` in the match and break events (match.py:299-300, 317, 377);
  diff measurement, validation, page, judge and reset are untouched — the
  scripted path computes the same `break_label` as before: PASS.
- `cli._free_agent_factory` construction matches the brief verbatim:
  `BreakerAgent(LocalOpenAIAdapter(LOCAL_MODEL_URL, plan.breaker_model), server,
  fingerprints_seen=sorted(plan.fingerprints_seen), max_steps=plan.breaker_max_steps,
  wall_clock_s=plan.wall_clock_s)`; on-call unchanged (cli.py:208-224): PASS.
- `cmd_match`: `--break` optional with the required help text; mode decision and
  all validation (`load_break`, script hash) before `cluster_up`; free mode sets
  `breaker_model=LOCAL_MODEL`, loads no script, uses `_free_agent_factory`;
  scripted path is exactly the old one (cli.py:325-411, 510-514): PASS.
- Four required tests: 3 present as named, the fourth (CLI factory test) folded
  into the wiring test with a recorded reason (finding 1): PASS with deviation.
- Cluster test per the brief's two differences: PASS as written, run unverified
  here (finding 5).
- Plan steps ticked in docs/plans/m2.md, Task 1 only: PASS.
- Repo hard rules: referee (referee.py) and breaker allowlist (AGENT_ROLE_RULES)
  untouched — no new validation rule; both sides go to `LOCAL_MODEL_URL`
  (`http://127.0.0.1:9932`), no hosted model anywhere in the diff; no private
  paths or machine details in any committed file; all four commits end with
  `Assisted-by: Qwen4-35B-A3B`: PASS.

## Verdict

Spec compliance: pass on every brief requirement, with one documented
deviation (the CLI factory test folded into the cmd_match wiring test,
commit 26ef812) and one item that cannot be verified without Docker (the
cluster test's live run). Backward compatibility holds: the scripted path's
recording name and events are computed identically, all 321 fast tests pass,
and the only scripted-behavior edit is a guard in the test helper `_play`.
Code quality is good: the change is small, the `break_label` factoring is the
minimal way to thread "free" through three uses, the comments state why rather
than restating code, and the four findings above are test-coverage tightening
and a pre-existing limits mismatch, not defects in what shipped. Nothing found
blocks the merge.

## Check

Checker ran on checkout `8226610` (`git rev-parse HEAD` → `82266107490b9399c087201f7b2bda3da998f9f2`,
`git status --porcelain` empty), the same HEAD the review range ends at.
Findings file checked: `.superpowers/sdd/m2/task-1-findings.md`, range f58b34f..8226610.

## Findings

### 1. The brief's factory test is folded into the cmd_match wiring test — CONFIRMED

- Read tests/test_cli.py:162-197: exactly one new test,
  `test_omitting_break_plays_a_free_match_with_the_local_model`. It asserts
  `plans[0].break_name is None`, `plans[0].breaker_model == cli.LOCAL_MODEL`, and
  isinstance checks on the factory `cmd_match` captured:
  `isinstance(factories[0]("breaker", ...), cli.BreakerAgent)` and
  `isinstance(factories[0]("oncall", ...), cli.OncallAgent)`. No separate
  `_free_agent_factory(plan).make(...)` test exists — `grep -rn "_free_agent_factory"
  tests/` matches nothing.
- The recorded deviation reason is real. `pyrightconfig.json:4` sets
  `"typeCheckingMode": "strict"`, and a probe file (in /tmp, since the repo is read-only here)
  reaching into the private factory gets:
  `uv run pyright /tmp/pager-duel/check-task1/probe_factory_access.py` →
  `error: "_free_agent_factory" is private and used outside of the module in which it is declared (reportPrivateUsage)`.
- Commit 26ef812's message documents exactly this ("pyright strict refuses outside the
  module and the config is protected").
- The reviewer's "consequence: none today" holds: the isinstance check on the breaker side
  can only be satisfied by `_free_agent_factory` (the scripted factory returns `_ScriptAgent`
  for the breaker), so the wiring test does prove cmd_match chose the free factory.
- Correction: none. Severity "blocks: no" is right.

### 2. No test pins that the BreakerAgent is built from the plan's values — CONFIRMED

- `grep -rn "breaker_max_steps\|wall_clock_s\|fingerprints_seen" tests/test_cli.py tests/test_match.py`
  matches only tests/test_match.py:122,129 — `_plan()`'s own defaults. No test asserts the
  values the factory passes into `BreakerAgent`.
- Read src/pager_duel/cli.py:213-221: the factory passes `fingerprints_seen=sorted(plan.fingerprints_seen)`,
  `max_steps=plan.breaker_max_steps`, `wall_clock_s=plan.wall_clock_s` — the implementation
  matches the brief verbatim, as the finding says.
- "All plan fields currently hold their constructor defaults" verified: cmd_match builds
  MatchPlan without those fields (cli.py plan construction in the diff), and MatchPlan's
  defaults (match.py: breaker_max_steps=40, oncall_max_steps=60, wall_clock_s=1200.0) equal
  BreakerAgent's constructor defaults (agents.py:309-310: max_steps=40, wall_clock_s=1200.0)
  and fingerprints_seen=() vs [].
- The Task-2 forward risk (a factory silently ignoring `plan.fingerprints_seen` staying green)
  is a real property of an isinstance-only test; BreakerAgent stores them privately
  (`self._max_steps`, agents.py:195-196), so pinning would need a non-default plan value plus
  some inspection seam — the finding's suggested remedies are reasonable.
- Correction: none. "Blocks: no" is right; this is a coverage gap, not a defect.

### 3. Pre-existing: the on-call factory never passes the plan's limits to OncallAgent — CONFIRMED

- Read src/pager_duel/cli.py:203 (scripted) and :222 (free): both are
  `OncallAgent(LocalOpenAIAdapter(LOCAL_MODEL_URL, model), server, alert=alert)` — no
  `max_steps` or `wall_clock_s`. agents.py:338-339: OncallAgent defaults max_steps=60,
  wall_clock_s=1200.0.
- The limits block in the match event reports the plan's `oncall_max_steps` and `wall_clock_s`
  (match.py play_match, the `"limits"` dict), and MatchPlan defaults oncall_max_steps=60,
  wall_clock_s=1200.0 — equal to the constructor defaults today, so no behavior differs, as
  the finding says.
- "Pre-existing, not a regression here" verified: the diff shows cli.py:197-205 (scripted
  factory) as untouched context; only the free factory is new, and its on-call line is
  verbatim the brief's "as today".
- Cited lines check out (cli.py:222 free, cli.py:203 scripted twin).
- Correction: none. "Blocks: no (out of scope)" is right.

### 4. The "free" label collides with a hypothetical script named `free` — CONFIRMED

- Read src/pager_duel/match.py:300-301: `break_label = "free" if plan.break_name is None else
  plan.break_name`; the recording name and both `"break"` event values flow from it.
- `load_break` (match.py:99-109) builds `directory / f"{name}.json"` and validates only the
  file's content — it does not reject or reserve the name `free`.
- `ls breaks/` → real-proxy-wrong-port.json, standin-netpol-deny.json, standin-wrong-port.json:
  no `free.json` exists, so the collision is hypothetical, exactly as the finding states.
- Correction: none. "Blocks: no" is right; the finding already scopes the consequence to a
  script that does not exist.

### 5. The cluster test was not run — cannot verify from the diff — CONFIRMED (as cannot-verify)

- The finding establishes no defect; it records that the live run is unverified without Docker,
  which is true for this checker too (Docker and tests/cluster are outside the allowed commands).
- Static read confirms everything the reviewer claimed about the test as written
  (tests/cluster/test_match.py:167-235): `break_name=None` in the plan (line 183), breaker
  `_ScriptAgent(agent, changes)` on the RBAC-scoped client (line 199), fixer stays
  `_ScriptAgent(admin, invert_diff(changes))` (line 200), and the assertions cover recording
  exists, name ends `-free.jsonl`, `match`/`break` events carry `"break": "free"`,
  validation passed, verdict won. It differs from `test_scripted_match_on_the_stand_in` only
  in those two places (scripted test uses `_ScriptAgent(admin, changes)` for the breaker,
  line 103).
- RBAC claim verified: cluster.py AGENT_ROLE_RULES (the first rule, ~lines 27-33) grants
  `update`/`patch` on `services` to the agent identity, so the wrong-port change is within
  the breaker's own identity's reach; no RBAC change appears in the diff.
- Correction: none. It stays a cannot-verify item for whoever has Docker (CI cluster run or a
  local `timeout 900 uv run pytest tests/cluster/test_match.py -q`).

## Spec compliance claims spot-checked

- `MatchPlan.break_name: str | None` first field, docstring updated — match.py:65 and 58-64: PASS.
- Scripted path unchanged: `break_label` equals the old `plan.break_name` for a string name;
  recording pattern, match and break events identical — confirmed by reading the diff and
  match.py:300-301, 317, 377. The only scripted-behavior edit is the `_play` guard in
  tests/test_match.py (raises ValueError on `break_name=None`), as the verdict claims: PASS.
- `_free_agent_factory` matches the brief verbatim (cli.py:208-224): PASS.
- `cmd_match`: `--break` optional with the required help text; mode decision and validation
  before `cluster_up`; free mode sets LOCAL_MODEL and no script load (cli.py:510-514,
  325-340): PASS.
- m2.md: Task 1's six steps ticked `[x]`, Task 2 untouched (diff, docs/plans/m2.md:43-58): PASS.
- Referee and allowlist untouched: the diff's file list is docs/plans/m2.md, src/pager_duel/cli.py,
  src/pager_duel/match.py, tests/cluster/test_match.py, tests/test_cli.py, tests/test_match.py —
  no referee.py, no cluster.py: PASS.
- No hosted model or private paths in the diff:
  `grep -nE "anthropic|api\.openai|sk-ant|<home-path>|<username>"` over the diff file → no matches;
  both sides use `LOCAL_MODEL_URL = "http://127.0.0.1:9932"` (cli.py:47): PASS.
- All four commits carry `Assisted-by: Qwen4-35B-A3B`:
  `git log --format='%h %(trailers:key=Assisted-by)' f58b34f..8226610` → 8226610, 26ef812,
  ed6c58d, adc2e8a each show the trailer: PASS.

## Green-claim re-runs (this checkout, HEAD 8226610)

| Claim | Command | Result |
|---|---|---|
| 35 targeted tests pass | `uv run pytest tests/test_match.py tests/test_cli.py -q` | `35 passed in 0.70s` — holds |
| gates exit 0 | `uv run python gates/run.py` | `gate: no_home_paths / recording_schema / strict_types`, exit 0 — holds |
| ruff format clean | `uv run ruff format --check .` | `97 files already formatted` — holds |
| ruff check clean | `uv run ruff check .` | `All checks passed!` — holds |
| pyright 0 errors | `uv run pyright` | `0 errors, 0 warnings, 0 informations` — holds |
| full fast suite | `uv run pytest --ignore=tests/cluster -q` | `321 passed, 8 skipped in 37.75s` — holds |

Cluster tests not run here (Docker outside this checker's allowed commands), consistent with
the reviewer's own limitation and finding 5.

No green claim failed.

## Verdict

All five findings CONFIRMED as stated (four real-but-non-blocking observations, one
cannot-verify item), no wording or severity corrections needed. The reviewer's verdict —
spec compliance with one documented deviation, nothing blocks the merge — stands on the
evidence re-run here.

## Response

No blocking findings. All five confirmed findings are non-blocking; the ruling on each
(controller, 2026-12-16, on checkout 8226610):

- **F1 — the factory test folded into the wiring test:** accepted as the documented
  deviation; no change. pyright strict's reportPrivateUsage refuses a test module calling
  `cli._free_agent_factory` (the checker reproduced it: "private and used outside of the
  module in which it is declared"), `pyrightconfig.json` is owner-protected with no test
  overrides and `enableTypeIgnoreComments: false`, and the repo's own tests already avoid
  the cli's private names — the cluster tests define their own `_ScriptAgent` rather than
  import cli's. The wiring test proves the same facts through the public surface: the
  breaker-side isinstance check can only be satisfied by the free factory, because the
  scripted factory returns a `_ScriptAgent` for the breaker. Commit 26ef812's message
  records the reason.
- **F2 — no test pins the plan's values into the BreakerAgent:** confirmed as a coverage
  gap; the implementation is right (cli.py passes the plan's three values verbatim). Not
  fixed in this PR — ruling with reason: a pin has teeth only when the plan's values
  differ from the constructor defaults, and today they are equal (40 / 1200.0 / empty, and
  `cmd_match` exposes no flag that varies the breaker's limits), so an assertion added now
  would pass against a hardcoded factory too. The first moment the values differ is Task
  2, where `--seen` populates `plan.fingerprints_seen`. Carried: Task 2's dispatch
  requires extending the CLI factory test to assert the BreakerAgent receives
  `sorted(plan.fingerprints_seen)` and the plan's limits, in a run where `--seen` makes
  them non-default. The carry is recorded in the milestone ledger.
- **F3 — the on-call factory never passes the plan's limits:** pre-existing and out of
  scope; not fixed here. The brief mandates both factories' on-call line verbatim
  ("as today"), and the scripted factory is untouched context in this diff. No misreport
  happens today because MatchPlan's defaults (60 / 1200.0) equal OncallAgent's constructor
  defaults. Carried to milestone 3: if M3 varies `oncall_max_steps` or `wall_clock_s` —
  which hosted on-call models may force — both factories must pass the plan's values, or
  the match event's `limits` block must stop reporting them. Recorded in the ledger as a
  required M3 carry.
- **F4 — the "free" label collides with a hypothetical script named `free`:** not fixed —
  no such script exists (the checker listed `breaks/`: three scripts, none named `free`),
  the collision needs someone to commit that name, and a reservation guard would be
  speculative code for a file that does not exist ("build only what the current task
  needs"). If a script named `free` is ever added, the recording-name review catches the
  collision and a one-line reservation in `load_break` is the fix then.
- **F5 — the cluster test unrunnable by the review loop:** resolved by the implementer's
  cited evidence rather than the loop: `timeout 900 uv run pytest tests/cluster/test_match.py -q`
  → 3 passed in 299s (exit 0), no leftover `pager-duel` clusters (task-1 report; Docker is
  outside both reviewers' allowed commands, per the repo's review rules). The checker
  statically verified the test carries the brief's exactly-two-differences shape and all
  of its assertions.

No code changed in response: the rulings above fix nothing and change nothing, so there is
no new failing-test obligation. Gate state at the final HEAD 8226610, re-run by the
checker on this checkout: `ruff format --check` (97 files) and `ruff check` clean, pyright
0 errors / 0 warnings / 0 informations, fast suite 321 passed / 8 skipped in 37.75s,
`gates/run.py` exit 0. This record adds no code; the format check is re-run after this
commit lands, per the lesson from the plan PR.

### Addendum — the CI failure and the fix (after the review loop)

After the record above was committed, the PR's cluster job failed (CI run 49830145261):
the new free test timed out at its own setup wait — 8 pods, one per ReplicaSet hash per
deployment, never Ready within 180s, and the attached pod table was empty. The gate job
is the aggregator and failed with it.

The failure is not specific to this PR: the cluster job had also failed on main's three
post-merge runs since the netpol test landed (runs 49800589879, 49824269893,
49826597167 — the last two on docs-only commits), always at a match test's setup wait,
always on a pod from the original manifest ReplicaSet — the same ReplicaSet hash appears
in every run and in this PR's run — stuck Terminating for minutes on the loaded runners.

The mechanism, confirmed on the live cluster during a local control run: each match's
`play_match` calls `restart_workloads` three times (undo, judge, reset), stamping
`restartedAt` on every Deployment — each stamp creates a new ReplicaSet and leaves the
old pod Terminating; the test's finally block re-applies the known-good manifests, one
more rollout; the session cluster accumulates eight or more ReplicaSets per deployment
with six Terminating pods mid-match (observed live). The next test's
`kubectl wait --all` counts the dying pods. Locally termination finishes in seconds — the
pre-fix control run passed 9 tests in 327s — but on a loaded CI runner it drags past
180s. `kubectl wait` lists only the pods not Ready at the timeout, so every stuck pod in
all four failures was a Terminating one.

The fix, on this branch: `wait_ready` now waits only on live pods — `get pods -o json`
filtered by `deletionTimestamp` — retries transient wait errors until the deadline, and
attaches the pod-state diagnostics to a timeout, to the deadline, or to an empty
namespace at the deadline ("no live pod in namespace ..."). The real-path callers
(`cmd_match`, the probe, the real-shop install) all wait on freshly installed clusters,
where no pod is dying and the change is a no-op.

The behavior change carries a test that failed before it, per the review loop's rule:
`test_a_dying_pod_is_not_waited_for` and
`test_a_namespace_that_never_gains_a_live_pod_times_out_with_the_state_attached`
(tests/test_cluster.py) failed against the old code — 2 failed, 4 passed in 0.24s, the
first with the wait targeting `--all` instead of the live pod, the second with DID NOT
RAISE — and pass after. The integration test `test_wait_ready_outlives_an_empty_namespace`
(tests/cluster/test_cluster.py) pinned the old empty-namespace message; it now pins the
new contract, and its waited-its-deadline assertion stands. The first post-fix cluster
run caught exactly that (8 passed, 1 failed); the run after the update passed 9 tests in
326s (exit 0), against the pre-fix control's 9 in 327s. Fast suite 323 passed / 8
skipped; ruff, pyright and gates clean at the branch's final state.
