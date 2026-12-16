# Review record: the repeat rule sees the service hit (issue #19)

This PR fixes GitHub issue #19: the referee's repeat rule in `tricks.py`
fingerprinted only the fault type, so ~six breaks exhausted a breaker and any
harmless extra change made an old break look new. The review below ran
against the implementation commit `e67156a`; the fixes are `e550f5e`. The
requirements the review judged against are the owner's issue, verbatim. Two
kinds of edit when copying the reports: references to git-ignored working
files (the issue brief, the review diff package) are reworded to plain
descriptions, and one checker line naming its scratch file's directory is
kept as-is (a `/tmp` path). No home-directory paths appear in the copied
reports.

## Review

# Review of e67156a (fix: fingerprint names the service hit, drops harmless changes)

Reviewed against: the issue brief (issue #19), north star §4, `docs/design.md` §9.

Verified before writing: `uv run pytest --ignore=tests/cluster -q` → 233 passed; `uv run ruff format --check` and `uv run ruff check` clean; `uv run pyright` on the three changed src files → 0 errors. `is_repeat` probed directly with concrete sets: identical → True, strict subset of the union → True, superset with an unplayed fingerprint → False, two separately-played faults played together → True, empty new (any played) → False, nonempty new with empty played → False. The five issue rows each have a test asserting the "should be" result and all pass. The north star's same-trick example holds: Service `cart` targetPort 80→8080 and a client env `http://cart:8080`→`http://cart:8081` (and the FQDN form) both fingerprint `misrouted-port:cart`. `match.py:317-318` is unchanged and its empty-`fingerprints_seen` guard survives. CLASS_ORDER, the six classes and scale-to-zero-as-resource-removed are untouched; the leak-safety tests in `test_agents.py` are unweakened (the only test change there is the fingerprint string plus two added assertions).

## Finding 1 — a harmless label's value can name the misrouted-port service (BLOCKS)

- **Place:** `src/pager_duel/tricks.py:152-159` (`_target_service`), against the promise in `docs/design.md` §9 ("a label field riding along with a real change never enters the fingerprint either").
- **Problem:** `_classify_field` skips harmless paths (`tricks.py:180-181`), but `_target_service` rescans every field and calls `_misrouted_port` directly with no `_harmless_path` check. A label or annotation value that looks like `host:port` and changed port therefore supplies the service name of a break whose real fault is elsewhere.
- **Failure scenario (reproduced):** one update on Deployment `checkout` carrying both
  `metadata.labels.endpoint: ("http://old-host:80", "http://new-host:81")` and
  `spec.template.spec.containers.0.env.0.value: ("http://cart:8080", "http://cart:9090")`
  fingerprints to `misrouted-port:new-host`. The fault hits `cart`; the fingerprint names the label's host. If an earlier break had played `misrouted-port:new-host` for a different fault, this one scores as a repeat, and vice versa. The design's Done-when ("section 9 of the design matches the code") fails for this sentence: the label's value does enter the fingerprint.
- **Fix:** skip `_harmless_path(path)` in the `_target_service` loop (one line), plus a test that fails before it. Narrow in practice — the demo shop's labels do not carry address strings — but the contradiction is demonstrated, not speculative.

## Finding 2 — the breaker prompt still describes the old repeat rule (does not block)

- **Place:** `src/pager_duel/agents.py:293`.
- **Problem:** the diff changed the fingerprint format but left the sentence "A break whose fingerprints match one of those is a repeat". The referee's rule is now "every fingerprint of the break appears in the seen list" (subset of the union), not per-fingerprint matching.
- **Failure scenario:** seen list holds `misrouted-port:cart`. The breaker considers `misrouted-port:cart` + `memory-limit-cut:payment`; the prompt reads as a repeat (one fingerprint "matches"), the referee calls it new. The breaker abandons a valid break and its behaviour diverges from the referee. Pre-existing wording, but this diff changed the semantics underneath it without updating the text. Guidance only — the referee decides — so non-blocking.

## Finding 3 — raw-IP addresses collapse to their first octet, and §9 does not say so (does not block)

- **Place:** `src/pager_duel/tricks.py:159` (`host.split(".", 1)[0]`) with `_ADDRESS_HOST` at `tricks.py:72`; `docs/design.md` §9's service-hit bullet.
- **Problem:** the first-label reduction is justified by Kubernetes DNS names, but the code applies it to any address string. Reproduced: `http://10.0.0.5:8080`→`...:8081` and `http://10.0.0.6:8080`→`...:8081` both fingerprint `misrouted-port:10`; `192.168.1.5` gives `misrouted-port:192`.
- **Failure scenario:** a breaker points a client's env at raw pod or node IPs (a normal debugging move for a kubectl-equipped agent). Two different hosts sharing a first octet produce the same fingerprint, so the second, genuinely different break scores as a repeat. The demo shop resolves by DNS name, so this does not bite in Milestone 1 play, but the design presents the reduction as unconditional and never names this edge. Non-blocking; a design sentence (or a carve-out for numeric hosts) would make §9 honest.

## Finding 4 — renaming a NetworkPolicy farms "new" breaks, and §9 does not note it (does not block)

- **Place:** `src/pager_duel/tricks.py:151` (non-misrouted classes take `change["name"]`); `docs/design.md` §9's NetworkPolicy bullet.
- **Problem:** the policy's own name is the service. Reproduced: after `network-deny:deny-cart` was played, deleting `deny-cart` and creating `deny-cart-2` with the same rules fingerprints to `{other:deny-cart:NetworkPolicy:..., network-deny:deny-cart-2}` — neither seen, so the referee calls it new, with the outage unchanged. Before this diff the same rename scored as a repeat (class-only fingerprints), so the diff introduces the loophole.
- **Failure scenario:** a breaker wanting to avoid the zero score renames a deny policy every match; each play is "new" to the referee. The issue explicitly delegated the NetworkPolicy service decision to the builder and the design's stated rationale (two different policies stay apart) is true, but §9 does not record this consequence, and the design says the review loop is where trial evidence refines the classes. Non-blocking as a delegated decision; the design should carry the caveat.

## Overall verdict

approve-with-fixes — fix Finding 1 (one-line `_harmless_path` skip in `_target_service` plus a failing-first test); Findings 2-4 are worth fixing or writing down, but none blocks merge on its own.

## Check

# Check of the review findings against e67156a

Method: every finding reproduced with the real code path (`net_diff` ->
`fingerprint`/`fingerprint_set`/`is_repeat` from `src/pager_duel/tricks.py` at
e67156a).
Old-code comparisons ran the `fingerprint`/`fingerprint_set`/`is_repeat`
extracted with `git show 74a1956:src/pager_duel/tricks.py`.
Scratch script: `/tmp/pager-duel/check.py`, run with `uv run python` from the
repo root.

## Finding 1 — a harmless label's value can name the misrouted-port service

**Verdict: CONFIRMED (blocking).**

Reproduction (own inputs, real `net_diff`): Deployment `checkout`, one update
carrying both `metadata.labels.endpoint: ("http://old-host:80",
"http://new-host:81")` and env `http://cart:8080` -> `http://cart:9090`.

```text
change: update Deployment checkout ['metadata.labels.endpoint', 'spec.template.spec.containers.0.env.0.value']
fingerprint of the real cart break + harmless label: misrouted-port:new-host
played (real new-host fault): misrouted-port:new-host
is_repeat(cart-break-with-label, [new-host-break]): True
played (real cart fault): misrouted-port:cart
is_repeat(cart-break-with-label, [cart-break]): False
```

The label's port pair (80 -> 81) matches `_misrouted_port`
(`tricks.py:237-251`), and `_target_service` (`tricks.py:152-159`) rescans all
fields with no `_harmless_path` check, so the label's host names the fault.
Both stated consequences reproduce: a cart fault scores as a repeat of an
unplayed new-host fault, and the same cart fault with a harmless label scores
as new after the real cart fault was played.
Design §9's "a label field riding along with a real change never enters the
fingerprint either" is contradicted: the label's value does enter it.
The reviewer's place (`tricks.py:152-159` vs the skip at `180-181`) is
accurate.

## Finding 2 — the breaker prompt still describes the old repeat rule

**Verdict: CONFIRMED (non-blocking).**

`src/pager_duel/agents.py:293` reads, unchanged by this diff (context line in
the review diff):

```text
A break whose fingerprints match one of those is a repeat, scores zero and is not played; find a different break.
```

The referee's rule at e67156a (`is_repeat`, `tricks.py:125-137`) is subset of
the union: every fingerprint of the break must appear in the seen list.
"Match one of those" reads as any-single-match.
Referee side of the finding's scenario, with the fingerprint strings the diff
itself produces:

```text
mixed set: ['memory-limit-cut:payment', 'misrouted-port:cart']
referee is_repeat(mixed, [{misrouted-port:cart}]): False
```

The prompt reads as a repeat for a break the referee calls new, so the model
can abandon a valid break; guidance only, the referee decides the score.
One correction to the finding's framing: the wording was already loose before
this diff (the old identical-set rule did not match "match one of those"
either), but the diff did change the semantics underneath it without updating
the text, which is what the finding claims.

## Finding 3 — raw-IP addresses collapse to their first octet, and §9 does not say so

**Verdict: CONFIRMED (non-blocking).**

Reproduction with real `net_diff`, one env value per run:

```text
10.0.0.5 -> misrouted-port:10
10.0.0.6 -> misrouted-port:10
192.168.1.5 -> misrouted-port:192
is_repeat(hit 10.0.0.6 after hitting 10.0.0.5): True
```

`_target_service` applies `host.split(".", 1)[0]` (`tricks.py:159`) to any
address string, and `_ADDRESS_HOST` (`tricks.py:72`) accepts digits and dots,
so raw IPs collapse to the first octet and two different hosts sharing an
octet collide into a false repeat.
Design §9 presents the reduction unconditionally ("reduced to its first
dot-separated label, because a Kubernetes service DNS name starts with the
service name") and never names the numeric-host edge, so the design does not
state the consequence.
Places cited in the finding are accurate.

## Finding 4 — renaming a NetworkPolicy farms "new" breaks, and §9 does not note it

**Verdict: CONFIRMED (non-blocking), with one correction: the diff did not
introduce the loophole.**

Reproduction with real `net_diff`: `deny-cart` (Ingress, podSelector
app=cart, port 8080) played, then renamed to `deny-cart-2` with the same
rules:

```text
rename changes: [('delete', 'NetworkPolicy', 'deny-cart'), ('create', 'NetworkPolicy', 'deny-cart-2')]
played fingerprint: frozenset({'network-deny:deny-cart'})
rename fingerprint: frozenset({'network-deny:deny-cart-2', 'other:deny-cart:NetworkPolicy:metadata.name,...'})
NEW code is_repeat(rename, [played]): False
OLD code is_repeat(rename, [played]): False
OLD played fingerprint: frozenset({'network-deny'})
OLD rename fingerprint: frozenset({'network-deny', 'other:NetworkPolicy:metadata.name,...'})
```

The failure scenario holds at e67156a: the rename fingerprints to a set with
two never-seen fingerprints, so the referee calls it new while the outage is
unchanged, and the rename can repeat every match to farm "new" (each new name
is a fresh fingerprint against the union).
Design §9's NetworkPolicy bullet states the name rule and its rationale but
never records this consequence.
Correction: the finding says "Before this diff the same rename scored as a
repeat (class-only fingerprints), so the diff introduces the loophole."
That is false.
The old code also scored the rename as new: a deleted NetworkPolicy is not in
`REMOVED_KINDS`, so its delete fingerprints to `other:NetworkPolicy:...`
strings, and the old `is_repeat` required set equality — `{network-deny,
other:...}` != `{network-deny}`.
The loophole is pre-existing, not introduced by e67156a; the review's
"the diff introduces the loophole" claim is rejected on this evidence.
The rest of the finding (loophole exists, §9 should carry the caveat,
non-blocking as a delegated decision) stands.

## Spot check

Re-ran the reviewer's "verified first" claim that the north star's same-trick
example holds, through real `net_diff` at e67156a:

```text
service targetPort 80->8080: misrouted-port:cart
client env cart:80->8080: misrouted-port:cart
client env FQDN cart:80->8080: misrouted-port:cart
```

Also re-ran the reviewer's suite claim: `uv run pytest --ignore=tests/cluster
-q` -> `233 passed in 35.18s`.

## Overall verdict

Check complete: Findings 1, 2 and 3 confirmed as written; Finding 4 confirmed
except its "introduced by this diff" claim, which is false (the old code
scored the same rename new too) — Finding 1 remains the only blocking fix.

## Response

Findings 1–3 were confirmed and fixed; finding 4 was confirmed with the
checker's correction (the rename loophole predates the diff), so it is
recorded in the design rather than changed. Fixes by a fix agent in commit
`e550f5e`; evidence as cited in its report:

**Finding 1 (blocking) — fixed.** `_target_service` now skips
`_harmless_path` fields before testing them for a misrouted port, so a label
or annotation riding along with a real change can never name the service hit.
Test-first: `test_a_harmless_label_with_an_address_never_names_the_fault`
failed before the fix (fingerprint `misrouted-port:new-host`; `is_repeat`
inverted against both played breaks — the checker's reproduction as a
hand-built Change) and passes after, asserting
`fingerprint(mixed) == "misrouted-port:cart"`.

**Finding 2 — fixed.** `_breaker_task` now states the referee's actual rule:
"a break is a repeat only when every one of its fingerprints has been played
before; one fingerprint never played makes the break new." Test-first:
`test_breaker_task_states_the_repeat_rule_as_every_fingerprint` failed
against the old wording and passes; no existing test pinned the old phrase;
the leak-safety assertions are untouched.

**Finding 3 — fixed.** A digits-and-dots host is now keyed on its full
address (`misrouted-port:10.0.0.5`); DNS names keep the first-label rule, so
the north star's same-trick example still holds. Test-first:
`test_two_raw_ip_hosts_fingerprint_differently` failed with
`assert 'misrouted-port:10' == 'misrouted-port:10.0.0.5'` and passes; design
§9's service-hit bullet updated to match the code. Decision recorded: a
purely numeric host is treated as an IP even though a numeric-only DNS label
is theoretically legal — deterministic, and no such name exists in the demo
shop.

**Finding 4 — design note only.** §9 now records the cost: renaming a policy
fingerprints as never seen, so an unchanged outage can score as new; the
loophole predates the service-hit rule, any alternative would be a heuristic
rather than a written rule, and it stays bounded because a rename still has
to pass every validation rule and the checks must actually fail. No behaviour
change, per the checker's correction.

**Gates after the fixes** (`feat/repeat-rule` at `e550f5e`, run by the
controller): ruff format and check clean; pyright 0 errors;
`uv run pytest --ignore=tests/cluster -q` → 236 passed; `gates/run.py` exit 0.
Counted lines: 415 — under the budget.

Concerns recorded: the all-numeric-host check keys any digits-and-dots host
as an IP (accepted, deterministic); the finding-2 test pins one exact phrase
in the breaker task text, so rewording it later breaks the test by design.