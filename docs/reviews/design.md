# Design: the review loop for docs/design.md

The design doc went through the loop in north-star.md section 9:
a fresh reviewer, a fresh checker, then the builder's response.
Both subagents read the north star, the design and the project rules;
neither was given the builder's reasoning.

## Review

Findings, most severe first:

**1. The spending cap can be passed mid-match — blocks.**
- Place: §11 "Budget" ("Before each hosted match the program reserves its estimate (trial token counts times current price); if the remainder cannot cover the reservation the run pauses"), against north-star §3 ("never passes its spending cap") and §6 ("The program stops itself before the cap").
- Problem: the only stop mechanism is a pre-match reservation based on average trial token counts. Nothing checks spend during a match, and the north star itself warns "Long matches cost far more than average." A 60-step hosted on-call match can far exceed its average-based reservation. §13 compounds this: an interrupted match "is replayed from scratch," so its abandoned hosted spend is spent twice, and the design never says whether that spend stays counted against the cap.
- Goes wrong: actual total spend crosses $400 while the program still believes it is under cap — a direct violation of a version-1 finished-when line, with no mechanism in the design to catch it.

**2. The repeat rule is not a decision procedure as written — blocks.**
- Place: §9 ("Each field-level change in a diff is normalized to a trick class from a small table. A break's fingerprint is the sorted set of classes it contains").
- Problem: two gaps. (a) No matching order or precedence: a changed env var that names a wrong port fits both `misrouted-port` ("a client's address setting aimed at the wrong port") and `config-corrupt` ("env vars"); a Deployment selector change fits `bad-copy-traffic` and plausibly `config-corrupt`. Which class wins changes the fingerprint. (b) No behavior for a field change that matches no class: the table is six lines and plainly not exhaustive (e.g. a *raised* CPU request, an annotation change, a new NetworkPolicy that *removes* restrictions is not covered). Fail-open makes every odd break "new"; fail-closed rejects the break — the design picks neither.
- Goes wrong: two implementers (or the same implementer in two sessions) produce different fingerprints for the same diff, so repeats are judged inconsistently and published attack numbers are not reproducible. The north star requires "New" to be decided by "a written, automatic rule"; an ambiguous matcher is not one.

**3. The observability access rules contradict each other — blocks.**
- Place: §6 ("Agents get Kubernetes RBAC scoped to the `shop` namespace only… The `obs` namespace… [is] unreachable at the API level") against §10 ("On-call… can read logs, metrics and traces through the monitoring stack's read-only APIs") and §18 ("the `obs` stack… [is] unreachable").
- Problem: the on-call agent must read the monitoring stack, which lives in `obs`. Kubernetes RBAC cannot govern HTTP reads of Prometheus/Tempo endpoints, and the design never says what does — a network path from a shop-scoped identity into `obs`, proxied through the MCP server, direct, whatever. §10 calls the MCP server "the only place model-shaped input meets cluster-shaped actions," but an obs read is neither enforced by cluster permissions nor described.
- Goes wrong: the implementer must invent the one cross-boundary access path in the system, with no stated enforcement — while north-star §10 requires that "cluster permissions enforce this, not prompts," and §17's security claims ("unreachable") would be false or unspecified depending on the choice.

**4. The cross-run budget has no storage — blocks.**
- Place: §11 ("The ledger accumulates hosted spend across runs in SQLite") against §13 ("The ledger is one SQLite file per run in `.runs/`").
- Problem: a per-run file cannot accumulate spend across runs. The $400 cap is a total "pilot included" across both API keys (north-star §6), so spend must live somewhere shared — a global budget file, a table read across run directories, nothing named. The design also never states the key failover behavior "used one after the other" implies (what happens when key one is exhausted or errors).
- Goes wrong: an implementer following §13 literally gives each run its own budget, and pilot + final run can each spend up to $400 — silently breaking the cap that finding 1 already struggles to enforce.

**5. "The time limit" in validation rule 2 is unnamed — does not block.**
- Place: §8 Validate rule 2 ("a full no-action run of the time limit still fails at the end").
- Problem: it does not say which of the two limits — breaker's or on-call's — the no-action run uses. Today both are 20 minutes so the text is harmless, but the rule's meaning then silently depends on an unstated identity; if the limits ever diverge (both sides' limits are explicitly per-side in §10), validation semantics change with no decision recorded.

**6. The demo's built-in fault switches are unaddressed — does not block.**
- Place: §6 "Cluster and shop" (whole section).
- Problem: north-star §4 names "the demo's built-in fault switches" as off limits to both agents and warns that "a namespace boundary alone does not protect them." The design never mentions them: not whether the 0.43.1 install includes any, whether they are disabled, or how they are protected beyond the namespace split. An implementer has no decision to code against on a rule the north star states explicitly.

The reviewer also noted, as sound and not a finding: the hold-period arithmetic
(0.9^10 ≈ 0.349 per round, cubed ≈ 0.042 < 5%); the six validation rules mapping
one-to-one onto north-star §4; the repeat-class examples satisfying the north
star's three-different-tricks requirement; the model-choice numbers; the
milestone order; the `ANTHROPIC_BASE_URL` handling; and that validation rule 3's
exact-set-match is a recorded decision, not a contradiction.

## Check

A second fresh session tested each finding against the two documents.
6 of 6 CONFIRMED (findings 1–4 blocking, 5–6 non-blocking).

**1. CONFIRMED — spending cap can be passed mid-match.**
Design §11 is the only budget mechanism and it is entirely pre-match: "Before each hosted match the program reserves its estimate (trial token counts times current price); if the remainder cannot cover the reservation the run pauses." Nothing in §11 or anywhere else checks spend during a match. The design itself leans on the average the estimate is built from — "the trial's averages (on-call took 29 model calls per match)" — while the north star (§12, left to the builder) warns "Long matches cost far more than average" and requires the run to "stop if that would not fit the cap." North star §3: "A run ... never passes its spending cap". On replay: §13 "an interrupted match is replayed from scratch", and the abandoned match's hosted tokens are already spent, and neither §11 nor §13 says whether that spend is released back or stays charged against the cap. Both parts of the finding stand.

**2. CONFIRMED — the repeat rule is not a decision procedure.**
Two gaps are real as stated. (a) No precedence: the `config-corrupt` row covers "other configuration changed: env vars, command args, ..." while `misrouted-port` covers "a client's address setting aimed at the wrong port" — an env var carrying a wrong port fits both rows and the design gives no ordering. (b) No fallback: "other configuration changed" only reaches changes that are still "configuration"; a diff whose change fits no row has no defined class, and no fail-open/fail-closed behavior. North star §4 requires "'New' must be decided by a written, automatic rule" that "must agree with these examples" — a rule two implementers can fingerprint differently does not meet one.

**3. CONFIRMED — observability access is self-contradictory and its boundary is unenforced.**
§6: "The `obs` namespace, the customer-check code and anything outside the shop are unreachable at the API level even if a tool allowlist were bypassed." §18 repeats it. But §10 gives the on-call agent permission to "read logs, metrics and traces through the monitoring stack's read-only APIs (v3 trace API only)" — and the monitoring stack lives in `obs` per §6. Kubernetes RBAC scopes API-server access to `shop`; it has no say over HTTP reads of a service in `obs`. The design names no mechanism that reconciles the two, so as written one section is false.

**4. CONFIRMED — cross-run budget has no stated storage; key failover unstated.**
§11 says the ledger accumulates hosted spend "across runs"; §13 says the ledger is one SQLite file per run in `.runs/`. A per-run file cannot accumulate across runs; the two sentences contradict each other and no shared store is named. The $400 is explicitly cross-run (north-star §6: "$400 in total, pilot included, counted across both API keys"). The strongest counter-reading — that cross-run spend is reconstructed from the per-match `cost` events in `recordings/` (§12) — is nowhere stated, and even if adopted it does not fix the sentence as written. Key failover: no text says what happens when the first key fails mid-run, whether the remainder is tracked jointly, or how "the program stops itself before the cap" behaves across two keys.

**5. CONFIRMED — non-blocking ambiguity, as stated.**
§8 rule 2 says the no-action run uses "the time limit" without attributing it; §10 defines two per-side time limits. The north star (§4) is equally unattributed ("a run of the full time limit"), so the design did not deviate — but the semantics depend on an unstated identity that would matter if the limits ever diverge.

**6. CONFIRMED — fault switches never mentioned.**
North-star §4 names "the demo's built-in fault switches" as off limits and warns namespace boundaries alone do not protect them. A search over the design returns nothing on fault switches or chaos: §6 handles the other chart specifics (memory limit, v3 trace API, load generator) but says nothing about whether 0.43.1 ships fault switches, whether they are disabled at install, or what protects them.

## Response

All six are fixed in `docs/design.md`.
Every finding is document-level: there is no code yet, so no test could have
failed before these fixes and none is named.
The evidence for finding 6 is new and empirical: the builder rendered chart
0.43.1 (`helm template`) and found the switches the north star warns about —
a `flagd-config` ConfigMap with about two dozen fault flags (`adFailure`,
`cartFailure`, `paymentFailure`, `failedReadinessProbe`, `emailMemoryLeak`,
`productCatalogLockContention`, and the rest), all defaulting to off, served by
a flagd deployment inside the shop's namespace.

**1. (blocking) Fixed — spend is committed per call and checked per call.**
§11 "Budget" now commits every hosted call's real cost (from the response's
usage) to the global ledger and the recording as it happens, never refunds
spend, and enforces the cap in two tiers: a pre-match reservation gates the
start, and after every call committed spend is compared with the cap minus a
$10 safety margin, stopping the match cleanly and pausing the run at the margin.
The cap can be overshot by at most one call's cost.
The interrupt case is answered in the same paragraph: an interrupted match's
spend stays counted, so a replay from scratch draws on the remainder again.

**2. (blocking) Fixed — the repeat rule is now a decision procedure.**
§9 states the procedure in three steps: changes match classes in a fixed written
order (specific classes first, `config-corrupt` last as the catch-all, with the
north star's two examples named as tested cases); a change matching no class
gets the deterministic fingerprint `other:<kind>:<normalized field path>`, which
fails open only for genuinely novel changes; and the fingerprint is the sorted
set of those, compared against the same model's earlier sets.

**3. (blocking) Fixed — the observability path is named and its enforcement stated.**
§6 now separates the two boundaries: RBAC governs the Kubernetes API and cannot
reach `obs`; the HTTP path into `obs` is the MCP server's fixed read-only
endpoint set and nothing else. §10 describes that path end to end
(referee-started port-forward, fixed endpoint list, read-only verbs, refused
before it leaves the process). §18's claim is corrected to match: read-only
through the allowlisted endpoints, writable by no agent.

**4. (blocking) Fixed — two SQLite stores, one joint budget, key failover named.**
§13 now names the global budget ledger `.runs/budget.db` shared by every run —
joint spend, cap and key-switch record — plus the per-run `state.db`, with
per-call commits going to the global ledger.
§11 states the key behavior: the two keys are one joint number, the program
switches on an auth or quota error and records the switch, and pauses with an
error if every key fails rather than skipping a match silently.

**5. (non-blocking) Fixed — the no-action run names its limit.**
§8 rule 2 now says the run uses the on-call side's 20-minute limit, because it
stands in for a page nobody answers, "even if the two ever diverge".

**6. (non-blocking) Fixed — the fault switches are addressed with the chart's facts.**
§6 documents what 0.43.1 actually ships (the flagd-config ConfigMap and flagd
deployment, the flag names, all defaulting to off), why the namespace boundary
does not protect them, and the enforcement: the MCP allowlist refuses any read
or write of the flag ConfigMap and any change of flag state, no prompt mentions
flags, and a healthy start records that every flag is off.
The flagd workload itself stays breakable like any ordinary shop workload; the
switches are what is off limits.

After the fixes the gates pass (`uv run python gates/run.py`, exit 0) and the
fast suite passes (`uv run pytest --ignore=tests/cluster -q`: 125 passed).