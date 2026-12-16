# Review record: the milestone 3 plan

PR: `docs(plans): the milestone 3 plan`, branch `docs/m3-plan`. The artifact under
review is `docs/plans/m3.md` at 4abf252; the loop's fixes are in d8d46d4, applied
after the loop (north star section 9: fixes are not reviewed again). The reviewer
and the checker were two fresh subagents run one after the other, read-only on the
repo; the checker reproduced every finding with commands and outputs. Neither
report needed sanitization: both name only repo paths and the project's scratch
directory under /tmp.

## Review

Reviewed read-only on branch `docs/m3-plan` against `docs/north-star.md`, `AGENTS.md`,
`docs/design.md` sections 11-14 and 19, and the code the plan touches.

## What I checked

- The plan end to end against north-star sections 3, 6, 9, 11, 12 and design sections 11, 12, 13, 14, 19: every milestone-3 requirement (second local model, two hosted models under one shared cap, key fallback, per-call spend, model selection on both CLI sides, resumable multi-match runs, the milestone runs and file) has a task. Nothing in the plan is outside milestone 3.
- Baseline state: `uv run pytest --ignore=tests/cluster --ignore=tests/real -q` → 325 passed; `uv run python gates/run.py` → all gates pass.
- Task 1's claimed consumed names in `models.py` (`ModelAdapter`, `StepResult`, `Usage`, `ToolCall`, `ToolSpec`, `ModelCallError`, `_retry_delay`, retry constants) — all exist. Adding defaulted fields to the frozen dataclasses is compatible.
- Task 2's claims: `match.steps_event`, `recording.append_event`, the gate's `ALLOWED_EVENT_TYPES` and its docstring; that `gates/checks/**` is not in `gates/protected.txt` (true — but see Finding 1); that local-only recordings can stay byte-identical (true).
- Task 3: `.runs/` is not currently in `.gitignore` (the plan adds it before task 4 uses it); `Path.home()` passes the no-home-paths gate (it scans tracked files for literal home paths); the ledger imports nothing from the package, so task 5's `models.py` import of it is not circular; the boundary test math (cap 400, committed 395: `fits(6.0)` False, `at_margin()` True) is consistent.
- Task 4's claims about the code: `require_local_model` exists and is used by `cmd_match` and `cmd_probe_breaker`; both on-call factories today omit `max_steps`/`wall_clock_s` and the agent defaults (60 / 1200 s) do match `MatchPlan`'s defaults — the "plumbing fix" claim is accurate; the test patterns the plan says to follow exist in `tests/test_cli.py` (cluster_up stubs, the `RecordingBreaker` kwarg capture); `seen_fingerprints` exists with the described per-model filtering; the reservation numbers (1.60 Opus / 0.80 Sonnet) are exactly twice the design section 11 per-side estimates.
- Task 8's claims about existing artifacts: `breaks/real-proxy-wrong-port.json` exists; `recordings/m1/m1-first-match.jsonl` holds that break and a verdict (`won: true`, "won: hold passed, fix survived restart, no regressions"); milestone 2's plan step 3 (seeded-dedup demo) is indeed unticked; issues #37 (three referee questions for the owner) and #38 (policy gate has no all-fail milestone form) exist and the plan's references to them are accurate.
- Task ordering and interface consistency: task 1 → 2 → 5 and task 3 → 4 → 5, task 6 → 7 agree on names and signatures (`BudgetLedger.commit(cost_usd, model=...)`, `KeyRing.note_failure`, `AllKeysFailed`, `resolve_model`, `match_key`, the cost event shape). Task 5 growing the adapter with `ring`/`budget` after task 4 builds it plainly is coherent.
- Money and safety rules: the $10 margin bounds overshoot to one call; spend is committed per call and never refunded, matching design section 11; keys are memory-only, error text names the path not contents, tests scan for sentinels; CI never calls a hosted model (tests use `httpx.MockTransport`; hosted runs need `--hosted` plus a cap, checked before `cluster_up`); the ruling on who starts hosted matches is well-grounded in north-star sections 6 and 9 (design section 19 is stricter, and the plan says plainly that the north star wins).
- CI fit: the fast suite plus `gates/run.py` is what the plan's per-task chain runs; new tests are `MockTransport`/`tmp_path`-fast; the cluster job is path-triggered and unchanged in cost; `pyyaml` and `httpx` are already dependencies.
- Milestone-file rules: task 8's `Recording:` / `Verdict:` line forms match both `gates/policy.py` `check_milestones` regexes and the recording gate's resolution rule; the all-fail fallback follows milestone 2's ruling and issue #38.

## Findings

### 1. Task 2's gate change will certainly fail CI's policy gate — the plan treats it as a maybe

**Place:** Task 2, Interfaces, fourth bullet ("The gate's `ALLOWED_EVENT_TYPES` grows by `"cost"` ... `gates/checks/**` is not in `gates/protected.txt` ... if CI's policy gate ever disagrees, that is an issue for the owner, never a workaround").

**Problem:** The claim that `gates/checks/**` is not in `gates/protected.txt` is true but misses the real rule. `gates/policy.py` `check_protected` refuses any pull request that *modifies* (status other than `A`) a file under `gates/checks/**` unless the PR carries the `owner-gate-change` label — a protected list is not the only protection. This behavior is deliberate and pinned by a test (`tests/gates/test_policy.py`: `("M", "gates/checks/no_prints.py", set(), True)` → refused), and CI runs the policy check from the base copy on every PR. `recording_schema.py` has never been modified since it was added. The label is the owner's; the builder cannot apply it. So the collision is not a hypothetical "if CI's policy gate ever disagrees" — it is certain. The gate's docstring saying the list grows when a type lands describes what the list is for, not who may change the file.

**What goes wrong because of it:** Task 2's PR fails the checks job and cannot merge, unattended or not. The plan's local verification chain does not catch this: `gates/run.py` runs each gate standalone against committed recordings (which hold no `cost` events yet, so they pass), and neither the pre-commit hooks nor the fast suite run the policy PR-diff check. The implementer follows the plan to "merge on green", watches auto-merge sit forever, and only then reads the log. Task 5 (consumes the `cost` event) and task 8 (reads it in the validation runs) are blocked behind it, and the plan gives no ordering around the stall — tasks 3 and 6 are independent and could proceed, but the plan never says so, and no owner issue is opened up front.

**Blocking or not:** Blocking. A milestone-3 task as written cannot reach `main` without an owner action the plan does not schedule. The plan must either open the owner issue before task 2 starts (with the exact one-line change and the reason the gate must grow, per design section 12), sequence the independent tasks while it waits, or state the merge hold explicitly.

### 2. Task 1's cost math contradicts itself: prices are keyed by undated names but computed "from the answered model's price"

**Place:** Task 1, Produces (`HOSTED_PRICES` "with exactly `claude-opus-5-5` ... and `claude-sonnet-5-5`"; "a model with no price entry is a programming error, raised as `ModelCallError`") vs Step 3 ("the cost computed from the answered model's price") vs the task's own test data (`model: "claude-opus-5-5-20260101"` as the answered name) and Task 5 (`budget.commit(cost_usd, model=<answered>)`).

**Problem:** An Anthropic-style response carries the resolved, dated model name — the plan's own test uses `claude-opus-5-5-20260101`, so the author expects it. A price lookup by answered name against keys that are "exactly" the two undated names finds no entry, and the plan's own rule then raises `ModelCallError`. Looking the price up by the requested name instead makes Step 3's sentence wrong. The plan states both rules and never says which one the code implements, nor how the answered (dated) name maps to the price entry.

**What goes wrong because of it:** On the literal reading, the first hosted response with a dated name — which the plan itself anticipates — raises `ModelCallError` after the call has already been billed, mid-match, in the real-money runs of task 8. The spend of that call is also never committed to the ledger (task 5 commits only after a successful parse), so the ledger drifts from the invoice. Either way the cost the cap enforces is not the cost that was incurred, and the north star's "never passes its spending cap" rests on this number.

**Blocking or not:** Blocking. The plan must pick one rule and state it (the natural fix: price by the requested registry name, record the answered name for the recording only), and resolve it together with Finding 5's question of what model string the request sends.

### 3. Task 8's cache check has no data to read: nothing the plan builds records cache tokens

**Place:** Task 8, Step 2 ("Read the recording before anything else: ... and the cache: `cache_read` tokens above zero across the match's steps") vs Task 1 ("`Usage.input_tokens`/`output_tokens` stay the wire's plain counts") vs Task 2 (the step dict grows only `cost_usd`) vs the current `match.steps_event` (writes `tokens: {input, output}` only).

**Problem:** The plan's data model drops the cache-token fields the Anthropic usage object carries (`cache_read_input_tokens`, `cache_creation_input_tokens`) at the adapter boundary: `Usage` keeps only plain input/output, the steps event records only those, and the only hosted-money datum added to the recording is `cost_usd`. No task adds cache counts to `Usage`, `StepResult`, the step dict or any event. A per-step cost cannot be decomposed back into a cache-read count.

**What goes wrong because of it:** The one check that would catch a silent cache invalidator — which design section 11 and north-star section 12 both warn makes the same match cost about four times as much — cannot be performed from the recording, on any of the real-money runs. The implementer would have to invent fields the plan never specified, changing the interfaces and recording shape of tasks 1 and 2 after they merged, which the plan's own rules (one task, one PR; behavior changes need a failing test) make awkward.

**Blocking or not:** Blocking. Either tasks 1 and 2 carry cache-read/write token counts for hosted calls into the steps event (a hosted-only field keeps local recordings byte-identical, as task 2 requires), or the Step 2 check must be restated in terms of data the plan actually records. This must be decided before task 8 spends money.

### 4. Task 2 names the wrong function for the step's `cost_usd` field

**Place:** Task 2, Interfaces, second bullet ("`_step` adds `"cost_usd"` to a step dict only when that step's usage carries a cost") and Files (agents.py `_Loop.call_model`, `_step`; match.py `play_match`).

**Problem:** `_step` in `agents.py` builds a `Step` dataclass; it never produces a dict. The step dict is serialized in `match.steps_event`, which the task lists under "Consumes" but not under "Modify". The recording-visible change belongs in `steps_event`.

**What goes wrong because of it:** An implementer following the Files list literally edits the wrong function and the `cost_usd` never reaches the recording; the failure surfaces later (task 8's cost-event reading, or a test that expects the field). The intent is clear enough that most implementers would recover, so this wastes time rather than derailing the milestone.

**Blocking or not:** Not blocking, but the Files and Interfaces lines should name `match.steps_event`.

### 5. Task 1 hardcodes the API version, prices and undated model IDs with no lookup step

**Place:** Task 1, Produces (`ANTHROPIC_VERSION = "2026-10-21"`, the `HOSTED_PRICES` figures) and the adapter's request build (`model` = the registry name).

**Problem:** `AGENTS.md` requires looking up current versions and documentation before using a library, and the project's own rules (north-star section 6: "Use current stable versions ... Look them up when choosing: do not rely on memory"; the standing LLM-apps rule to pin dated snapshot model IDs) apply to exactly these constants. The plan pins no lookup or verification step for the version header, the price table, or whether the API accepts the undated registry names as model IDs — and never says how a registry name maps to the model string sent on the wire (related to Finding 2).

**What goes wrong because of it:** A wrong version header or a rejected model string fails the first real hosted call in task 8 (cheap to discover, but it burns a validation slot); wrong prices silently mis-state every cost figure the cap enforces and the milestone file reports, and the north star requires those numbers to be real.

**Blocking or not:** Not blocking on its own — the values are checkable in one pass against Anthropic's current docs — but Task 1 should carry an explicit "verify version, prices and model IDs against current docs; pin the dated snapshot form if the API requires it" step, and the request-name mapping should be stated.

### 6. Task 7's grid does not say what a scripted break plays under

**Place:** Task 7, Produces ("The grid: for each break × breaker model × on-call model, in the plan's order, the match key from task 6") vs Task 6's `RunPlan.breaks` (an entry is a script name or `"free"`) and `match_key(break_label, breaker_model, oncall_model)`.

**Problem:** For a `"free"` entry the breaker model comes from the list; for a script name the breaker is the script (`SCRIPTED_BREAKER` in today's code), so the breaker-model dimension is meaningless — yet the plan says every break crosses every breaker model. It never says which breaker name enters `match_key` for a scripted entry, whether the grid skips the breaker dimension for scripts, or what `seen_fingerprints` seeds from (today's scripted recordings carry `requested_breaker_model: "scripted"`, not a model name).

**What goes wrong because of it:** Two implementers build different grids: different match counts, different reservation sums, different keys, and a resumed run could replay or skip matches differently depending on which reading was coded. The pilot's economics (north-star section 6: breaks split between breaker models) depend on this being right.

**Blocking or not:** Not blocking for the validation runs task 8 plays (those go through `cmd_match`, one match at a time), but it must be settled before `cmd_run` is used for anything multi-break, and one sentence in the plan would do it.

### 7. A budget-stopped match: the plan never says how it is marked, or how the commands learn it stopped

**Place:** Task 7, Produces ("A match stopped by budget ... pauses the run: a printed line saying so and exit 0 — the run resumes later from the same plan") and its Step 1 test ("a fake that reports the budget stop pauses with exit 0"); Task 5 ("`play_match`: when either side ends `stopped_by="budget"`, there is no verdict ... `cmd_match` prints `stopped by budget`").

**Problem:** Two gaps. First, the plan never says whether the budget-stopped match is marked `interrupted` before the run pauses; if it is marked `done`, a resumed run silently skips a match that never finished — its spend is committed and it has no verdict. Second, no mechanism is specified for `play_match` to tell `cmd_match`/`cmd_run` that a budget stop happened: `MatchResult` carries only `validation`, `verdict` and `recording_path`, and no task adds a field (task 5's own test says "a fake that reports the budget stop", which implies one exists).

**What goes wrong because of it:** Marking it done breaks the resume contract (north-star section 3: runs can be stopped, resumed and left alone); leaving the reporting channel unspecified means task 7's implementer invents one that task 5's tests did not pin, and the two tasks' tests can disagree.

**Blocking or not:** Not blocking — any careful implementer marks it `interrupted` and adds a field to `MatchResult` — but the plan should say both, in one line each, because the resume contract is a milestone requirement.

### 8. Two design requirements the plan cites are neither covered nor flagged as dropped

**Place:** The plan's Spec line (design sections 11-14) vs task 6 and the absence of any trace-id task; design section 13 ("one run ledger ... holding match status, resume point and the fingerprints played per model") and design section 11 ("every call traced with model id, prompt version, token counts, latency and the match's trace id").

**Problem:** The plan seeds fingerprints from the recordings directory instead of the run ledger (task 7) — a reasonable, arguably more robust choice — and no task adds trace ids; the recording file is the de facto trace. Neither deviation is noted, although the plan's own architecture line points at design sections 11-14 as where the decisions live.

**What goes wrong because of it:** A reader comparing plan to design finds two silent divergences and cannot tell whether they were decided or missed; milestone 5's results work will read the run ledgers expecting the design's description.

**Blocking or not:** Not blocking. One line in the plan ("fingerprints come from the run's recordings, not the ledger, because ...; the recording file serves as the trace") closes it.

### 9. Task 8 Step 4's command is missing the required `--on-call`

**Place:** Task 8, Step 4 (`timeout 7200 uv run pager-duel match --breaker-model claude-sonnet-5-5 --shop real --hosted --cap 400`).

**Problem:** `--on-call` is `required=True` in today's parser and no task makes it optional (task 4 only adds `--breaker-model` with a default). The command as written dies with an argparse usage error before any of the gated behavior is reached. The intended match is a hosted Sonnet breaker against the local on-call, so the command needs `--on-call qwen4-35b`.

**What goes wrong because of it:** The stretch attempt fails on invocation; the implementer fixes it in seconds, but the plan's documented commands are what the owner-issue and milestone write-ups copy from, and a command that cannot run undercuts the "exact command" rule for owner-facing issues.

**Blocking or not:** Not blocking — it fails loudly and the fix is obvious — but the command should be corrected in the plan.

## Summary

9 findings; 3 blocking (1: the task-2 gate change is certain to fail the policy gate and the plan schedules no way around it; 2: the price lookup is self-contradictory and would mis-state or abort real-money cost accounting; 3: the cache check task 8 relies on has no data in anything the plan records). The remaining 6 are naming, ambiguity and polish items that a careful implementer would recover from, but each is a one-line fix in the plan.

## Check

Checked every finding in `.superpowers/sdd/m3/plan-review.md` against the plan and the repo,
read-only on branch `docs/m3-plan` (HEAD 4abf252). Baseline re-run here:
`uv run pytest tests/gates/test_policy.py -q` → 16 passed; `uv run pytest tests/checks/test_recording_schema.py -q` → 17 passed;
`uv run python gates/run.py` → no_home_paths, recording_schema, strict_types, exit 0.

## Finding 1 — Task 2's gate change will fail CI's policy gate

Claim: modifying `gates/checks/recording_schema.py` in a PR is refused by `check_protected` without the `owner-gate-change` label, so task 2 cannot merge, and the plan's local chain does not catch it.

Verdict: CONFIRMED.

Evidence:

- `gates/policy.py` `check_protected` (lines 66–74): refuses any change with `status != "A"` matching `NEW_GATES = "gates/checks/**"` unless `OWNER_LABEL = "owner-gate-change"` is in the PR's labels.
- Ran the function directly against task 2's change (plan line 76: "Modify: `gates/checks/recording_schema.py`"):

```
$ uv run python -c "... m.check_protected([m.Change('M','gates/checks/recording_schema.py')], protected, set())"
M gates/checks/recording_schema.py, no label: ['gates/checks/recording_schema.py is a gate file: only the owner changes it. Open an issue instead']
M gates/checks/recording_schema.py, with label: []
```

- The behavior is pinned by a test: `tests/gates/test_policy.py` line 40, `("M", "gates/checks/no_prints.py", set[str](), True)`; `uv run pytest tests/gates/test_policy.py -q` → 16 passed.
- CI runs it on every PR from the base copy: `.github/workflows/ci.yml` lines 61–65 (`git show HEAD^1:gates/policy.py ... policy.py pr --base ... --number ...`), and the required `gate` job needs `checks` (ci.yml line 160: `needs: [changes, checks, site, cluster]`), so the refusal blocks the merge.
- `recording_schema.py` has never been modified since it was added: `git log --oneline --follow -- gates/checks/recording_schema.py` → single commit `d5bbe95` (#31, which added it).
- The plan's local chain does not run the PR check: `gates/run.py` runs only `gates/checks/*.py` (output above: three gates, no policy), and `.pre-commit-config.yaml` line 25 runs only `policy.py message` (commit-message mode).
- The label is the owner's: `gates/policy.py` problem text says "only the owner changes it. Open an issue instead"; north-star section 9 "What only the owner does" includes "loosens a gate".
- The plan treats it as conditional (plan line 85: "if CI's policy gate ever disagrees, that is an issue for the owner") and no task or ordering step schedules the owner issue or the stall.

## Finding 2 — Task 1's cost math contradicts itself

Claim: prices are keyed "exactly" by the two undated names, cost is computed "from the answered model's price", and the plan's own test uses the dated answered name `claude-opus-5-5-20260101` — the lookup fails and the plan's rule then raises `ModelCallError`; the plan never states the mapping.

Verdict: CONFIRMED.

Evidence (all plan text, `docs/plans/m3.md`):

- Line 53: `HOSTED_PRICES` "with exactly `claude-opus-5-5` ... and `claude-sonnet-5-5`"; "a model with no price entry is a programming error, raised as `ModelCallError`".
- Line 68 (Step 3): "the cost computed from the answered model's price".
- Line 66: the plan's own test body carries `model: "claude-opus-5-5-20260101"` as the answered name.
- Line 147 (task 5): `budget.commit(cost_usd, model=<answered>)`; line 147: "After a 2xx parse it commits the call's cost" — commit follows parse, so an error raised on the price lookup leaves the billed call uncommitted.
- `grep -i "dated|snapshot"` over the plan finds no mapping rule from the dated answered name to the undated price key anywhere in the file.
- Corroborating code: `models.py` `StepResult.model` docstring (lines 51–55) — "`model` is the name the server answered with" — and plan line 19: "Every recording holds the model name the server answered with".

## Finding 3 — Task 8's cache check has no data to read

Claim: nothing the plan builds records cache token counts, so task 8's "`cache_read` tokens above zero across the match's steps" check cannot be performed from a recording.

Verdict: CONFIRMED.

Evidence:

- Plan line 211 (task 8 Step 2): "and the cache: `cache_read` tokens above zero across the match's steps".
- Plan line 63 (task 1): "`Usage.input_tokens`/`output_tokens` stay the wire's plain counts" — the only new `Usage` field is `cost_usd` (line 54); the only new `StepResult` field is `stop_reason` (line 55). No task adds cache-count fields.
- Plan line 83 (task 2): the step dict grows only `"cost_usd"`; line 84: the cost event is `{"type": "cost", "usd": <sum>, "calls": <count>}` — an aggregate, not decomposable per step.
- Current code confirms the baseline: `models.py` `Usage` (lines 32–37) holds only `input_tokens`/`output_tokens`; `match.py` `steps_event` line 189 writes `"tokens": {"input": ..., "output": ...}` only.
- The plan's own price test (line 63) treats `cache_read_input_tokens` as a separate wire field from `input_tokens`, so cache reads cannot be inferred from what is recorded.
- The stakes are quoted correctly: `docs/design.md` lines 393–394 ("without it the same match costs about four times as much") and `docs/north-star.md` line 311 (same warning).
- `grep -i cach` over the plan: cache appears only in the request `cache_control` breakpoints (lines 61–62), the price constants (line 53) and the task-8 check (line 211) — never as recorded data.

## Finding 4 — Task 2 names the wrong function for the step's `cost_usd` field

Claim: `_step` in `agents.py` builds a `Step` dataclass, never a dict; the step dict is serialized in `match.steps_event`, which the plan lists under Consumes, not Modify.

Verdict: CONFIRMED.

Evidence:

- `src/pager_duel/agents.py` lines 128–137: `def _step(draft, prompt_sha256, outcomes) -> Step:` returns a `Step(...)` dataclass; no dict is built anywhere in the function.
- `src/pager_duel/match.py` lines 177–201: `steps_event` is the function that builds the step dict (`"tokens": {...}` at line 189); `play_match` calls it (lines 405, 450).
- Plan line 75 (Files): "Modify: `src/pager_duel/agents.py` (`_Loop.call_model`, `_step`), `src/pager_duel/match.py` (`play_match`)" — `steps_event` is not in the Modify list.
- Plan line 80 (Consumes): "match.steps_event" — listed as consumed.
- Plan line 83: "`_step` adds `"cost_usd"` to a step dict" — the named function produces no dict. (`Step` already carries `usage`, so `steps_event` could read `step.usage.cost_usd` without any change to `_step`.)

## Finding 5 — Task 1 hardcodes version, prices and model IDs with no lookup step

Claim: the plan pins `ANTHROPIC_VERSION`, the price table and undated model IDs with no step to verify them against current docs, and never states how a registry name maps to the wire model string.

Verdict: CONFIRMED.

Evidence:

- Plan line 52: `ANTHROPIC_VERSION = "2026-10-21"`, `HOSTED_MAX_TOKENS = 16000`; line 53: the exact `HOSTED_PRICES` figures; line 125: "Hosted sides build `HostedAnthropicAdapter(read_keys()[0], name)`" with `name` a registry name like `claude-opus-5-5`.
- Task 1's steps (plan lines 67–70) are: write tests, run, implement, run, gates and commit — no verification or doc-lookup step; `grep -i "look up|lookup|verify|dated|snapshot"` over the plan returns nothing in task 1.
- The rules the finding cites exist: `AGENTS.md` "Code and writing": "Look up current versions and documentation before using a library. Do not rely on memory."; `docs/north-star.md` section 6: "Use current stable versions and current practice for every tool. Look them up when choosing: do not rely on memory."
- The plan never states the registry-name → wire-model-string mapping (see also Finding 2). Whether the pinned values are correct is not checkable from the repo; the finding claims only the missing step, which the plan text confirms.

## Finding 6 — Task 7's grid does not say what a scripted break plays under

Claim: the plan says every break crosses every breaker model, but for a script-name entry the breaker is the script; the plan never says which breaker name enters `match_key`, whether the grid skips the breaker dimension for scripts, or what `seen_fingerprints` seeds from.

Verdict: CONFIRMED.

Evidence:

- Plan line 188: "The grid: for each break × breaker model × on-call model, in the plan's order, the match key from task 6."
- Plan line 169: `RunPlan.breaks: list[str]` where "an entry is a script name or `"free"`"; plan line 170: `match_key(break_label, breaker_model, oncall_model)`. No rule ties a script-name entry to a breaker-model value; `grep -i scripted` over the plan returns nothing.
- Today's code: `src/pager_duel/cli.py` line 57 `SCRIPTED_BREAKER = "scripted"` and line 364 `breaker_model=LOCAL_MODEL if free else SCRIPTED_BREAKER`; `match.py` line 364 records `requested_breaker_model: plan.breaker_model`, so scripted recordings carry `"scripted"`, and `match.seen_fingerprints` filters on that exact value (`match.py` line 128). Plan line 188 says fingerprints "seed from the run's own `recordings_dir` for that breaker model" without saying what "that breaker model" is for a script entry.

## Finding 7 — A budget-stopped match: marking and the reporting channel are unspecified

Claim: the plan never says whether a budget-stopped match is marked `interrupted` before the run pauses, and no task specifies how `play_match` tells `cmd_match`/`cmd_run` a budget stop happened (`MatchResult` carries only three fields).

Verdict: CONFIRMED.

Evidence:

- Marking: plan line 189 specifies `mark_interrupted` only for "a match that raises"; a budget stop pauses with exit 0 and no mark is named. Plan line 168 gives `RunLedger` `mark_done`/`mark_interrupted` only. `grep -n "interrupted"` over the plan shows no budget-stop marking rule. (Context: plan line 36, Review Focus 4, does require "a resumed run must replay it from scratch", which constrains the outcome but still never names the mark.)
- Channel: `src/pager_duel/match.py` lines 90–96: `MatchResult` holds exactly `validation`, `verdict`, `recording_path`. Plan line 150: `cmd_match` prints `stopped by budget` — no field or return channel is added by any task (`grep -n "MatchResult"` over the plan: no hits). Plan line 193: "a fake that reports the budget stop pauses with exit 0" — the test implies a channel the plan never defines.

## Finding 8 — Two cited design requirements are neither covered nor flagged as dropped

Claim: the plan seeds fingerprints from the recordings directory instead of the run ledger (design section 13) and adds no trace ids (design section 11), and neither divergence is noted although the plan's Spec line points at those sections.

Verdict: CONFIRMED.

Evidence:

- `docs/design.md` lines 465–466: "one run ledger, `.runs/<run-id>/state.db`, holding match status, resume point and the fingerprints played per model." Plan line 168's `RunLedger` holds status and `recording_of` only; plan line 188: "Fingerprints seed from the run's own `recordings_dir` ... plus the plan's `seen` files."
- `docs/design.md` lines 395–396: "every call traced with model id, prompt version, token counts, latency and the match's trace id." `grep -i trace` over `docs/plans/m3.md`: no hits — no task adds trace ids and none notes the recording file substitutes.
- Plan line 11: the Spec line cites "design.md sections 11 ... 13 ..."; no task or note flags either deviation (`grep -i "instead of the ledger|deviat"`: no hits).

## Finding 9 — Task 8 Step 4's command is missing the required `--on-call`

Claim: `--on-call` is `required=True` and no task makes it optional, so the Step 4 command dies with an argparse usage error.

Verdict: CONFIRMED.

Evidence:

- `src/pager_duel/cli.py` lines 523–525: `match_parser.add_argument("--on-call", dest="on_call", required=True, ...)`.
- Reproduced against the current parser:

```
$ uv run pager-duel match --shop real
pager-duel match: error: the following arguments are required: --on-call
```

- Plan line 213 (task 8 Step 4): `timeout 7200 uv run pager-duel match --breaker-model claude-sonnet-5-5 --shop real --hosted --cap 400` — no `--on-call`.
- Plan line 125 (task 4) changes only what `--on-call` accepts ("accepts any known name"); nothing removes `required=True`; plan line 191 (task 7) touches the parser only to add `run`.

## Summary

9 findings; 9 CONFIRMED, 0 REJECTED.

## Response

All nine findings were confirmed by the checker, with evidence; all nine are fixed
in d8d46d4. These are plan-document fixes — no product behavior changed — so no
test that failed before them is required by AGENTS.md.

1. **Task 2's gate change (blocking).** Fixed by removal: the plan no longer
   modifies `gates/checks/recording_schema.py`. The checker's reproduction is
   right — `gates/policy.py` refuses any modification of a merged gate file
   without the owner's label, which the builder cannot apply. Task 2 now records
   the per-call cost inside the existing `steps` event (hosted-only keys; a local
   match's recording stays byte-identical), with no new event type and no gate
   change. Design section 12's match-level `cost` event is deferred with the
   reason stated in the plan and in Out of scope: milestone 5's results work is
   where it would return, and only if the owner extends the gate.
2. **The pricing rule (blocking).** Fixed: the cost is priced from the requested
   registry name's entry; the request sends the registry name verbatim as the
   wire model string (the exact current IDs, never a date suffix); the answered
   name — which may carry a date — only rides `StepResult.model` for the
   recording; a requested model with no price entry raises at adapter
   construction, before any call can be billed. Task 1's dated-answered-name
   test now asserts the requested name's pricing, and task 5's ledger commit
   uses the requested name.
3. **The cache check had no data (blocking).** Fixed: `Usage` now carries
   `cache_read_input_tokens` and `cache_creation_input_tokens` (defaulted, the
   local adapter leaves them at zero), `steps_event` surfaces them as
   `tokens.cache_read`/`tokens.cache_creation` for hosted calls, and task 8's
   cache check reads them from the recording.
4. **The wrong function for the step cost.** Fixed: task 2 names
   `match.steps_event` — the only serializer of a step dict — and drops `_step`
   from its Files list.
5. **No lookup step for the pinned constants.** Fixed: task 1's Step 3 begins by
   verifying the version header, both price entries and the wire model IDs
   against Anthropic's current documentation, correcting any disagreement and
   saying so in the PR; the plan notes the values were pinned 2026-12-16 from
   the current docs.
6. **The grid's scripted-break ambiguity.** Fixed: a script-name entry plays
   once per on-call model and its `match_key` uses `scripted` — today's
   `SCRIPTED_BREAKER` value — as the breaker label; a `"free"` entry plays the
   full breaker × on-call grid; the fingerprint seeding names the per-label
   filter that lines up with `seen_fingerprints`.
7. **The budget stop's marking and channel.** Fixed: `MatchResult` grows
   `stopped_by_budget: bool = False` as a defaulted trailing field, `StoppedBy`
   grows `"budget"` (the steps event already records `stopped_by`, so the
   recording carries the marker without a new event type), and `cmd_run` marks a
   budget-stopped match `interrupted`, never `done`, so a resumed run replays it.
8. **The unflagged design divergences.** Fixed: the plan now states both — the
   run ledger holds status and resume, not fingerprints (the run seeds the repeat
   rule from its own recordings, the per-model source `seen_fingerprints` reads),
   and there is no separate trace id (every steps event carries model, prompt
   hash, tokens and latency; the recording file is the trace).
9. **The missing `--on-call`.** Fixed: task 8's stretch command now carries
   `--on-call qwen4-35b`.

Post-fix verification, run at d8d46d4: `uv run ruff format` left 101 files
unchanged, `uv run ruff check` clean, `uv run pyright` 0 errors,
`uv run pytest --ignore=tests/cluster -q` 331 passed / 8 skipped, and
`uv run python gates/run.py` exit 0.
