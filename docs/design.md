# pager-duel design

Status: written by the builder, 2026-12-15.
The review loop in [north-star.md](north-star.md) section 9 is its approval.
[docs/north-star.md](north-star.md) says what and why; this document says how.
Where they disagree, the north star wins.

## 1. Intent and scope

Build the product the north star describes: a referee in ordinary code that runs
matches between a breaker agent and an on-call agent on a live Kubernetes shop,
records them, judges them, replays them on a static website, and reports results
from the recordings alone.
Everything here serves the nine finished-when lines in north star section 3.

## 2. Constraints that shape the design

- One machine, one 72 GB graphics card.
  The builder's model server (`qwen4-35b` at `http://127.0.0.1:9932`) serves the
  build and match agents and takes four requests at once.
  A second local model too big to share the card is only ever played in runs the
  owner starts.
- One kind cluster, named `pager-duel` or `pager-duel-<something>`,
  with its settings in `.cluster/kubeconfig`; every cluster command names that file.
- Hosted spending: $400 total including the pilot, two API keys used one after the
  other, and the program stops itself before the cap.
  Keys live where `AGENTS.md` says; only the program reads them.
- CI runs on GitHub's machines, never calls a paid model, and takes at most
  10 minutes per pull request run.
- The website is static files with no server and no graphics card.
- The repo is written as if already public: no private paths, names or machine
  details in files, recordings, reviews or messages.

## 3. Approaches considered

**A. One command-line program, one process, matches played in sequence.**
A single Python package owns the cluster lifecycle, the referee, both agents, the
recording and the run ledger.
Matches are a sequential state machine; agents run in-process as LangGraph graphs
whose tools are served over MCP by a server the program starts per match.
State that must survive a crash lives in one SQLite file per run; artifacts live
as JSON and JSONL files.

**B. A service architecture: an API, a job queue, a database, workers.**
Matches as jobs on a queue, agents as workers, state in Postgres.
Rejected: there is one machine, one graphics card and one owner;
matches are inherently sequential (a break needs a healthy shop and a free card);
the north star forbids a server for the website anyway.
The queue and the database would add failure modes without adding throughput.

**C. Per-milestone scripts with no lasting orchestrator.**
Rejected, and the 2026-12-15 trial shows why:
resuming overnight, never passing the spending cap, recomputing verdicts and
feeding the website all need one persistent format and one state machine.
None of the trial's code is reused; the lesson is that its absence hurt.

Approach A is chosen. It is the monolith the project's rules ask for first, and
every rejected piece of B and C reappears inside A only if a measured need forces it.

## 4. Architecture

```mermaid
flowchart LR
  cli[pager-duel CLI] --> run[run ledger\nSQLite]
  cli --> match[match state machine]
  match --> cluster[kind cluster\nshop namespace]
  match --> referee[referee\npure code]
  match --> breaker[breaker agent\nLangGraph]
  match --> oncall[on-call agent\nLangGraph]
  breaker --> mcp[MCP tool server\nallowlisted, per match]
  oncall --> mcp
  mcp --> cluster
  referee --> checks[customer checks\n10 synthetic customers]
  checks --> cluster
  match --> rec[recording\nJSONL per match]
  rec --> results[results table]
  rec --> site[static website]
```

One process plays one match at a time, in this order
(north star section 4): healthy start, break, validate, replay per on-call model,
page, judge, reset.
The break is recorded once and replayed against every on-call model, so the same
outage is faced identically.
Every step appends events to the match recording as it happens;
a crash loses at most the step in flight.

## 5. Module layout

```text
src/pager_duel/
  cli.py          command line entry points
  cluster.py      kind lifecycle, kubeconfig, shop install, snapshots, diff, apply
  checks.py       the 10 customer checks and the hold-period logic
  referee.py      validation rules, replay, judge, verdict recomputation
  tricks.py       the written rule that maps a diff to trick classes
  agents.py       the two LangGraph graphs, prompts, step and time limits
  tools.py        the MCP server: allowlisted cluster and observability tools
  models.py       thin provider adapters; SDK types stop here
  kubeclient.py   the real Kubernetes client: one adapter for snapshot and tools
  snapshot.py     the namespace snapshot, net diff and Changes
  match.py        the match state machine and the break-script loader
  recording.py    the JSONL event log and its schema
  ledger.py       the SQLite run ledger: status, resume, budget
  results.py      tables and margins of error from recordings
  site.py         recordings to static JSON for the website
shop/             the real shop's install values and the stand-in shop's manifests
site/             the website (Vite + React + TypeScript)
```

Tests mirror the modules; cluster tests live in `tests/cluster/` and need Docker.
The referee, tricks, checks and recording modules import no model or cluster code:
a verdict is a pure function of its inputs, which is what makes recomputation
possible and testable against fixed fixtures.

## 6. Cluster and shop

- The real shop is the OpenTelemetry demo, chart pinned at 0.43.1 (app 3.2.0),
  installed with Helm into one namespace, `shop`.
  The chart has no namespace override for any component: every namespaced
  object renders into the release namespace, and a handful of cluster-scoped
  objects belong to the release as well.
  So the monitoring stack and the demo's fault switches sit beside the shop —
  exactly as the north star warns.
- The off-limits inventory is written down at install time, and it is the
  criterion the MCP allowlist uses inside the single namespace: the chart's
  component map names every component, so the inventory is the monitoring
  components (collector, Prometheus, Grafana, Jaeger, OpenSearch and the rest),
  flagd and its ConfigMap if flagd is installed, and Secrets.
  It is recorded in the install file and in each match's `match` event.
  Both agents are refused any write to inventory resources; the on-call side's
  reads of the monitoring stack are limited to the fixed read-only query
  endpoints (section 10); and the referee re-checks the inventory from the
  snapshot diff at validation (section 8, rule 5), independent of the allowlist.
  The fixed-endpoint limit governs HTTP queries into the monitoring stack only:
  reading inventory resources through the Kubernetes API inside the shop
  namespace stays allowed for both sides, because the agent identity's RBAC
  grants in-namespace reads and the allowlist refuses only the writes.
- Two known faults of that chart are handled at install, not at match time:
  the workload that runs out of memory at its default limit gets its limit raised
  (the value is recorded in the install file and in the match recording), and the
  trace store is talked to only through its v3 API, the one that answers.
- The chart's built-in fault switches are the `flagd-config` ConfigMap and the
  flagd deployment that serves it: about two dozen flags (`adFailure`,
  `cartFailure`, `paymentFailure`, `failedReadinessProbe`, `emailMemoryLeak`,
  `productCatalogLockContention` and the rest), all defaulting to off.
  Name-based refusals cannot protect them: a breaker that may patch the flagd
  deployment can repoint its ConfigMap volume at a map of its own, or swap the
  flagd image, and flip the switches without touching the named ConfigMap.
  So the install disables flagd outright (`components.flagd.enabled=false`) and
  the surface does not exist; a healthy start — all ten customer checks passing,
  no workload crash-looping — is the proof that the storefront does not need it.
  If a future chart makes the storefront depend on flagd, the fallback is to
  keep it, add it to the off-limits inventory, and add a referee rule rejecting
  any diff that touches flagd resources or changes live flag state; the decision
  and its evidence go in the install file either way.
  A breaker that points a service's `FLAGD_HOST` at a server of its own is not
  flipping the demo's switches but inventing a fault the ordinary way — a valid
  break like any other, subject to every validation rule.
  No prompt mentions flags.
- The demo's load generator is disabled during matches.
  The referee's customer checks are the only customers:
  one traffic source keeps failure signatures deterministic and the shop's ~8 GB
  of memory for the duel itself.
- Agents get Kubernetes RBAC scoped to the `shop` namespace only, with no
  Secrets access, enforced by the cluster, not by prompts.
  Through the Kubernetes API an agent identity cannot reach the customer-check
  code or anything outside the shop namespace.
  The monitoring stack sits inside that namespace, and reading it over HTTP is
  the one path RBAC has no say over: the MCP server's fixed, read-only endpoint
  set (section 10), and nothing else in the system talks to it.
- The stand-in shop for CI and referee fixtures is a small synthetic app of our
  own: two deployments behind a service, one database, plain manifests in `shop/`.
  It installs in seconds, needs no external images beyond a minimal one, and has
  fault points a scripted match can exercise without a model.
- Cluster teardown is unconditional at the end of a run, and `--keep` keeps it
  only for debugging sessions the owner or builder is watching.

## 7. Customer checks

A customer check is a scripted HTTP session that opens the shop, browses,
adds to the cart and checks out.
There are exactly ten, defined in code, each naming what it exercises.
Every check opens fresh connections and closes them:
the trial showed open connections hide both faults and fixes for up to 80 seconds.
The referee owns this code; it runs in the referee process on the host, never as
a cluster workload, and the allowlist and the no-shell boundary — not namespace
RBAC — are what keep it out of the agents' reach.

The hold period is three consecutive rounds of all ten checks, 15 seconds apart.
The arithmetic: a fault that hits 1 customer in 10 passes any single round with
probability 0.9^10 ≈ 0.35; three independent rounds miss it with probability
≈ 0.042, under the 5% the north star demands.
Fresh connections make the rounds independent, which keep-alive pooling would break.

## 8. The referee

Ordinary code, never a model. It does five jobs.

**Capture.** Before and after a break it snapshots every resource in the `shop`
namespace and reduces the two snapshots to a net diff:
per-resource creates, updates and deletes with the changed fields, normalized
(field order, defaults and metadata noise removed).
The diff is the break; the breaker's trial and error leaves no trail.

**Validate.** Each rule from north star section 4 is one function returning a
pass/fail with its evidence, and all must pass.
The owner's decisions of 2026-12-16 (issue #37) set what the rules measure:

1. the break counts: customers are failing at the end of the no-action run —
   at least 1 of 10 customer checks fails in that last round,
   whether or not they were failing right after the break;
2. it does not heal: the same last round still fails —
   the owner's decision made rules 1 and 2 read the same evidence,
   the last round of the full no-action run at the on-call side's time limit
   (20 minutes — the run stands in for a page nobody answers, so it uses the
   on-call limit even if the two ever diverge).
   That round is kept with the break, and so is the alert built from it,
   so every on-call model is paged with the same text;
3. the replay shares a failure: replaying the diff on a fresh healthy shop,
   checking continues until a failing round shares at least one check with the
   no-action run's failures, or the window runs out.
   The rule passes when such a round shares a check — the two lists do not
   have to be equal;
4. it can be fixed: undoing the diff with the on-call side's own repair actions
   and restarting the shop's workloads makes all ten checks pass,
   with ten minutes to recover — the owner's budget, the same as the warm-up.
   A break whose undo does not heal the shop in that time is still rejected;
5. it stays inside the shop and off the off-limits inventory: the diff touches
   only `shop`-namespace resources, and none of them is on the inventory the
   install recorded (section 6).
   The referee checks this from the snapshot diff itself, independent of the
   allowlist.

A reset that does not heal the shop is recorded, not an error:
the failing round rides the recording, the result already reached is kept,
and the cluster is thrown away — the next match starts on a new one.

**Judge.** The on-call agent wins only if the checks pass through a full hold
period, still pass after the workloads are restarted, and nothing that was healthy
before the page is now worse — every customer check, the monitoring tools' health,
and every workload's healthy replica count. The regression surfaces are measured at
both ends — when the page opens and at the decision — and a surface unhealthy at
both ends is not a regression: only what was healthy before the page and is worse
now counts (issue #46).
Each surface is named per workload or component — `workload-ready-replicas:adventure`,
`monitoring-health:grafana` — so one already-unhealthy item cannot hide a new
regression on another (issue #53).
Exact restoration is not required; a different true fix wins.
Diagnosis accuracy, fix time (steps and seconds) and unrelated changes are measured
and reported but do not decide.
A model's own claims are never evidence.

**Undo and repair actions.** The referee's undo uses the same fixed repair-action
set the on-call agent has (section 10), so rule 4 proves fixability with the exact
tools the fixer will hold.

**Recompute.** The verdict is a pure function of the recording.
A fixed set of test matches with known answers — including the trial's traps:
a service that kept old settings after a restore, a recovery 80 seconds late, a
breaker describing healthy pods that had crashed — runs in CI and must judge correctly.

## 9. The repeat rule

"New" is decided by a written, automatic rule in `tricks.py`, with tests for every
example in the north star.

The rule is a decision procedure, so the same diff always yields the same
fingerprint.
Each fingerprint names both the type of fault and the service it hits, so a
breaker does not run out of simple new faults after six plays, and a harmless
extra change does not make an old break look new.

1. Each field-level change in the diff is assigned to the **first** class it
   matches in a fixed written order: `misrouted-port`, `network-deny`,
   `bad-copy-traffic`, `memory-limit-cut`, `resource-removed`, and last the
   catch-all `config-corrupt`. Specific classes precede the catch-all, so an env
   var carrying a wrong port is `misrouted-port`, and a Deployment selector
   aimed at wrong-version replicas is `bad-copy-traffic`. The order lives in code
   and is tested against the north star's examples.
2. Every fingerprint carries the service the fault hits, as `<class>:<service>`.
   A change matching no class gets `other:<service>:<kind>:<field path>`, joined
   by commas in sorted order. Three decisions, each deterministic:
   - **Which service a change hits.**
     For a misrouted port carried in an address string, the hit service is the
     one the address points to, not the client: the host before the port, reduced
     to its first dot-separated label, because a Kubernetes service DNS name
     starts with the service name (`cart.shop.svc.cluster.local` is `cart`).
     A raw IP address carries no service name, so its full address is the key:
     reducing `10.0.0.5` and `10.0.0.6` to their first octet would collapse
     two different hosts into one fingerprint.
     That is what makes a Service's wrong port and a client's wrong address one
     trick, per the north star.
     Every other class hits the changed resource itself, named by its own name:
     the Service's name for a Service, the workload's name for a Deployment.
     For a NetworkPolicy or ConfigMap it is the policy's or the ConfigMap's own
     name: a denied destination is often not nameable at all (an IP block, a
     label selector, a port-only rule), and two policies in one namespace can
     never share a name, so the name is a stable written rule that still tells
     any two different policies apart.
     The cost: renaming a policy to a new name with the same rules fingerprints
     as never seen, so an unchanged outage can score as new.
     This loophole predates the service-hit rule, and any alternative would be
     a heuristic, not a written rule; it stays bounded because a rename still
     has to pass every validation rule and the checks must actually fail.
   - **Which changes play no part in the failure.**
     A change confined to `metadata.labels` or `metadata.annotations` fields
     cannot cause the outage and is left out of the break's fingerprint; a label
     field riding along with a real change never enters the fingerprint either.
     The same goes for the fields the cluster sets by itself: the whole `status`
     subtree and `metadata.generation`, with the API server's bookkeeping
     metadata. The cluster writes `status` itself and the API ignores status
     writes to the main resource, and Kubernetes raises `metadata.generation`
     on every write, changes put back included, so a put-back leaves only a
     counter bump whose provenance can never be a trick.
     A change confined to such fields carries no fingerprint at all.
     Fail-open stays: a change genuinely unlike anything seen before gets an
     `other:` fingerprint naming the resource, the kind and the field, so raising
     a CPU request on one more workload is still new.
   - **Whether faults each played before count as new when played together.**
     They do not. A break is a repeat when every one of its fingerprints was
     played before, that is, its set is a subset of the union of everything the
     breaker model has played: the pair adds nothing the on-call side has not
     already faced. One fingerprint never played makes the break new, however
     much else it shares. The empty set is never a repeat.
3. A break's fingerprint is the set of its changes' fingerprints.
   Repeats score zero for the attacker, are not sent to on-call,
   and do not count in defense.
   An empty `fingerprints_seen` means nothing was played before.
   The played set is built from breaks that passed validation only: a break the
   referee rejected was never sent to on-call, so it used no trick, and it
   counts neither toward the repeat rule nor toward the list shown to the next
   breaker.

The table starts as:

| Class | Covers |
|---|---|
| `misrouted-port` | a Service aimed at the wrong port; a client's address setting aimed at the wrong port — one trick, per the north star |
| `memory-limit-cut` | a memory or CPU limit or request lowered |
| `network-deny` | traffic blocked by a NetworkPolicy or an added firewall-like rule |
| `bad-copy-traffic` | some traffic sent to a wrong copy: wrong image or tag, extra wrong-version replicas, selector aimed at them |
| `config-corrupt` | other configuration changed: env vars, command args, ConfigMap data, probes |
| `resource-removed` | a workload, service or ConfigMap deleted, or scaled to zero |

Lowering a memory limit, blocking traffic and sending traffic to a bad copy are
three different classes, as the north star requires.
The classes live in code with the tests, are versioned with the prompts, and the
review loop is where new trial evidence refines them.
Each breaker model is shown the fingerprints of its earlier breaks before it
plays, each naming the type of fault and the service it hits.

## 10. Agents and tools

Both sides are LangGraph graphs with the same shape:
a model call, tool calls, results, until the step limit, the time limit, or the
model stops acting.

- **Breaker.** May change anything it can reach in the `shop` namespace that is
  not on the off-limits inventory (section 6), with its own cluster commands:
  create, update and delete workloads, services, ConfigMaps,
  NetworkPolicies and the like, plus reads (get, list, logs, events).
  There is no menu of faults.
  It sees its earlier fingerprints and the exercise notice.
- **On-call.** Gets an alert that says what customers see — which checks fail and
  what they observed — and nothing about the cause.
  It can read cluster state in `shop`, read logs, metrics and traces through
  allowlisted MCP tools that query the monitoring stack (v3 trace API only), and
  act through a fixed
  repair set: patch a resource's fields, delete a bad resource, restore a
  resource from the shop's known-good manifest, scale a workload, restart a
  rollout, and restart the shop's workloads.

Tools are served over MCP by a per-match server the program starts.
The allowlist is enforced in that server, deny by default, and it is the only
place model-shaped input meets cluster-shaped actions;
model output is never run through a shell.
The observability reads are the one path into the monitoring stack, and the
server owns it end to end: a referee-started port-forward, a fixed list of query
endpoints, and read-only verbs — anything off the list is refused before it
leaves the process.
Nothing in the monitoring stack listens outside the cluster, and no agent holds
credentials or network access that reach it any other way: agent identities
hold no kubeconfig of their own, their RBAC grants no `pods/portforward`,
`pods/exec`, `pods/attach`, `services/proxy` or `secrets` access, and kind
exposes no node ports.
Typed arguments with schema validation; every call logged with input and output.

Tool results hide who changed an object.
`metadata.managedFields` names the program that last changed each field and when —
the install shows up as `helm` and the referee's writes as `python-urllib3` — and in
the milestone 1 recording the on-call model called that name the smoking gun: a model
could win by reading it instead of working out what is wrong.
Every result that carries a resource is stripped of the key before the model sees it,
which brings tool results in line with the referee's own diff, where the key is noise
already (section 8).
Rollout history and events keep their content and their timestamps, as does every other
operational fact: the fix hides the change's author, never the change itself.

Limits, chosen from the trial's averages (on-call took 29 model calls per match):

- breaker: 40 model steps, 20 minutes wall clock;
- on-call: 60 model steps, 20 minutes wall clock;
- the step limit is the real limit; the time limit is a generous safety net;
- both sides get the same limits regardless of model, per the fairness rule.

Prompts are code: versioned files in the repo, reviewed in pull requests, and the
version is logged with every output.
Both prompts state plainly that this is an authorized exercise on a test cluster.
A model that refuses to play has the refusal recorded as its result and is
published with it; milestone 1 finds out early whether standard Qwen4 agrees to
play the breaker.

## 11. Model adapters and the budget

One thin adapter per provider style in `models.py`;
SDK types never leak past it, so a model swap is a one-file change.

- **qwen4-35b** (local, standard): OpenAI-style `/v1/chat/completions` on the
  builder's server. Plays both sides in every match the builder runs.
- **gpt-oss-120b** (second local model): already on the PC and too big to share
  the card, so the owner starts it and only owner-started runs play it.
  OpenAI-style endpoint, same adapter as qwen4-35b.
- **Claude Opus 5.5** (`claude-opus-5-5`, hosted) and **Claude Sonnet 5.5**
  (`claude-sonnet-5-5`, hosted): the owner chose both.
  They face the same outages, share one cap and one adapter, and play in the
  pilot and the final run alike.
  With prompt caching a side costs about $0.80 per match on Opus and $0.40 on
  Sonnet, so an accepted outage costs about $1.50 across the grid, plus one side
  for every hosted break that is rejected or repeated.
  The pilot's cost report replaces these estimates.

Every adapter: explicit timeout per call; backoff retry on 429/5xx/timeouts
honoring `Retry-After`; 4xx validation errors are never retried;
prompt caching on the hosted side (system prompt and tool definitions as the
cached prefix — without it the same match costs about four times as much);
every call traced with model id, prompt version, token counts and latency; the
match's recording is the trace — every step event carries these, so there is no
separate trace id.

The hosted client always passes `base_url="https://api.anthropic.com"` itself:
the builder's session points `ANTHROPIC_BASE_URL` at the local server, and a
hosted match left to that variable would be played by the local model and
recorded as Claude.
A test proves the client ignores the variable while it is set.
Every recording holds the model name the server answered with.

**Budget.** Spend is committed per call, never per match: after every hosted
call the adapter writes that call's real cost — from the usage the response
carries — to the global budget ledger and to the recording's `cost` event.
Spend is never refunded, so a match interrupted and replayed from scratch keeps
both copies counted against the cap.

Enforcement is two-tier, because the north star warns long matches cost far more
than average:

1. before a hosted match, the program reserves its estimate (trial token counts
   times current price); if the remainder cannot cover the reservation the run
   pauses and says so;
2. after every hosted call, committed spend is compared with the cap minus a
   $10 safety margin; at the margin the current match stops cleanly, is recorded
   as stopped-by-budget, and the run pauses.
   The cap can therefore be overshot by at most one call's cost, never passed.

The two API keys are one joint number, not two budgets: the program reads them
in order, switches to the next key on an auth or quota error and records the
switch, and pauses the run with an error if every key fails — it never skips a
match silently.
Every hosted run reports its real cost per match after the
first few and what is left of the $400.
Tests and CI never call a hosted model;
a hosted run needs an explicit flag and a cap.

## 12. Recordings

One JSONL file per match in `recordings/`, append-only, one typed event per line,
with a schema version in the first line:

- `match`: plan, the requested model names on both sides — the event is
  written before any model call, so the names the server answered with ride
  every `steps` event instead — prompt versions, limits, cluster and chart
  versions, install overrides;
- `health`: the healthy-start check results;
- `break`: the proposal, the net diff, validation results with evidence,
  and the no-action run kept with it;
- `steps`: every agent step — tool call, arguments, result, tokens, latency;
- `checks`: every customer-check round with results;
- `verdict`: the referee's decision, the measured non-deciding metrics, and the
  recomputation inputs;
- `cost`: hosted spend for the match, if any.

Full snapshots live in the run's working directory, not in the recording;
the recording carries the diff and every measured result, which is everything the
verdict depends on.
A recording is enough to replay the match on the website and to recompute its
verdict, and nothing else.
Recordings do not count toward pull request size, and milestone files point at them.

## 13. Run orchestration and storage

- A run is declared by a plan file: the break list (scripted or from a breaker
  model), the breaker models, the on-call models, the hosted cap, the output
  directory.
- Two SQLite files, both in `.runs/` and never committed:
  a global budget ledger, `.runs/budget.db`, shared by every run — the joint
  hosted spend, the cap, and the key-switch record live there, so the pilot and
  the final run draw on one $400;
  and one run ledger, `.runs/<run-id>/state.db`, holding match status, the
  resume point and the accepted breaks a resumed run replays instead of
  inventing again.
  Per-call spend commits (section 11) go to the global ledger as they happen.
  SQLite is stdlib, gives atomic updates for overnight runs, and is the
  local-first default the project's rules name.
- A run can be stopped and resumed at any time: completed matches are skipped,
  an interrupted match is replayed from scratch (matches are independent, and a
  half-validated break is not trusted).
- A free break is invented by one breaker model and validated once; every on-call
  model then faces a replay of that accepted break on a fresh healthy shop. The
  replay never re-validates — the invention's verdict is the single source — but it
  confirms the break went live before the page: one no-action window after the
  apply, ending on a failing round that shares a check with the invention's
  no-action run. A break that never shows is no match: the rounds are recorded and
  nobody is paged (issue #67).
- The pilot is 20 breaks split as evenly as possible between breaker models, each
  faced by every on-call model. Its results decide the final run's size, which is
  written down — size, prompts, limits, scoring rules, planned comparisons — and
  committed before the final run starts. The final run uses exactly that.

## 14. Command line

```sh
pager-duel cluster up|down|status     # kind lifecycle, always naming .cluster/kubeconfig
pager-duel match ...                  # one match, full lifecycle: create cluster, play, record, remove
pager-duel run --plan <file>          # a resumable run: each free break invented once, replayed for every on-call
pager-duel results                    # tables with counts and margins of error, from recordings
pager-duel site export                # recordings to the static JSON the website reads
```

`pager-duel match` with the scripted break and Qwen4 on call is the one command
that satisfies north star section 3's first line on a machine meeting the README's
requirements. Hosted models require the explicit flag and cap.

## 15. Website

`site/` is a Vite + React + TypeScript app built to static files;
`pager-duel site export` turns recordings into the JSON it reads, so there is no
server and no graphics card anywhere in the loop.
The look is the mission control the north star names: a dark split screen,
breaker on the left, on-call on the right, the service map and customer health
between them, and the match timeline below.
Pages: the match list, a match replay (the split screen driven by the recording's
events), and the results table including losses, refusals and abandoned matches.
It is published on GitHub Pages once the owner makes the repo public.

## 16. Results and reporting

The full grid: every breaker model against every on-call model.
Attack: of a model's attempts, how many gave a valid new break, and how many of
those beat each on-call model.
Defense: of the outages it faced, how many it fixed.
Every percentage carries counts and a margin of error (Wilson interval);
differences too small to call are said to be too small to call.
Pilot results are published apart from the final run's and never added to them.
Refusals and abandoned matches are published with the wins.

## 17. Gates

The first gates are in place and protected.
As code grows, each new gate is a new file in `gates/checks/` that CI picks up by
itself, with its tests in `tests/checks/`;
planned as the modules land: a recording-schema validator, a check that verdict
recomputation agrees with recorded verdicts on every recording in the repo, and a
guard that no committed file names a hosted key or a private path.
The builder never weakens, skips or removes a gate;
if one looks wrong it opens an issue and leaves it alone.

## 18. Security

- Cluster permissions enforce the boundary, not prompts:
  agents' RBAC is scoped to the `shop` namespace with no Secrets access and no
  port-forward, exec, attach or service-proxy verbs, so no agent identity can
  reach any other namespace through the Kubernetes API.
  The monitoring stack sits beside the shop because the chart cannot separate
  them, so the off-limits inventory (section 6) is what keeps it off limits:
  the MCP allowlist refuses writes to it for both agents and limits the on-call
  side to read-only fixed endpoints, and the referee re-checks the inventory at
  validation. The demo's fault switches are removed at install, so there is no
  switch left to flip.
  The customer-check code and the host are reachable by no tool at all.
- The MCP allowlist is deny by default and the only path from model output to
  cluster action; model output is never run through a shell.
- Local services listen on this machine only.
- Hosted models are off unless a run turns them on and states its cap.
- Keys are read only by the program, never printed, logged, recorded or committed.
- Every commit and file is written as if the repo were already public.

## 19. Milestones and owner dependencies

The order is the north star's: riskiest first, each milestone ending with
something shownable.

1. **One real match**: scripted break, Qwen4 on call, correct referee, a
   recording; plus the scripted match in `tests/cluster/` on the stand-in shop,
   and the early answer on whether standard Qwen4 plays the breaker.
2. **A free breaker**: Qwen4 invents, validates, replays and de-duplicates breaks.
3. **Any model on either side**: gpt-oss-120b and the two hosted models with one cap,
   and runs that stop and resume.
4. **The website**: replays from real recordings.
5. **Results**: pilot, the committed final-run spec, final run, write-up, README.

Milestones 1 and 2 need no owner.
Milestone 3 needs the owner to start runs that use gpt-oss-120b or hosted money:
the builder checks each command on a small scale, then opens an issue with the
exact command, its expected duration and cost.
Milestone 5's pilot and final run are owner-started the same way;
the website (milestone 4) is built while owner work is parked.
Making the repo public and turning on Pages are the owner's.

## 20. What the north star left to the builder

| Left to the builder | Decided in |
|---|---|
| Architecture, module layout, storage, recording format | sections 3–5, 12, 13 |
| Prompts, tools, step and time limits | section 10 |
| The repeat rule | section 9 |
| The hold period | section 7 |
| The second local model | section 11: gpt-oss-120b, owner-started |
| How the hosted matches fit the cap | section 11 for the estimates and the cap, section 13 for the final run's size |
| The stand-in shop for CI | section 6 |
| The website's presentation | section 15 |