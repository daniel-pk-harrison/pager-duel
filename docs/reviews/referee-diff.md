# Review record — snapshot and net diff (feat/referee-diff)

Diff reviewed: 7b7f875..d11ee6d (src/pager_duel/snapshot.py, tests/test_snapshot.py).
Task: docs/plans/m1.md Task 5. Reviewer and checker were fresh subagents, run one
after the other; their reports are copied below, with one edit: the checker's
repo path was replaced by "the repo root" to satisfy the no-home-paths rule.

## Review

Reviewer verdict: two blocking findings; the reviewer reproduced both by
running the module.

### Finding 1 — BLOCKING: dotted and numeric dict keys corrupt field paths

Place: `_join`/`_set_path`/`container_for` in src/pager_duel/snapshot.py
(lines 223–310). Field paths join segments with `.` and `_set_path`/
`container_for` re-split on `.`, choosing list-vs-dict by `isdigit()`. Real
Kubernetes resources are full of dict keys containing dots (labels like
`app.kubernetes.io/name`, Helm's `helm.sh/chart`, kubectl's
`kubectl.kubernetes.io/last-applied-configuration` annotation) and ConfigMap
`data` keys may be purely numeric (`8080` is a legal key).

Reproduced by the reviewer:
- Create of a ConfigMap with annotation `kubectl.kubernetes.io/last-applied-configuration`
  → the create Change carries path `metadata.annotations.kubectl.kubernetes.io/last-applied-configuration`;
  applying it produces `{'kubectl': {'kubernetes': {'io/last-applied-configuration': '{}'}}}`
  instead of the flat key. The created resource does not match the recorded one.
- Update of that same annotation → the original flat key keeps the old value
  AND a bogus nested dict is added; the applied state differs from both before
  and after.
- Create with numeric-string `data` keys `{"0": "zero", "8080": "port"}` →
  applying produces a list padded with `None`s ending in `"port"`, not a dict.

Why it matters: creating a resource is a first-class break (the north star's
"bad copy of a service" break creates Deployments/NetworkPolicies that carry
dotted label/annotation keys). Task 10's replay would apply a mangled
resource, so "replaying the recording on a healthy shop causes the same
failure" (Task 6 rule 3) becomes unreliable. Task 7's fingerprints on paths
like `metadata.labels.app.kubernetes.io.name` are also ambiguous. The tests
pass only because every fixture label is dot-free. The property the consumers
need — apply(net_diff(a, b)) reproduces b — does not hold for real captures.
Fix direction suggested: unambiguous segment encoding (e.g. JSON-pointer
style with escaping) or strip metadata.annotations with escaping for the
rest; plus a test with a dotted key.

### Finding 2 — BLOCKING: None sentinel conflates "absent" with "null"

Place: `_diff_value` (lines 228–244) and `apply_diff`/`_set_path` (lines
281–310). A removed dict key yields `(old, None)` and a shrunken list yields
`(item, None)`; `apply_diff` sets `None` instead of deleting the key or
truncating the list.

Reproduced by the reviewer:
- ConfigMap key removal → applied state is `{'mode': 'off', 'extra': None}`
  (a null value where a string is expected — the real API server would reject
  this, so Task 10's undo would crash mid-replay; the fake client silently
  corrupts).
- Env list `[A,B] → [A]` → applied state is `[A, None]`.
- Worst case: a key added by the break, then invert_diff + apply_diff → state
  keeps the key with value None, and net_diff(restored, before) == [] — the
  diff is blind to absent-vs-null, so the "undo restored it" check passes on
  a corrupted state. This weakens Task 6 rule 4 (undo heals) and makes
  test_invert_round_trip's assertion method (empty net_diff) prove a weaker
  property than it reads like.

The brief pins the (old, new) tuple shape but not apply semantics for None;
since Kubernetes specs carry no meaningful nulls, apply_diff can treat a None
new-value as "delete this key / truncate the list here". Reviewer rated
blocking.

### Finding 3 — Non-blocking: apply_diff deletes are unguarded

Lines 155–156. An update of a missing resource raises a clear ValueError
(tested), but a delete of a missing resource goes straight to client.delete
and surfaces a raw KeyError (fake) or NotFound (real client). Asymmetric; a
one-line guard would match the update's behavior. The brief does not pin it.

### Finding 4 — Non-blocking: apply_diff silently reorders its input

Line 139. It sorts by (kind, name) before applying — right for net_diff output
(each key appears once) but would silently reorder a hand-written Task 10
break file that applies two Changes to the same resource in a meaningful
order. Worth a note when Task 10 is built; nothing to change here.

### Finding 5 — Non-blocking: numeric field paths sort lexicographically

`_change` line 213: `env.10` sorts before `env.2`. Output stays byte-stable
(what the brief requires) and Task 7 fingerprints a sorted set of paths, so
this only affects human readability of recordings. No action.

### Deviations from the brief, judged by the reviewer (not findings)

- `test_diff_reports_field_changes_only` narrows both snapshots to
  `Deployment/` keys before diffing. The brief's literal wording is not
  implementable against the brief's own fixtures (the full diff is two
  Changes because they also add a NetworkPolicy). The test's scoping proves
  the same property. Rated acceptable.
- The other four pinned test names exist and prove the pinned behavior;
  `test_capture_lists_only_the_four_kinds` and the extra JSON/round-trip/
  refusal tests are in-scope additions.

### Reviewer checked and found sound

Pinned interfaces (Snapshot/ResourceState shapes, KINDS order, noise removal
matching exactly, Change shape and sort, signatures); determinism (byte-identical
output across insertion orders, verified via json.dumps comparison); JSON
reality (`_pair` single normalization point; both apply and invert accept
tuples and two-element lists; invert∘invert == x after JSON normalization);
create/delete inversion (empty-dict/list leaves handled); plan ticks match;
house rules (stdlib only, no kubernetes import, pyright/ruff/gates clean).

## Check

Checker: independent verification of the reviewer's findings on
src/pager_duel/snapshot.py and tests/test_snapshot.py at HEAD d11ee6d.
Every repro ran against the committed module via `uv run python <script>`
from the repo root, with a dict-backed fake client copied from
tests/test_snapshot.py. Baseline: the committed test
suite passes (`uv run pytest tests/test_snapshot.py -q` → `9 passed in
0.01s`), consistent with the reviewer's note that fixtures are dot-free.

### Finding 1 — BLOCKING: dotted and numeric dict keys corrupt field paths

**Verdict: CONFIRMED** (reproduced exactly, all three claimed cases).

Script `/tmp/pager-duel/check-f1.py` (deleted after the run). Output:

```text
1a create field paths: ['apiVersion', 'data.mode', 'kind', 'metadata.annotations.kubectl.kubernetes.io/last-applied-configuration', 'metadata.name', 'metadata.namespace']
1a expected annotations: {'kubectl.kubernetes.io/last-applied-configuration': '{}'}
1a got annotations:      {'kubectl': {'kubernetes': {'io/last-applied-configuration': '{}'}}}
1a create round-trip holds: False

1b update fields: {'metadata.annotations.kubectl.kubernetes.io/last-applied-configuration': ('{}', '{"x":1}')}
1b annotations after apply: {'kubectl.kubernetes.io/last-applied-configuration': '{}', 'kubectl': {'kubernetes': {'io/last-applied-configuration': '{"x":1}'}}}
1b expected:                {'kubectl.kubernetes.io/last-applied-configuration': '{"x":1}'}

1c create fields: {'apiVersion': (None, 'v1'), 'data.0': (None, 'zero'), 'data.8080': (None, 'port'), ...}
1c data type: list | len: 8081
1c expected data: {'0': 'zero', '8080': 'port'}
1c last element: port
```

One nuance vs the reviewer's wording: in 1c the padded list is 8081 long
(index 8080), so `data` becomes a list of 8081 `None`s ending in `"port"`
— the reviewer's "padded with Nones ending in port" is accurate, the
padding is just large. Mechanism read in the code: `_join` (snapshot.py
lines 171–173) joins with `.`; `_set_path` (229–258) re-splits on `.` and
`_container_for` (224–226) picks list-vs-dict by `isdigit()`, so any dict
key containing a dot is split into nested dicts and any numeric key grows a
list. Real Kubernetes label/annotation keys always contain dots, so this
hits every real capture.

### Finding 2 — BLOCKING: None sentinel conflates "absent" with "null"

**Verdict: CONFIRMED** (reproduced exactly, all three claimed cases).

Script `/tmp/pager-duel/check-f2.py` (deleted after the run). Output:

```text
2a removal fields: {'data.extra': ('keepme', None)}
2a data after apply: {'mode': 'off', 'extra': None}

2b shrink fields: {'spec.template.spec.containers.0.env.1': ({'name': 'B', 'value': '2'}, None)}
2b env after apply: [{'name': 'A', 'value': '1'}, None]

2c diff fields: {'data.extra': (None, 'junk')}
2c state after undo: {'mode': 'off', 'extra': None}
2c equals 'before'?   False
2c net_diff(restored, before): []
```

Code: `_diff_value` (snapshot.py lines 176–192) emits `(old_item, None)`
for a missing dict key or shrunken list item; `apply_diff` (96–102) feeds
that straight to `_set_path`, which writes `None` instead of deleting or
truncating. The worst case (2c) reproduces: after invert+apply the key
survives as `None`, the state differs from `before`, yet
`net_diff(restored, before)` is empty because both sides read `.get(key)`
as `None` — the round-trip check is blind to the corruption, exactly as
the reviewer described.

### Finding 3 — Non-blocking: apply_diff deletes are unguarded

**Verdict: CONFIRMED.**

Script `/tmp/pager-duel/check-f345.py` (deleted after the run). Output:

```text
F3: delete of missing resource raised KeyError: 'ghost'
F3: update of missing resource raised ValueError: cannot update ConfigMap/ghost: it does not exist in shop
```

Code: the update branch guards with `if current is None: raise ValueError`
(snapshot.py lines 97–99, tested at tests/test_snapshot.py lines
226–236); the delete branch (lines 103–104) calls `client.delete`
unguarded, so the fake raises a raw `KeyError` and the real client would
surface `NotFound`. The asymmetry is real. (The finding cites lines
155–156; the delete branch is at 103–104 in the committed file — the line
numbers look like diff positions, but the described behavior is exactly
right.)

### Finding 4 — Non-blocking: apply_diff silently reorders its input

**Verdict: REJECTED.**

The sort at snapshot.py line 87 is real, and cross-resource order does
change, but the specific harm the reviewer claims — reordering two Changes
to the *same* resource — does not occur: Python's `sorted()` is stable, so
Changes with equal `(kind, name)` keep their input order.

Script `/tmp/pager-duel/check-f345.py`. Output:

```text
F4: same-resource apply order: [('ConfigMap', 'flags'), ('ConfigMap', 'flags')] | final: {'mode': 'on2'}
F4: cross-resource apply order: [('Deployment', 'app'), ('Service', 'web')]
```

The same-resource case: a hand-written file `[u1: data.mode off→on,
u2: data.mode on→on2]` is applied in input order (final value `on2`,
which only holds if u1 ran before u2). The cross-resource reorder does
happen (input listed Service first, Deployment applied first), but each
Change reads and writes only its own resource, so cross-resource order
cannot change the outcome — there is no scenario in which the sort
corrupts a hand-written break file. The reviewer's "worth a note when
Task 10 is built" is harmless, but the finding as stated is wrong.

### Finding 5 — Non-blocking: numeric field paths sort lexicographically

**Verdict: CONFIRMED** (and the reviewer's own "no action" judgment is
right).

`_change` (snapshot.py line 161) sorts fields by path string. Script
`/tmp/pager-duel/check-f345.py`:

```text
F5: emitted env paths in order: ['spec.template.spec.containers.0.env.10.value', 'spec.template.spec.containers.0.env.2.value']
```

`env.10` does sort before `env.2`. Output stays byte-stable (the brief's
requirement), `_set_path` parses `"10"` with `int(part)` correctly, and the
only effect is human readability of recordings.

### Deviations from the brief, judged by the reviewer

**Verdict: the reviewer's adjudication is fair.**

Verified the load-bearing claim with `/tmp/pager-duel/check-f345.py`:

```text
Deviation: full diff op count: 2 [('update', 'Deployment', 'frontend'), ('create', 'NetworkPolicy', 'deny-all')]
```

The healthy→broken fixtures the module's own tests use differ in two
resources, so a literal "one update Change with that field, nothing else"
against the full snapshot is impossible; `test_diff_reports_field_changes_only`
narrowing to `Deployment/` keys proves the same property (exactly one
update Change, `fields == {ENV_PATH: ("false", "true")}`) for the resource
whose env changed. All five pinned test names exist in
tests/test_snapshot.py, and `test_capture_lists_only_the_four_kinds` plus
the JSON/round-trip/refusal tests are in-scope additions. Acceptable.

### Overall verdict

- Blocking findings: 2 of 2 CONFIRMED (Finding 1 and Finding 2), 0 rejected.
- Non-blocking: Finding 3 CONFIRMED, Finding 4 REJECTED (stable sort
  preserves same-resource input order; the claimed corruption cannot
  happen), Finding 5 CONFIRMED with the reviewer's own "no action" stance.
- Deviations adjudication: fair, verified.
- Fix direction, Finding 1: sound — the `.`-joined path with `isdigit()`
  segment typing is fundamentally ambiguous for real Kubernetes keys, so
  an unambiguous segment encoding (escaping or JSON-pointer style) is the
  right level to fix it; a dotted-key test is the missing regression cover.
- Fix direction, Finding 2: sound — the repros show `None` is only ever
  emitted as the absent-side sentinel (create old, delete new), and
  Kubernetes specs carry no meaningful nulls, so treating a `None` new
  value as delete-key/truncate-list in `apply_diff` resolves the
  conflation without touching the pinned `(old, new)` tuple shape; it also
  makes the empty-`net_diff` round-trip assertion prove the stronger
  property.

## Response

Both blocking findings confirmed; both fixed test-first. Eight new tests
were added to tests/test_snapshot.py before the module changed; all eight
failed against the committed code and pass against the fix:

```text
FAILED tests/test_snapshot.py::test_dotted_annotation_key_round_trips
FAILED tests/test_snapshot.py::test_dotted_annotation_key_update_round_trips
FAILED tests/test_snapshot.py::test_numeric_data_keys_round_trip
FAILED tests/test_snapshot.py::test_removed_key_is_deleted_not_nulled
FAILED tests/test_snapshot.py::test_shrunk_list_is_truncated_not_nulled
FAILED tests/test_snapshot.py::test_added_key_inverted_restores_absence
FAILED tests/test_snapshot.py::test_delete_of_a_missing_resource_is_refused
FAILED tests/test_snapshot.py::test_capture_strips_null_values
8 failed, 9 passed in 0.09s
```

### Finding 1 — fixed: unambiguous segment encoding

The dotted path format is kept (Task 7's pinned fingerprint example
`spec.template.spec.containers.0.resources.limits.cpu` has no dotted or
all-digit segments and is unchanged; the `ENV_PATH` test passes untouched).
Segments are now encoded unambiguously:

- `_join` escapes each dict-key segment: `\` → `\\`, `.` → `\.`, `"` → `\"`;
  an all-digit key is wrapped in double quotes (`"8080"`), so it can never
  be mistaken for a list index when the path is rebuilt.
- `_split_first` splits at the first unescaped dot; `_unescape` decodes a
  segment back to its key; `_set_path` and the new `_del_path` decode
  segments before using them. `_container_for` needs no change: a quoted
  segment is never `isdigit()`.
- A hand-written path with a bare numeric segment on a dict node, or a
  quoted segment on a list node, raises a clear ValueError (`_index_for`).

Tests: `test_dotted_annotation_key_round_trips` (create),
`test_dotted_annotation_key_update_round_trips` (update),
`test_numeric_data_keys_round_trip` (create). Before the fix the first two
produced `{'kubectl': {'kubernetes': {...}}}` instead of the flat annotation
key and the third produced a list of 8081 `None`s ending in `"port"`; all
three now round-trip exactly.

### Finding 2 — fixed: None means absent, and apply deletes

- `apply_diff` now treats a `None` new value as a delete: `_del_path`
  removes the dict key (`pop`, absent key is a no-op) or truncates the list
  from the index (`del container[index:]`). Truncation, not single-item
  removal, is what makes multi-index shrinkage round-trip under sorted
  field iteration: the first cut lands the list on its new length, later
  cuts find nothing to cut. A path continuing past a list index descends
  into that element (removing a key from an env entry).
- `capture` strips every null (`_without_nulls` in `_strip_noise`): null
  dict values and null list items never enter a snapshot, so `None` in a
  Change pair can only mean "absent". Kubernetes specs carry no meaningful
  nulls; the rule is written into the module docstring for Task 10's replay.
- `net_diff` needed no change: with null-free snapshots, `.get(key)`
  returning None already means absent.

Tests: `test_removed_key_is_deleted_not_nulled` (before: applied state kept
`'extra': None`), `test_shrunk_list_is_truncated_not_nulled` (before:
`[A, None]`; covers both a one-step and a three-step shrink),
`test_added_key_inverted_restores_absence` (before: the inverted undo left
`'junk': None` and the empty-net_diff check passed on the corrupted state),
`test_capture_strips_null_values` (the invariant). The round-trip
assertion method now proves the stronger property the checker described.

### Finding 3 — fixed: delete of a missing resource is refused

The delete branch now checks `client.get` first and raises
`ValueError("cannot delete <kind>/<name>: it does not exist in <namespace>")`
— symmetric with the update branch. Test:
`test_delete_of_a_missing_resource_is_refused` (before: raw `KeyError` from
the fake client; `pytest.raises(ValueError)` failed). Ruling: refuse rather
than no-op — a delete of an absent resource means the live state diverged
from what the Change expects, and both replay (Task 10) and undo (Task 6
rule 4) apply Changes once to a known state, where loud failure is the
correct referee behavior.

### Finding 4 — not fixed: rejected by the checker

The checker proved `sorted()` is stable, so same-resource Changes keep input
order, and cross-resource reordering cannot change outcomes (each Change
touches only its own resource). Evidence in the Check section. No note
needed in Task 10 beyond what the checker recorded.

### Finding 5 — not fixed: no action, confirmed

Lexicographic ordering of numeric indices (`env.10` before `env.2`) keeps
output byte-stable — the brief's actual requirement — and Task 7 fingerprints
a sorted set of paths, so order does not affect matching. Only human
readability of recordings is affected. The checker verified the reviewer's
own "no action" stance.

### Deviation — no action

The reviewer's adjudication of `test_diff_reports_field_changes_only` was
verified fair by the checker (the brief's own fixtures make the literal
wording unimplementable; the scoped test proves the same property).

### Verification

```text
uv run pytest tests/test_snapshot.py -q   → 17 passed in 0.02s
uv run pytest --ignore=tests/cluster -q   → 162 passed in 26.28s
uv run ruff format . / ruff check .       → 39 files left unchanged / All checks passed!
uv run pyright                            → 0 errors, 0 warnings, 0 informations
uv run python gates/run.py                → exit 0
```

Two intermediate failures during the fix were caught by the new tests and
fixed before the record: a three-way unpack of the two-value `_split_first`,
and an over-strict `_del_path` guard that rejected descending through a list
index (removing a key from an env entry is a legitimate delete path).