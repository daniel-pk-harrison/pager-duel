# Design namespaces: the review loop for the single-namespace correction

The merged design claimed the demo installs into two namespaces (`shop` and
`obs`). While writing the milestone 1 plan the builder verified against the
chart that this is impossible, corrected the design on a branch, and ran the
loop on the correction: a fresh reviewer, a fresh checker, then the response.
Both subagents verified the chart facts themselves with read-only helm commands.

## Review

Findings, most severe first:

**1. The flagd bypass: the off-limits fault switches can be flipped without ever touching them. Blocking.**
- Place: section 6, the fault-switch bullet.
- Problem: the design defines the built-in fault switches as "the `flagd-config` ConfigMap **and the flagd deployment that serves it**", then declares the flagd deployment "an ordinary shop workload — breaking or deleting it is a legitimate break", and enforces the ban by refusing "any read or write of the flag ConfigMap and any change of flag state". Those two statements cannot both hold. The breaker may patch the flagd deployment (allowed) to mount a ConfigMap of its own creation with `adFailure: on`, or delete flagd and stand up a replacement serving malicious flags. That flips the demo's built-in fault switches — exactly the degenerate play the north star's off-limits rule exists to prevent — while the named ConfigMap stays untouched and off. Nothing catches it downstream either: validation rule 5 passes (everything is in `shop`), and "a healthy start records that every flag is off" records the original ConfigMap, which the bypass never modifies. "Any change of flag state" is not enforceable as a name-based allowlist rule.
- Goes wrong: trivial switches become the dominant break, attack results stop measuring what they claim, and the north star section 4 rule is violated in effect.
- Unresolved decision the correction leaves: either protect the flagd workload and its flag sources (contradicting "breaking flagd is legitimate"), or keep it breakable and add a referee validation rule — e.g. re-query live flag state at validate time and reject any break where a flag is not off, or where the flagd workload or its ConfigMap/volume references changed. The chart also offers `components.flagd.enabled=false` at install, which would remove the surface entirely; the design should say why it does not take that option (it disables the load generator the same way).

**2. Section 10's breaker scope now contradicts sections 6 and 18, and the design never says how the allowlist tells monitoring from shop inside one namespace. Blocking.**
- Place: section 10, breaker bullet: "May change anything it can reach in the `shop` namespace" versus section 6: "both agents are refused any write to the monitoring workloads" and section 18: monitoring "written by no agent".
- Problem: after the correction, the monitoring stack, flagd and every storefront service share the `shop` namespace, and agent RBAC covers all of it — so "anything it can reach" includes the monitoring workloads the same section's neighbours forbid writing to. The intended reconciliation (the MCP allowlist) is stated in section 6 but not in the breaker's own capability sentence, and the design never specifies the criterion the allowlist uses to classify a workload as monitoring versus shop inside a single namespace. The chart gives no shared label for this: every component carries its own `app.kubernetes.io/name`, and there is no "monitoring vs storefront" distinction in the rendered objects.
- Goes wrong: an implementer reading section 10 first builds the breaker with full namespace write; an implementer reading section 6 has to invent an identification scheme (hardcoded name list? install-time manifest parse?) with no guidance, and the two sections ship inconsistent behaviour. The north star lists the monitoring tools as off limits to both agents and says explicitly that the namespace boundary is not the defense, so the design must state the carve-out where the breaker's powers are described.

**3. Validation rule 5 is neutered by the namespace change and no referee-side backstop replaces it. Blocking.**
- Place: section 8, validate rule 5: "it stays inside the shop: the diff touches only `shop`-namespace resources".
- Problem: in the two-namespace design this rule was the referee-level enforcement of the off-limits list: a diff touching `obs` failed validation. Now every object is in `shop`, so the rule passes for any change at all, including one that touches prometheus, grafana or the flag ConfigMap if the MCP allowlist ever has a hole. The design kept the rule unchanged and added no check that the diff avoids off-limits resources. The judge's "monitoring tools' health" clause is an on-call win condition about degradation after the page, not a break-validation rule — a break that edits monitoring without degrading it validates, replays, and gets recorded and published as legitimate.
- Goes wrong: the off-limits rule rests on a single application-code layer with no independent check, against a north star whose stated posture is that cluster-side enforcement, not prompts or one component, is what protects. The fix is cheap: the referee already snapshots the whole namespace before and after, so a validation rule rejecting diffs that touch the monitoring workloads or flagd resources is a few lines and testable.

**4. The correction's central factual claim about the chart is false, and the sentence does not support its own conclusion. Blocking.**
- Place: section 6, first bullet: "its component toggles cover only the observability pieces".
- Problem: the reviewer ran `helm show values open-telemetry/opentelemetry-demo --version 0.43.1`: the `components:` map contains **every** component with an `enabled` toggle — all storefront services (accounting, ad, cart, chatbot, checkout, currency, email, fraud-detection, frontend, frontend-proxy, image-provider, payment, product-catalog, quote, recommendation, shipping), plus flagd, kafka, valkey-cart, astronomy-db and load-generator. The observability toggles (opentelemetry-collector, jaeger, prometheus, grafana, opensearch) are separate top-level keys. So the toggles cover far more than the observability pieces; the empirical note the correction was based on is wrong on this point. Also, "every rendered object lands in the release namespace" is imprecise: `helm template` renders 98 objects, 6 of them cluster-scoped (ClusterRole/ClusterRoleBinding for grafana, otel-collector and prometheus).
- The conclusion itself survives verification — there is no per-component namespace override anywhere in values or templates (the only `namespace` strings in values are the fixed `resource.opentelemetry.io/service.namespace: opentelemetry-demo` telemetry annotation), and every namespaced rendered object goes to the release namespace. But the stated reason is false and, even if true, would not imply the conclusion: disabling a storefront component removes it, it does not relocate it.
- Goes wrong: the design's evidence for the whole correction is a claim the chart contradicts, in a passage justifying a security boundary — against the north star's failure mode "It claims more than it measured" and the project rule never to assert unverified chart behaviour. One or two sentences fix it: the chart has no namespace override for any component, so everything installs into the release namespace.

**5. The customer-check protection is attributed to a mechanism that no longer covers it. Not blocking, but should be fixed.**
- Place: section 6: "Through the Kubernetes API an agent identity cannot reach the customer-check code or anything outside the shop namespace."
- Problem: in the two-namespace world this plausibly meant the checks ran in `obs` and RBAC kept them safe. The design never says where the checks run now. If they ran as workloads inside `shop` — the natural in-cluster placement — agents with shop-namespace RBAC could delete or patch them, and the referee's healthy start and validation depend on them. Section 7 ("the referee owns this code; neither agent can read or run it") and section 18 ("reachable by no tool at all") suggest host-side execution in the referee process, which is safe, but that is an inference, not a statement.
- Goes wrong: a reader or implementer cannot tell whether RBAC or the no-shell boundary protects the checks, and an implementer who deploys the checks in-cluster silently breaks a north star off-limits item. One sentence should state that the checks run in the referee process on the host and are protected by the allowlist/no-shell boundary, not by namespace RBAC.

**6. "No agent holds credentials or network access that reach [the monitoring stack] any other way" now rests on unstated facts. Not blocking.**
- Place: section 10, repeated in spirit by section 18.
- Problem: with monitoring inside `shop`, the claim requires that agent identities hold no kubeconfig, and that their RBAC excludes `pods/portforward`, `pods/exec`, `pods/attach` and `services/proxy` — verbs the design never enumerates. In the old layout namespace scoping did this automatically; now the sentence is only as strong as an RBAC verb list the document does not contain. The claim is probably true (all cluster action goes through the MCP server, and kind exposes no node ports), but the design should say so rather than assert it.

**7. Vestigial two-namespace phrasing remains. Minor.**
- Place: section 6 ("so every other namespace stays unreachable through the Kubernetes API") and section 18 ("cannot reach any other namespace"). Harmless and technically true, but with a single-namespace install these sentences guard nothing the project owns and keep the old framing alive; the boundary that matters is now inside `shop`.

The reviewer also verified as consistent: no leftover `obs` references, the
mermaid diagram updated, chart appVersion 3.2.0, 22 flags in flagd-config
("about two dozen" right), `components.load-generator.enabled` exists, and no
namespace override in values or templates.

## Check

A second fresh session tested each finding against the documents and the chart
with read-only helm commands. **Confirmed: 1, 2, 3, 4, 5, 6. Rejected: 7.**

**1. CONFIRMED.** The bypass mechanism is real and the chart supports it.
Design §6 grants the breaker write access to workloads in `shop` and explicitly
permits breaking the flagd workload, with enforcement stated narrowly as
refusing reads/writes of the flag ConfigMap and flag-state changes.
`helm show values` shows `components.flagd.enabled: true` — the toggle the
design never discusses. `helm template` shows the flagd Deployment mounts the
`flagd-config` ConfigMap as `config-ro` with an init container copying it into
an emptyDir `config-rw` that flagd serves; a breaker that can update the flagd
deployment can repoint `config-ro` at a different ConfigMap of its own
(adFailure:on), swap the flagd image for a stand-in, or change the args — none
of which is a read or write of the named ConfigMap, so the stated enforcement
does not cover it. Blocking, as labeled.

**2. CONFIRMED.** The contradiction is textual and the label facts check out.
§10's breaker bullet has no carve-out for monitoring, now in `shop`; §6 and §18
refuse writes to monitoring workloads. `helm template` output carries
`app.kubernetes.io/name` per component (123 occurrences); the only shared
labels are `app.kubernetes.io/part-of: opentelemetry-demo` and
`app.kubernetes.io/instance`. No shared monitoring label exists, and the design
nowhere states the allowlist's classification criterion.

**3. CONFIRMED.** Since the correction installs everything into one `shop`
namespace and the capture snapshots "every resource in the `shop` namespace", a
diff touching monitoring workloads or the `flagd-config` ConfigMap is a
shop-namespace diff and passes rule 5. None of the five rules mentions
monitoring or flagd resources. The off-limits rule is enforced only by the MCP
allowlist and RBAC; the design provides no independent referee-side backstop.

**4. CONFIRMED (both the false claim and the imprecision; the conclusion survives).**
`helm show values` shows the `components:` map contains every component with
its own `enabled` toggle — accounting, ad, agent, cart, chatbot, checkout,
currency, email, fraud-detection, frontend, frontend-proxy, image-provider,
load-generator, mcp, payment, product-catalog, quote, recommendation, shipping,
flagd, kafka, astronomy-db, valkey-cart, telemetry-docs, opamp-server (all
`enabled: true`), firepit (`enabled: false`). Observability is separate
top-level/subchart values. So "its component toggles cover only the
observability pieces" is false. `helm template` renders 98 objects; 6 are
cluster-scoped (ClusterRoles/Bindings for grafana, otel-collector, prometheus),
so "every rendered object lands in the release namespace" is not literally
true. The conclusion survives: values contain no per-component namespace key,
all namespaced objects render into the release namespace, and toggles disable
components rather than relocate them.

**5. CONFIRMED (non-blocking).** The design never states where the customer
checks run. §7 says only that the referee owns the code; §4's diagram shows
`referee -> checks -> cluster` without placement; §6 and §18 imply host-side
execution but never state it. Had the checks been in-cluster pods in `shop`,
the agents' shop-namespace RBAC would be the relevant boundary, and the design
does not rule that out in text.

**6. CONFIRMED (non-blocking).** The claim exists in §10; the RBAC support for
it is only "scoped to the `shop` namespace with no Secrets access". No verbs or
subresources are enumerated anywhere. With the monitoring stack now inside the
agents' RBAC namespace, the claim depends on agent roles excluding
pods/portforward, pods/exec, pods/attach and services/proxy — exactly the paths
by which in-namespace credentials could reach grafana/prometheus/collector. The
chart also renders cluster-scoped ClusterRoles/Bindings for grafana, prometheus
and otel-collector, reinforcing that the RBAC picture inside one namespace is
not trivial.

**7. REJECTED.** The quoted text is accurate post-correction, not leftover
two-namespace framing. The kind cluster does contain other namespaces
(kube-system and friends), and the sentence states a true residual property of
the RBAC scoping; "still" marks it as continuity. The genuinely vestigial
phrasing ("two namespaces: `shop` ... and `obs`", "cannot read `obs`") was
removed by this very diff. The design states twice, in adjacent sentences, that
the boundary that matters is now inside shop.

The checker's note for the responder: findings 1–3 share a root cause — the
single-namespace correction moved monitoring and flagd inside the enforcement
boundary without re-deriving how the boundary is drawn and policed — so the fix
touches §6, §8 and §10 together.

## Response

Findings 1–6 are fixed in `docs/design.md`; finding 7 is rejected with the
checker's evidence and needs no action.
These are document-level fixes: there is no code yet, so no test could have
failed before them, and the evidence is the chart itself, re-run by both
subagents with read-only helm commands.

**1. (blocking) Fixed — the install disables flagd, and the design says why.**
§6's fault-switch bullet now states that name-based refusals cannot protect the
switches (the reviewer's bypass is quoted in the design's own terms: repointing
the ConfigMap volume or swapping the flagd image flips them without touching the
named ConfigMap), and that the install therefore disables flagd outright
(`components.flagd.enabled=false`) so the surface does not exist — with a
healthy start (ten checks passing, no crash-looping) as the proof the storefront
does not need it. The fallback if a future chart depends on flagd is written
down: keep it, add it to the inventory, add a referee rule rejecting diffs that
touch flagd resources or change live flag state. The design also disposes of the
side door the reviewer did not raise: a breaker pointing `FLAGD_HOST` at a
server of its own is inventing a fault the ordinary way — a valid break subject
to every validation rule, not a flipped built-in switch.

**2. (blocking) Fixed — one written inventory, named in every place the powers are described.**
§6 now defines the off-limits inventory: written down at install time from the
chart's component map (the monitoring components, flagd and its ConfigMap if
installed, and Secrets), recorded in the install file and each match's `match`
event, and the criterion the allowlist uses inside the single namespace.
§10's breaker bullet now reads "anything it can reach in the `shop` namespace
that is not on the off-limits inventory", so the capability sentence and the
boundary agree.

**3. (blocking) Fixed — the referee re-checks the inventory at validation.**
§8 rule 5 now reads "it stays inside the shop and off the off-limits inventory":
the diff touches only `shop`-namespace resources and none of them is on the
inventory, checked from the snapshot diff itself, independent of the allowlist.
The off-limits rule now has two layers: the allowlist at the tool boundary and
the referee at validation.

**4. (blocking) Fixed — the false claim is gone and the conclusion now rests on verified facts.**
§6 states what was actually verified: the chart has no namespace override for
any component; every namespaced object renders into the release namespace; a
handful of cluster-scoped objects belong to the release as well. The reviewer's
correction about the component map (every component, storefront included, has a
toggle; observability toggles are separate) is reflected, and the toggle that
matters for finding 1 (`components.flagd.enabled=false`) is now used by the
design.

**5. (non-blocking) Fixed — the checks' placement is stated.**
§7 now says the checks run in the referee process on the host, never as cluster
workloads, and that the allowlist and the no-shell boundary — not namespace
RBAC — keep them out of the agents' reach.

**6. (non-blocking) Fixed — the RBAC facts are enumerated.**
§10 now states that agent identities hold no kubeconfig of their own, that
their RBAC grants no `pods/portforward`, `pods/exec`, `pods/attach`,
`services/proxy` or `secrets` access, and that kind exposes no node ports.
§18 repeats the verb list.

**7. (rejected) No action.** The checker verified the quoted sentences are true
post-correction residual properties of the RBAC scoping, that the vestigial
two-namespace wording was removed by this diff, and that the design states twice
that the boundary that matters is now inside shop.

After the fixes the gates pass (`uv run python gates/run.py`, exit 0) and the
fast suite passes (`uv run pytest --ignore=tests/cluster -q`: 125 passed).