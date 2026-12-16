# Milestone 1 plan: the review loop

The milestone 1 implementation plan went through the loop in north-star.md
section 9: a fresh reviewer, a fresh checker, then the builder's response.
The plan was rewritten around the confirmed findings — it is now sixteen
tasks, not thirteen.

## Review

Findings, most severe first:

**1. BLOCKING — Task 11 puts the real-shop test where CI cannot run it; the milestone PR and every push to `main` go red.**
Task 11 says `tests/cluster/test_real_shop.py` is "labelled `cluster` and runs in the cluster CI job only." The CI cluster job (`.github/workflows/ci.yml`) runs plain `uv run pytest tests/cluster` — every file in the directory — with a 10-minute timeout, and it runs on every push to `main`. Three concrete failures follow: (a) the full OTel demo (shop alone ~8 GB per north star section 5, plus the monitoring stack) cannot install and go healthy inside 10 minutes on that runner, so the `gate` check fails and the milestone PR cannot merge; (b) the `cluster` pytest marker is not registered in `pyproject.toml`, which sets `--strict-markers`, so Task 11's own documented command `uv run pytest tests/cluster/test_real_shop.py -v -m cluster` errors out with "Unknown mark" before it runs; (c) even if registered, the marker excludes nothing from CI's unfiltered run, and the workflow file is protected (owner-only), so no task can fix the exclusion. No task addresses any of this.

**2. BLOCKING — No task implements the monitoring read path the referee and on-call depend on.**
Task 7's `make_server` consumes a `MonitoringReader` that no task produces; the on-call tools `metric_query/trace_query/log_query`, the referee's `REGRESSION_SURFACES` monitoring health (Task 5), and design section 10's "referee-started port-forward" to the monitoring stack are all unimplemented anywhere in the plan (Task 7 only tests them against a fake). What breaks: Task 13's real match needs working observability reads and monitoring-health regression checks against the real shop, but Task 13 is scoped to a run plus the milestone file — its implementer would have to write and test production code mid-milestone, or the tools fail during the match with no evidence anywhere.

**3. BLOCKING — Task 13 relies on a gate check that Task 12 does not specify.**
Task 13's Test line: "the gate from Task 12 checks the milestone's `Recording:` line resolves and recomputes." Task 12's gate spec checks only that every `recordings/*.jsonl` starts with a valid schema line and every `verdict` event recomputes — no milestone-file check. A Task 12 implementer (fresh subagent, no context) builds the smaller gate; Task 13 then reports milestone completion protected by a check that does not exist.

**4. Task 1's Event contract contradicts itself.**
The `type` key is "one of `match`, `health`, `break`, `step`, `checks`, `verdict`, `cost`" — but "the first line written is always `{"type": "schema", ...}`", and `schema` is not in the list, nor is it said who writes it. The two required tests then conflict: if `append_event` auto-writes the schema line, `test_events_round_trip` (append three, read back three equal dicts) gets four; if the caller writes it, "always first" is an unenforced convention. Also `step` (singular) deviates from the design section 12's `steps` event type with no note — a plan-vs-design naming mismatch that will surface when the website (milestone 4) and the gate consume it.

**5. Task 2's `cluster_status(name: str) -> str` has no kubeconfig parameter.**
Every other cluster function takes `kubeconfig: Path`. As specified, `cluster_status` queries the machine's default context — exactly what the plan's own global constraint, AGENTS.md ("every kubectl, helm and kind command names that file") and north star section 10 forbid.

**6. No home for the scripted break scripts.**
Task 9's CLI takes `--break <name>` and `MatchPlan` "holds the break script (a named list of `Change`s)", Task 12 adds a second scripted break (NetworkPolicy deny), and Task 13 needs a validating scripted break on the real shop — but no task defines where named scripts live, their file format, or how a name resolves to a list of `Change`s. Three separate PRs by context-free subagents will each invent their own, and the Task 12/13 scripts will not find Task 9's.

**7. The agent RBAC identity is created but never wired to anything.**
Task 2 creates the ServiceAccount/Role and tests it with SelfSubjectAccessReview, but no task states that the `client` passed into Task 7's `make_server` (wired in Task 9) authenticates as that identity. If Task 9 passes the program's own admin client — the path of least resistance — the design sections 6 and 18 guarantee ("cluster permissions enforce this, not prompts") is silently unmet, with every test still green.

**8. Task 5's fixtures drop one of the design's three named traps.**
Design section 8 requires the fixed test set to include "a service that kept old settings after a restore" (north star section 5: reset settings are not enough; restart is needed). The Task 5 fixture list covers late recovery and misreported claims but not that one, so "the referee judges correctly, including the traps" is weaker than the design promises.

**9. Tasks 2 and 3 have a circular, underspecified contract.**
Task 2 says routes and status codes are "exactly what Task 3's checks expect" — but Task 3 comes later and its ten checks are named nowhere. Task 3's integration step then depends on a stand-in env var that makes `/checkout` fail; Task 2's fault list only says "bad env var" generically and never names it. Sequential subagents can ship a stand-in and checks that do not line up.

**10. PR size: Task 9 (and likely Task 2) exceed one small PR.**
Task 9 bundles the match state machine, the CLI, unit tests and a cluster integration test — realistically 700+ lines, near the CI's hard 800 refusal. Task 2 bundles a stand-in app (Dockerfile, server, manifests), the kind lifecycle and RBAC with cluster tests, likely over the 400-line soft limit. The plan offers no split.

**11. Task 10's probe is "not code" but needs code that no task creates.**
Playing the breaker role with a real `LocalOpenAIAdapter` requires a runner: Task 9's CLI has no model-breaker flag (the breaker is scripted by design) and `play_match` runs the full sequence, so the probe is an ad-hoc script whose location, shape and recorded events are undefined — yet its recording is committed and later scanned by Task 12's gate. Minor related gaps: Task 13 has no branch for the on-call Qwen4 refusing (Task 10 handles only breaker refusal), and the Task 12 gate scans only `.jsonl` while AGENTS.md admits `.json` recordings.

**12. Task 11 claims a verification "2026-12-16" — tomorrow.**
Today is 2026-12-15. The claim itself checks out (chart 0.43.1 exists with app 3.2.0), but a committed plan citing a future verification date is false evidence and violates the repo's "never claim without running it" rule.

The reviewer also checked as sound: milestone-1 coverage overall (the `tests/cluster/` scripted match, the milestone file with `Recording:` and `Verdict:` lines, the early breaker-refusal probe with a `parked` M2 issue), the held-period arithmetic, the step/time limits, hosted models and keys correctly out of scope, and no shell/allowlist/cluster-naming contradiction.

## Check

A second fresh session tested each finding against the documents, the workflow
file, `pyproject.toml` and the machine. **Confirmed: 1–11. Rejected: 12.**

**1. CONFIRMED (all three legs).** The cluster job runs `uv run pytest tests/cluster` — the whole directory, no filter — with `timeout-minutes: 10`, under `needs.changes` where `touched()` returns true unconditionally for push events, so it runs on every push to `main` and on any PR touching non-docs files. A GitHub-hosted runner has 8 GB total; installing the full demo plus monitoring and confirming healthy inside 10 minutes is not credible, and the north star says "run the cluster check only when the table says so". `pyproject.toml` sets `--strict-markers` and defines no markers, so `-m cluster` fails with "Unknown mark". `gates/protected.txt` lists `.github/workflows/ci.yml`, so no builder task can add an exclusion there. And `gate` is the only required check — a failing cluster job blocks the milestone PR.

**2. CONFIRMED.** `MonitoringReader` appears only in Task 7's signature; no task mentions a port-forward for monitoring; no task builds the code that reads monitoring health for `REGRESSION_SURFACES`; Task 13's real match would have tools with no working reader behind them.

**3. CONFIRMED.** The two task texts do not match: Task 13 attributes a milestone-file check that Task 12 never specs.

**4. CONFIRMED.** `schema` is not in the type list, the writer of the first line is unstated, the two required tests conflict as written, and `step` deviates from design section 12's `steps`.

**5. CONFIRMED.** `cluster_status` is the only cluster function without a `kubeconfig` parameter, against the plan's own global constraint, AGENTS.md and north star section 10.

**6. CONFIRMED.** Three tasks consume break scripts; zero tasks produce them; no location, format or name-resolution rule exists anywhere in the plan.

**7. CONFIRMED.** Nothing states that the wired client authenticates as the agent ServiceAccount; Task 9 could pass the privileged client and every test stays green while design section 18's guarantee is silently unmet.

**8. CONFIRMED.** The fixture list drops the "kept old settings after a restore" trap the design and north star section 5 name.

**9. CONFIRMED.** The dependency runs in both directions with neither side pinned: Task 2's routes defer to unnamed later checks, and Task 3's fault depends on an unnamed env var.

**10. CONFIRMED (as a real tension; line counts are estimates).** Task 9's bundle is far over the plan's own 400-line constraint and plausibly near CI's 800 refusal; Task 2's bundle is likely over 400. The plan offers no split.

**11. CONFIRMED (all three legs).** The probe needs a runner no task creates; Task 13 has no on-call-refusal branch; the gate scans only `.jsonl` while AGENTS.md admits `.json`.

**12. REJECTED.** The machine's actual time: `date -u` → `Wed Dec 16 01:26:01 UTC 2026`; `date` → `Tue Dec 15 20:26:01 EST 2026`. The plan commit `db9ee93` carries `2026-12-15T20:24:25-05:00`, which is `2026-12-16T01:24:25Z` — and every recent commit on `main` carries `2026-12-16T...Z` committer dates even though the docs they contain are dated 2026-12-15. The repo's committed dating convention is UTC, and 2026-12-16 is the current — not a future — UTC date. The reviewer read the local date and called the UTC date false. The claim stands; the plan now says "2026-12-16 UTC" so no reader has to guess.

## Response

Findings 1–11 are fixed; the plan was rewritten around them (sixteen tasks,
not thirteen). Finding 12 is rejected with the checker's evidence, and the
date line now names its timezone so the question cannot recur.
These are document-level fixes: there is no code yet, so no test could have
failed before them. The evidence for finding 1 is the workflow file and
`pyproject.toml` themselves, quoted by the checker.

**1. (blocking) Fixed — real-shop tests moved out of CI's path.**
Tasks 13 and 14 (the new monitoring task) put their tests in `tests/real/`,
a directory CI never runs; CI's cluster job keeps the fast stand-in match.
The unregistered `cluster` marker is gone — no `-m` anywhere. A global
constraint now states why: CI runs all of `tests/cluster/` in 10 minutes on
every push to `main`, and `ci.yml` is protected.

**2. (blocking) Fixed — the monitoring read path is its own task.**
New Task 14 implements `MonitoringReaderImpl` (design section 10's
referee-started port-forwards, fixed endpoint list, v3 trace API only,
`health()` for `REGRESSION_SURFACES`, refusals before any network call),
tested against the real installed stack in `tests/real/`. Task 8 defines the
protocol; Task 10 takes regressions as an injected callable because the
referee does no I/O and the reader arrives later; Task 14 wires the reader
into `pager-duel match`.

**3. (blocking) Fixed — the gate's spec now covers the milestone file.**
Task 15's gate checks every recording's schema line, recomputes every
`verdict` event, and requires every `docs/milestones/*.md` `Recording:` line
to resolve to a non-empty recording that contains a verdict — with a test
per leg. Task 16's Test line now points at a check that exists.

**4. Fixed — the Event contract is consistent.**
`schema` is in the type list; `append_event` writes the schema line itself
when it creates the file, and `test_schema_line_is_written_once` pins it;
the round-trip test expects four lines; the event type is `steps`, matching
design section 12.

**5. Fixed — `cluster_status(name, kubeconfig)`.** Every cluster function
takes the kubeconfig, and the global constraint repeats that nothing reads
the machine's default context.

**6. Fixed — break scripts have a home and a format.**
Task 10 defines `breaks/<name>.json` as a JSON array of serialized `Change`s
with `load_break(name, directory)`, ships the first script
(`breaks/standin-wrong-port.json`, class `misrouted-port`), and Task 15 adds
the NetworkPolicy script (class `network-deny`). Task 16's real-shop script
follows the same format.

**7. Fixed — the agent identity is wired, with a test that fails on regression.**
Task 10 pins two clients: an admin client for referee work and an agent
client authenticated as `pager-duel-agent` via `kubectl create token`
(argument array); only the agent client reaches `make_server`.
`test_mcp_client_authenticates_as_agent` runs a SelfSubjectAccessReview
through the wired client — it passes for the agent identity and fails for the
admin client, so the wiring cannot silently regress.

**8. Fixed — the third trap is a fixture.**
Task 6's fixture list now includes the restored-but-not-restarted fix: the
service kept the old settings, the checks still fail, and the verdict is a
loss. All three design-named traps are covered.

**9. Fixed — one source of truth, pinned in the first task.**
Task 2 creates `shop/standin/checks.json` — the ten checks as data, names
pinned (`home`, `catalog-api`, `product-detail`, `product-detail-second`,
`add-to-cart`, `view-cart`, `cart-persistence`, `checkout`, `checkout-again`,
`health`) — and the stand-in app implements exactly those routes. The fault
contract is pinned too: `STANDIN_FAIL_CHECKOUT=true` fails exactly `checkout`
and `checkout-again`. Tasks 4, 10 and 13 all read that file; nothing defers
to an unnamed later decision.

**10. Fixed — the oversized tasks are split.**
Old Task 2 became Task 2 (check data + stand-in app, Docker-only tests) and
Task 3 (cluster lifecycle + RBAC). Old Task 9 became Task 10 (state machine +
break scripts, unit tests) and Task 11 (CLI + the cluster scripted match).
Sixteen tasks, each one small pull request.

**11. Fixed — the probe has a command, the refusal has a branch, the gate scans both formats.**
Task 11's CLI gains `probe-breaker --model --steps --out` (stand-in cluster,
breaker agent, agent client, empty fingerprints, records every step, no
verdict event — a probe is not a judged match); Task 12 runs that command.
Task 16 gains the on-call-refusal branch: the refusal is recorded as the
result, the milestone file says so plainly, and an issue opens. Task 15's
gate scans `recordings/**/*.jsonl` and `recordings/**/*.json` (a `.json`
recording is a JSON array of events starting with the schema event).

**12. (rejected) No action beyond clarity.** The date was correct in UTC —
the repo's committed convention — and now reads "2026-12-16 UTC".

After the rewrite the gates pass (`uv run python gates/run.py`, exit 0) and
the fast suite passes (`uv run pytest --ignore=tests/cluster -q`: 125
passed). The plan is 16 tasks; every task's `Consumes`/`Produces` names the
interfaces of the tasks it depends on, and the review-focus list maps each
spec silence to the task whose tests pin it.