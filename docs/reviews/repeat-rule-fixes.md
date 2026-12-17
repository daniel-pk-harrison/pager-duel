# Review record: repeat-rule-fixes

Range 3d33b68..2294f60 on feat/repeat-rule-fixes: the implementer's three
commits, 2668220 (the failing tests), 08cce9f (the implementation) and
2294f60 (design section 9). The change leaves the cluster's own fields —
the `status` subtree, `metadata.generation` and the snapshot noise
metadata — out of fingerprinting, and counts only validation-passed
breaks in `seen_fingerprints`, so both the repeat rule and the breaker's
list come through the one filter. The evidence runs and the
pull-request record live in the PR body, not here.

Reviewed read-only against the issue brief, the owner's requirements and the
north star. Evidence run: `uv run pytest tests/test_tricks.py tests/test_match.py
tests/test_cli.py -q` → 70 passed; `uv run ruff check` and `ruff format --check`
on the five changed files → clean; `uv run pyright` → 0 errors.

## Review

### What was checked and found correct

- **Exclusion list matches the ruling exactly, nothing more.**
  `tricks.py:107` builds `CLUSTER_SET_PREFIXES = ("status", "metadata.generation")`
  plus the four sorted `NOISE_METADATA` names (`creationTimestamp`,
  `managedFields`, `resourceVersion`, `uid` from `snapshot.py:36`) — the ruling's
  list and no others. `_under` (`tricks.py:195-197`) matches a path that equals a
  prefix or lies under it dot by dot, so `status.readyReplicas` is out but a
  breaker-owned path that merely contains a segment named `status` mid-path
  (e.g. a ConfigMap key `data.status`) is not. Nothing beyond the ruling is
  excluded; `metadata.generation` is an integer leaf, so no subtree can hide
  under it.
- **No real fault stops being fingerprinted.** A breaker cannot set
  `metadata.generation`; the API raises it on every write. A diff whose only
  Deployment change is that counter means the resource content went back to
  what it was — the recorded m2 attempt-2 confirms the shape: `ad` and
  `currency` carry only `metadata.generation`, with the real faults sitting on
  the Service and env-field changes, which still classify.
- **The classifier never sees `status` or the NOISE_METADATA fields from a
  referee diff** (the report item the ruling asked for): `snapshot.py:157-164`
  `_strip_noise` pops `status` and all four NOISE_METADATA keys before `net_diff`
  ever runs, so live diffs carry only `metadata.generation` of the excluded set.
  The extra exclusions are defense in depth (hand-built diffs in tests and any
  future diff source), and the ruling's required pin exists:
  `tests/test_tricks.py::test_a_status_change_carries_no_fingerprint`.
- **The validation filter is fail-safe in the issue's direction.**
  `match.py:134-135` counts a break only when `validation` is a dict with a
  truthy `passed`; a missing dict or missing key contributes nothing, so an
  unknown or rejected break never uses up a trick. The flag is the referee's own
  output: `match.py:442` always writes `"validation": {"passed": ..., "rules": ...}`
  on every break event, and every break event in `recordings/` (m1 passed=true;
  m2 attempts 1-4 passed=false on `replay_same_failure`) carries it. No recording
  was rewritten and no break that actually reached on-call loses its count: the
  only passed recording, m1, still seeds `misrouted-port:frontend-proxy`.
  A repeat break now also records `passed=false` (referee.py rejects repeats),
  so it drops out of the seen list too — correct, because the original passed
  break that established the trick is already in the list.
- **Both consumers go through the one filter.** `cli.py:344` is the only place
  `fingerprints_seen` is built; the same set feeds the match flow's repeat
  decision (`match.py:429`) and the breaker's prompt list (`agents.py:290-292`,
  via `cli.py:369` and the seeded plan). Fixing `seen_fingerprints` fixes both,
  as the issue required.
- **No ordering assumption in the match flow.** The seen set is computed from
  earlier recordings before the cluster comes up (`cli.py:343-344`, ahead of
  `cluster_up`); the current match's break event is written after
  `validate_break` runs. Nothing reads a recording's own verdict for itself.
- **The tests prove the table rows as written.** Row 1:
  `test_a_changed_and_put_back_deployment_is_only_its_counter_and_stays_a_repeat`
  — `is_repeat(fingerprint_set([wrong_port cart, generation ad 9→10]),
  [fingerprint_set([wrong_port cart])])` is exactly the match flow's shape
  (`match.py:429`) and gives "repeat". Row 2:
  `test_a_generation_only_change_carries_no_fingerprint` — the same
  `metadata.generation` 9→10 pair that misfired as `misrouted-port` before
  (`_port_of(9)` is None, `_port_of(10)` is "10") now gives `frozenset()`.
  Rejected-break test proves both directions: rejected recording contributes
  nothing, passed recording still contributes. Two extra tests pin the exclusion
  for `status` and for a cluster-set field riding along with a real change.
- **Design section 9 matches the code.** `docs/design.md:286-299` states the
  cluster-set exclusion (whole `status` subtree, `metadata.generation`, API
  server bookkeeping, no fingerprint at all, fail-open kept) and
  `docs/design.md:310-313` states the played set is built from passed breaks
  only, for both the repeat rule and the breaker's list. Both match
  `tricks.py` and `match.py` as verified above.
- **Nothing else touched:** `snapshot.py`, the break event's diff, gate files
  and recordings are unchanged; the diff touches only the two source files,
  three test files and the design doc, 133 insertions / 20 deletions.

### Findings

1. **The recording schema gate does not require `validation` on break events** —
  `gates/checks/recording_schema.py:170-173` checks a break event only for a
  diff list. A hand-built or future-writer recording whose break events omit
  `validation` now passes the gate while silently contributing nothing to the
  seen list, so the repeat rule quietly weakens instead of a clear error naming
  the file. Nothing regresses today — the only writer (`match.py:442`) always
  emits the flag and every existing recording has it — so this does not block,
  but the filter's fail-closed unknowns are invisible by design.
  Non-blocking.

2. **Status exclusion is unreachable from referee diffs** — report item, not a
  defect: per `snapshot.py:_strip_noise` the classifier never sees `status` or
  the NOISE_METADATA fields from a real match diff, so only the
  `metadata.generation` exclusion has runtime effect today. The ruling asked
  for this to be stated and the exclusion pinned by a test regardless; both are
  done. Non-blocking (nothing to fix).

### Verdict

Nothing blocks the merge. Two non-blocking findings, both recorded above: the
schema gate's silence on a missing `validation` flag, and the report item the
ruling required about `status` never reaching the classifier from a referee diff.

## Check

Checked each reviewer finding read-only against the code, the tests and a
scratch recording. No file in the repo was modified.
Evidence run: `uv run pytest tests/test_tricks.py tests/test_match.py
tests/test_cli.py -q` → 70 passed in 3.20s.

## Finding 1 — The recording schema gate does not require `validation` on break events

> `gates/checks/recording_schema.py:170-173` checks a break event only for a
> diff list. A hand-built or future-writer recording whose break events omit
> `validation` now passes the gate while silently contributing nothing to the
> seen list, so the repeat rule quietly weakens instead of a clear error naming
> the file. ... Non-blocking.

What I did:

1. Read `gates/checks/recording_schema.py:170-176`: the `break` branch appends
   a problem only when `diff` is not a list; the `validation` key is never
   read.
2. Built a scratch recording (schema event, match event, one break event whose
   diff is a wrong-port change but with no `validation` key) in
   `/tmp/pager-duel/check43/no-validation.jsonl` and ran the gate's
   `check_recording` and `match.seen_fingerprints` on it.

Evidence:

```text
gate problems: []
seen set: frozenset()
```

The gate reports nothing, and the break contributes no fingerprint — the
silent weakening the finding describes, reproduced exactly.

3. Checked the finding's own caveat that nothing regresses today:
   `match.py:442` is the only writer and always emits
   `"validation": {"passed": validation.passed, "rules": validation.rules}`;
   a scan of every `break` event in `recordings/` shows all five carry
   `validation` (m1 `passed=true`; the four m2 attempts `passed=false`),
   matching the review's statement.

Verdict: **CONFIRMED** (non-blocking, as the review itself rated it).

## Finding 2 — Status exclusion is unreachable from referee diffs (report item)

> per `snapshot.py:_strip_noise` the classifier never sees `status` or the
> NOISE_METADATA fields from a real match diff, so only the
> `metadata.generation` exclusion has runtime effect today. The ruling asked
> for this to be stated and the exclusion pinned by a test regardless; both are
> done. Non-blocking (nothing to fix).

What I did:

1. Read `src/pager_duel/snapshot.py:157-164`: `_strip_noise` deep-copies the
   resource, `state.pop("status", None)` and pops all four `NOISE_METADATA`
   keys; `capture` applies it at `snapshot.py:56`, so every `Snapshot` in the
   system is noise-free.
2. Found the diff producers: `rg -n "net_diff|_strip_noise" src/pager_duel/*.py`
   shows `net_diff` has exactly one call site, `match.py:418`, taking its
   `before`/`after` from `capture`. No other code path feeds a diff to the
   classifier.

Evidence: the grep output above plus `snapshot.py:56` (`state =
_strip_noise(resource)`) and `match.py:418` (`diff = net_diff(before, capture(...))`).
A referee-produced diff can therefore carry only `metadata.generation` of the
excluded set; `status` and the four NOISE_METADATA fields never reach the
classifier. The required pin exists and passes:
`tests/test_tricks.py::test_a_status_change_carries_no_fingerprint`
(`fingerprint_set([status 3→0]) == frozenset()`), part of the 70 passed.

Verdict: **CONFIRMED** as a report item; nothing to fix, matching the review.
The ruling's requirement ("say so in the report and pin the exclusion with a
test regardless") is satisfied: design section 9 states it and the test pins it.

## Summary

- Finding 1: CONFIRMED (non-blocking). Gate output `[]` plus empty seen set on
  a validation-less break event.
- Finding 2: CONFIRMED as a report item (nothing to fix). Single `net_diff`
  call site fed only by `_strip_noise`-cleaned captures; the pin test passes.

The review's verdict stands: nothing blocks the merge.

## Response

No blocking findings, so no code changed in response.

Finding 1 — the recording schema gate does not require `validation` on
break events — was CONFIRMED and reproduced by the checker on a scratch
recording. It is addressed per the owner's issue rule: issue #49 carries
the evidence and the fix shape, the gate file is not owner-protected so
the fix is mine to make, and it is queued for its own pull request after
#46. It cannot change any current match's result — the writer
(`play_match`) and every existing recording already comply — so it
blocks nothing that is scheduled.

Finding 2 — the status exclusion is unreachable from referee diffs —
was CONFIRMED as the report item the ruling required: `_strip_noise`
pops `status` and all four NOISE_METADATA keys before `net_diff` sees
them, so only the `metadata.generation` exclusion has runtime effect
today. The exclusions are pinned by test regardless, as the ruling
asked. No action.

The checker added no out-of-scope observations, and re-ran the three
touched test files (70 passed) alongside its reproductions of both
findings.
