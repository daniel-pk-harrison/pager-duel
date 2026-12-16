# Review record — the repeat rule (feat/repeat-rule)

Diff reviewed: 76fdcd8..812cd67 (src/pager_duel/tricks.py, tests/test_tricks.py).
Task: docs/plans/m1.md Task 7. Reviewer and checker were fresh subagents, run one
after the other; their reports are copied below.

## Review

Reviewed: `src/pager_duel/tricks.py`, `tests/test_tricks.py`, the `docs/plans/m1.md` tick, against the brief, the north star (section 4's repeat rule and its two examples) and design section 9. All probe output below comes from running the committed code with real `snapshot.net_diff` output; probes were scratch files, deleted after.

Verdict: one blocking finding — NetworkPolicy fields are hijacked by `misrouted-port`, so a port-scoped deny policy (the common shape) is not the `network-deny` trick the north star requires. Three non-blocking findings. Everything the brief pins is present, deterministic and passing.

### Blocking

**B1. A NetworkPolicy with port-based rules fingerprints as `misrouted-port`, not `network-deny`; adding a rule to an existing policy is never seen as `network-deny` at all.**
Place: `src/pager_duel/tricks.py` — `_misrouted_port` (lines 159–169, matched first because `misrouted-port` heads `CLASS_ORDER` at line 48) and `_network_deny` (lines 172–178).
Problem: `_misrouted_port` treats any changed port-shaped value as a misroute, with carve-outs only for `replicas` and `image`. In a NetworkPolicy, `ports` names what is *denied*, not where traffic is *routed*. Reproduced with real `net_diff` output:

- create of a policy denying cart traffic on port 8080 (podSelector + policyTypes + one ingress rule with `ports: [{port: 8080}]`) → `misrouted-port`;
- update editing an existing policy's blocked port 8080→443 → `misrouted-port`;
- update appending a second ingress rule carrying a port → `misrouted-port`;
- delete of a policy that has ports → `misrouted-port`.

Separately, `_network_deny`'s add-a-rule test (`_segments(path)[-1] in ("ingress", "egress") and old is None`) only fires when the whole `spec.ingress`/`spec.egress` key is new. Appending a rule to an existing list makes `net_diff` emit leaves like `spec.ingress.1` with old None — the last segment is the index, so the test never matches. The design's "an added firewall-like rule" is only caught for whole-list additions.
What goes wrong: the north star requires the rule to agree that "blocking traffic with a network policy ... [is one of] three different [tricks]". Port-scoped denies are the standard way to block one flow (frontend→cart on 8080), and the trial history shows breakers living on port tricks — so a breaker who earlier misrouted a port and later plays a port-scoped deny gets scored zero as a "repeat" of a break it has not played: a genuinely different break escapes. The pinned tests pass only because they use a port-free policy shape.
Direction for the fix (for the response, not prescribed here): exclude `NetworkPolicy` in `_misrouted_port` (its ports are deny scopes) and widen `_network_deny`'s add-test to any field whose path contains an `ingress`/`egress` segment with old absent, so a rule appended to an existing list still classes.

### Non-blocking

**N1. `_SUFFIXES["m"] = 1.0` (line 65) inverts mixed-unit quantity comparisons, so a raise can class as a cut and a cut can escape the class.**
Place: `src/pager_duel/tricks.py` — `_SUFFIXES` (line 65) via `_memory_limit_cut` (lines 199–204).
Problem: Kubernetes `m` means milli (1/1000); the table maps it to 1.0, which is only consistent when both sides of the comparison carry `m`. Reproduced with real `net_diff` output: CPU limit raised `200m`→`1` fingerprints as `memory-limit-cut` (a raise, labelled a cut); a true cut `1`→`200m` falls to `other:Deployment:...limits.cpu` (a cut, missed). The module docstring and the task report ("m millicores", "a raise is never mistaken for a cut") claim the opposite; the report's claim is false as written.
Why non-blocking: the raise-as-cut path produces a false repeat only for a break whose sole Change is a CPU raise — such a break fails customer checks anyway and never reaches repeat scoring as a valid one. The missed-cut path lands in `other:`, which is deterministic (an identical repeat is still caught) and fail-open per the design. The mixed-unit re-expression of the same cut across matches is speculative. One-character fix (`"m": 1e-3`); worth taking since the report's stated behaviour is wrong.

**N2. `misrouted-port` matches bare 2–5 digit numbers in any value — the false-positive surface is wider than the report admits, but the trade-off stands.**
Place: `src/pager_duel/tricks.py` — `_port_of` (lines 146–156) and `_misrouted_port` (lines 159–169).
Problem: beyond the report's acknowledged env-var case, reproduced: `terminationGracePeriodSeconds` 30→45, `progressDeadlineSeconds` 600→900, a bare-number memory limit `2048`→`1024` (a valid Kubernetes quantity, so a real memory cut classifies as `misrouted-port`), CPU `2`→`10`. The carve-out list (`replicas`, `image`) never considered `limits`/`requests` paths or duration fields.
Why acceptable: class granularity is coarse by design; the OTel demo writes memory with `Mi`/`Gi` and CPU with millicores or fractions, so realistic collisions in this shop are rare; and every failure is deterministic. Same root cause as B1 — a value-only matcher with no path awareness — so a `limits`/`requests` carve-out would tighten it, but it is not required by the brief or the north star.

**N3. Minor quality nits.**
Place: `src/pager_duel/tricks.py` — `_pair` (lines 119–122) duplicates `snapshot._pair` verbatim, docstring included; `REMOVED_KINDS`, `PROBE_FIELDS` and `MATCHERS` (lines 80–81, 235) are public names outside the brief's interface, used only internally and not by tests. No behaviour impact; either import the private helper or leave the small duplication — the reviewer's call is that this does not gate the task.

### Deviations judged acceptable

- **Delete of Deployment/Service/ConfigMap as `resource-removed` before field classification.** Faithful and necessary: without the top-level rule, delete leaves would classify by value — a deleted Service or any resource with a port value would fingerprint as `misrouted-port`, and a delete would drown in `other:` leaves. Verified: real `net_diff` delete → `resource-removed`; scale-to-zero (replicas→0) via real `net_diff` → `resource-removed`.
- **Deleted NetworkPolicy falling to `other:`.** Fail-open per the design's stated behaviour for unlisted changes, and removing a deny un-blocks traffic rather than breaking it. (The port-carrying case is B1, not this.)
- **Value-based port matching with `replicas`/`image` carve-outs.** The carve-outs are load-bearing (replicas 1→20 and an image tag `:8080` would otherwise read as port changes) and the value-based reading is what makes the north star's two wrong-port examples one trick without enumerating field names. The over-match is N2.
- **Multi-field Change → first CLASS_ORDER class any field matches; fully-unmatched Change → comma-joined sorted `other:` strings.** The brief pins one string per Change but a Change has many fields; the chosen reading is deterministic, collision-free for unclassified changes, and consistent with the design's per-change wording. Verified: a mixed memory-cut + env change fingerprints as `memory-limit-cut` alone — a documented consequence, and a mixed break's fingerprint set differs from a pure one's, so it cannot silently repeat a pure break of the same class unless the sets genuinely coincide.
- **Empty-fields Change → `other:<kind>`.** Not producible by `net_diff` (every resource has at least one leaf); harmless fallback.
- **Set semantics of the fingerprint.** Two different Services each misrouted collapse to one `{"misrouted-port"}` — inherent to the design's set-of-class-fingerprints, and the north star wants the two wrong-port examples to be one trick anyway.

### Checked and sound

- **Interface exactness.** `CLASS_ORDER` values and order match the brief; `fingerprint(change) -> str`, `fingerprint_set(changes) -> frozenset[str]`, `is_repeat(new, played) -> bool` match names, signatures and return shapes.
- **The six pinned tests** exist with the pinned names and all pass (`uv run pytest tests/test_tricks.py`: 6 passed). Each proves its pinned behaviour: wrong-port Service and wrong-port client env var are one class; the three tricks stay three classes; `CLASS_ORDER` itself is asserted; env port outranks `config-corrupt` and selector outranks nothing below `bad-copy-traffic`; the unclassified CPU raise yields exactly `other:Deployment:spec.template.spec.containers.0.resources.limits.cpu` with identical output on repeated calls; a superset is not a repeat; `fingerprint_set` is order-independent. `is_repeat` verified directly: identical true, superset false, subset false.
- **Determinism.** Fields walked in sorted path order, `other:` joins sorted, sets are frozensets — no dict-order or insertion-order dependence anywhere.
- **bad-copy-traffic path awareness.** The `"selector" in segments` test matches exact segments, so a NetworkPolicy `podSelector` change does not leak into it (verified: → `other:NetworkPolicy:...`); Deployment `spec.selector` and container `image` changes classify correctly, and the replicas branch only fires on a Deployment raise.
- **Real `net_diff` compatibility.** Create, update and delete shapes, JSON-round-tripped pairs (two-element lists via `_pair`), and escaped-digit keys all handled; probes used real diff output throughout.
- **House rules.** Standard library only (`re`, `collections.abc`), pure functions, no I/O, no speculative abstraction beyond N3. No private or home paths in the new files.
- **Repo checks re-run on HEAD:** `uv run pytest --ignore=tests/cluster -q` → 181 passed; `uv run ruff check` and `ruff format --check` on both files clean; `uv run pyright` → 0 errors; `uv run python gates/run.py` → exit 0 (`no_home_paths`, `strict_types`). The plan tick and commit message match the brief's Step 4.

## Check

Checked each finding against the committed code at 812cd67 with real `snapshot.net_diff` output.
Probe scripts ran from `/tmp/pager-duel/` and were deleted after; every output below is from the committed sources.

### B1. Port-scoped NetworkPolicy fingerprints as `misrouted-port`, never `network-deny` — CONFIRMED (blocking call stands; one claimed sub-result did not reproduce as described)

Reproduced with real `net_diff` on realistic NetworkPolicy states (`spec.podSelector`, `spec.policyTypes`, one or two ingress rules carrying `ports: [{port: N}]`):

- create of a policy denying port 8080 → `misrouted-port` (matching field: `spec.ingress.0.ports.0.port: (None, 8080)`). Confirmed.
- update editing the blocked port 8080→443 → `misrouted-port` (`spec.ingress.0.ports.0.port: (8080, 443)`). Confirmed, also after a JSON round-trip.
- delete of a policy that has ports → `misrouted-port` (`spec.ingress.0.ports.0.port: (8080, None)`). Confirmed.
- append of a second ingress rule **carrying a port**: real `net_diff` emits one whole-subtree leaf `spec.ingress.1: (None, {...dict...})`, and the fingerprint is `other:NetworkPolicy:spec.ingress.1` — **not** `misrouted-port` as the finding's bullet claims. The claimed `misrouted-port` only reproduces with a hand-built leaf-level Change (`spec.ingress.1.ports.0.port: (None, 9090)` → `misrouted-port`), i.e. a shape `net_diff` never produces for an appended list item. Difference reported honestly; it does not rescue the finding: the appended rule is never `network-deny` under either shape, and the mechanism the finding describes (last segment is the list index, so `_segments(path)[-1] in ("ingress", "egress")` never matches) is real — verified that the only shape the update test catches is a wholly new `spec.ingress` key (`spec.ingress: (None, [...])` → `network-deny`).

Consequence verified, not just the mechanism:

- False repeat across classes: an earlier Service misroute plays `{"misrouted-port"}`; a later port-scoped deny create fingerprints `{"misrouted-port"}`; `is_repeat(new, [played])` printed `True` — a genuinely different break scores zero.
- Split of one trick: deny-all policy create → `network-deny`, port-scoped policy create → `misrouted-port` — the same north-star trick ("blocking traffic with a network policy") lands in two classes depending on whether the rule carries a port.
- The pinned tests pass only because their NetworkPolicy shape (`spec.podSelector`, `spec.policyTypes`) carries no port-shaped value — consistent with the finding.

Reasoning: the north star requires port-scoped denies to be the `network-deny` trick and different from port misroutes; the classifier inverts exactly that for the standard deny shape, so the blocking call stands.

### N1. `_SUFFIXES["m"] = 1.0` inverts mixed-unit quantity comparisons — CONFIRMED

Reproduced with real `net_diff` on a Deployment CPU limit:

- raise `200m`→`1` → `memory-limit-cut` (a raise labelled a cut: `_quantity("200m")` = 200.0 > `_quantity("1")` = 1.0).
- true cut `1`→`200m` → `other:Deployment:spec.template.spec.containers.0.resources.limits.cpu` (the cut escapes the class).
- control `500m`→`200m` (both millicores) → `memory-limit-cut`, as the table only works when both sides carry `m`.

Exactly the reviewer's two claimed results. Non-blocking is fair: the raise-as-cut false repeat needs a break whose only Change is a CPU raise (fails customer checks anyway), and the missed cut lands deterministically in `other:`.

### N2. `misrouted-port` matches bare 2–5 digit numbers anywhere — CONFIRMED

Reproduced all four claimed cases with real `net_diff`, all fingerprinting `misrouted-port`:

- `terminationGracePeriodSeconds` 30→45;
- `progressDeadlineSeconds` 600→900;
- bare-number memory limit `2048`→`1024` — a real memory cut classified as `misrouted-port`, because `misrouted-port` heads `CLASS_ORDER` and is checked per field first;
- CPU `2`→`10` (via string values; `_port_of("2")` is None for a single digit, `"10"` matches).

The `replicas`/`image` carve-out list does not cover `limits`/`requests` paths or duration fields, as claimed. The trade-off reasoning (coarse classes, realistic shop writes `Mi`/`Gi` and millicores, deterministic) holds; non-blocking is fair.

### N3. Quality nits — CONFIRMED with one small inaccuracy

- `_pair` in `src/pager_duel/tricks.py:119-122` duplicates `src/pager_duel/snapshot.py:195-198`: body identical; the docstrings differ slightly (`"One (old, new) pair; ..."` vs `"...as a tuple; ..."`) — the finding says "duplicates verbatim, docstring included", which is a hair too strong. Immaterial.
- `REMOVED_KINDS` (line 80), `PROBE_FIELDS` (line 81) and `MATCHERS` (line 235) are public names outside the brief's interface: `rg` for each name across all Python files finds no use outside `src/pager_duel/tricks.py` itself, including tests. Confirmed.

No behaviour impact either way; the reviewer's "does not gate the task" call is right.

### Spot-checks

**The six pinned tests really prove the pinned behaviour.** `uv run pytest tests/test_tricks.py -q` → `6 passed`. Reading each against the brief: both wrong-port examples (Service `targetPort` 8000→9090, client env value `:8000`→`:9090`) assert the same class `misrouted-port`; the three-tricks test asserts exactly `{"memory-limit-cut", "network-deny", "bad-copy-traffic"}`; the precedence test asserts `CLASS_ORDER` itself plus env-port-beats-config-corrupt and selector-beats-bad-copy-ordering; the unclassified test pins the exact `other:Deployment:spec.template.spec.containers.0.resources.limits.cpu` string over 5 repeated calls; `test_repeat_needs_identical_set` checks superset-not-repeat; `test_fingerprint_set_is_order_independent` checks permutation equality. Note the NetworkPolicy fixture in three of them carries no port value — the shape gap B1 exploits.

**Determinism and `fingerprint_set` order-independence.** Probe on a multi-field update (memory cut + env port + grace change, real `net_diff`): fingerprint stable over 20 calls on JSON-round-tripped input; `fingerprint_set` identical across 5 random permutations of the Changes list and both tuple and JSON forms; multi-leaf unclassified change joins `other:` strings in sorted path order (`other:Deployment:spec.minReadySeconds,other:Deployment:...requests.cpu`); `is_repeat` verified directly: identical true, superset false, subset false. Also confirmed a NetworkPolicy `podSelector` change does not leak into `bad-copy-traffic` (→ `other:NetworkPolicy:spec.podSelector.matchLabels.app`), matching the reviewer's checked-and-sound claim.

### Overall verdict

4 findings, 4 CONFIRMED, 0 REJECTED (1 blocking, 3 non-blocking). The single deviation from the reviewer's claims: B1's "append a rule carrying a port → `misrouted-port`" is `other:NetworkPolicy:spec.ingress.1` under real `net_diff` (the claimed result needs a hand-built leaf-level Change), and N3's "docstring included" overstates by a few words; neither changes any verdict. The reviewer's blocking call stands: fix B1 before merge.

## Response

One blocking finding, confirmed; fixed test-first. Of the three non-blocking
findings, one is fixed and two are written down with reasons.

### B1 — fixed: NetworkPolicy is carved out of misrouted-port; the deny add-test widened

Four tests were added to tests/test_tricks.py before the module changed; the
three B1 tests and the N1 test all failed against the committed code
(`4 failed, 6 passed`):

- `test_port_scoped_deny_is_network_deny_not_misrouted_port` — before:
  `misrouted-port`.
- `test_rule_appended_to_an_existing_policy_is_network_deny` — before:
  `other:NetworkPolicy:spec.ingress.1`.
- `test_a_port_scoped_deny_is_not_a_repeat_of_a_misrouted_port` — before:
  `is_repeat` returned True, the false repeat the checker reproduced.
- `test_a_millicore_raise_is_not_a_cut_and_a_millicore_cut_is` (N1).

The fix:

- `_misrouted_port` refuses any NetworkPolicy change: a policy's ports name
  what is denied, not where traffic is routed.
- `_network_deny`'s add-a-rule test widened from "the last segment is
  ingress/egress" to "any segment is ingress or egress and the old value is
  absent" — which catches exactly the shape the checker verified real
  `net_diff` produces for an appended rule (the whole-rule leaf
  `spec.ingress.1: (None, {...})`), not only the whole-list addition the old
  test caught.
- The module docstring's class table now states both rules.

The checker's nuance is respected: under real `net_diff` an appended rule
landed in `other:`, not `misrouted-port`; the widened test classes that shape
as `network-deny`, so one north-star trick no longer splits by whether its
rule carries a port.

### N1 — fixed: `m` is milli

`_SUFFIXES["m"]` changed from 1.0 to 1e-3, so mixed-unit comparisons are
correct: a `200m`→`1` raise no longer fingerprints as `memory-limit-cut`, and
a `1`→`200m` cut no longer escapes the class. The module docstring's "m
millicores" claim, false as committed, is now true.

### N2 — not fixed: the trade-off stands, recorded

Class granularity is coarse by design and every misclassification is
deterministic — an identical repeat is still caught, so the failure mode is a
coarser class, never a missed repeat of the same break. The B1 fix removes
the common collision (NetworkPolicy ports); the remaining ones need bare
2–5-digit values in duration or unsuffixed-limit fields, which the shop's
manifests do not write (Mi/Gi memory, millicore or fractional CPU). Neither
the brief nor the north star requires a `limits`/`requests` carve-out. If the
pilot shows a real collision, the carve-out list is the place to add one.

### N3 — not fixed: no behaviour impact, recorded

The four-line `_pair` duplication stays: importing a private helper from
snapshot.py couples the two modules more tightly than the duplication costs,
and the reviewer's own call was that either is fine (the checker noted the
docstrings differ slightly, not that the bodies diverge). The three public
module constants stay public: nothing outside the module uses them, but
renaming is churn with no reader to serve, and the strict-types gate already
covers the module.

### Deviations — no action

The reviewer's six acceptable-deviation judgments were verified where they
carried load (the checker reproduced the delete-classification behaviour and
the set semantics directly); none contradicted the north star.

### Verification

```text
uv run pytest tests/test_tricks.py -q             → 10 passed in 0.01s
uv run pytest --ignore=tests/cluster -q           → 185 passed in 26.18s
uv run ruff format . / ruff check .               → 1 file reformatted (line length) / All checks passed!
uv run pyright                                    → 0 errors, 0 warnings, 0 informations
uv run python gates/run.py                        → exit 0
```