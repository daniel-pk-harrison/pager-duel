# Review record — the match recording (feat/recording, dbd50af..a0ea07f + fix)

Two fresh subagents, one after the other: a reviewer read the diff against the
north star, the task brief and the design; a checker then tested each finding
and reproduced what it could. Neither saw the implementer's reasoning.

## Review

Ran everything: `uv run pytest tests/test_recording.py -v` → 4 passed;
`uv run pyright` → "0 errors, 0 warnings, 0 informations"; `uv run python
gates/run.py` → exit 0. All four brief tests exist with the required semantics,
and the interface matches exactly (`append_event(path: Path, event: Event) ->
None`, `read_events(path: Path) -> list[Event]`, `SCHEMA_VERSION = 1`, schema
line = version + writer version, stdlib only, `sort_keys=True`, flush per
write). Event names in the tests (`match`, `steps`, `verdict`) are all valid
design §12 names.

### Findings, most severe first

**1. BLOCKING — Appending after a truncated last line silently destroys the
next event.** `src/pager_duel/recording.py:21-25`. The module acknowledges
truncated lines on read (`read_events` skips them; the brief's own
`test_partial_last_line_is_ignored` exists), but `append_event` never checks
whether the file ends with a newline. Reproduced: file ends with fragment
`{"type": "steps", "ts":`, then one `append_event` call — the fragment and the
new event merge into one unparseable line, the new event is lost from every
future read, and the corruption is never repaired. A multi-KB event (a `break`
diff, a `steps` event with tool results) is not guaranteed to survive a machine
crash atomically, so this is exactly the crash-resume scenario: north star
section 3 requires runs that can be "stopped, resumed and left alone overnight",
and the first event written after resuming into the same recording disappears.
The design (section 13) says interrupted matches replay from scratch but does
not say the file is rotated, and the north star requires publishing abandoned
matches, so deleting the file is not an obvious orchestrator answer — the
module offers nothing either way. The fix is small: if the file is non-empty
and does not end with `\n`, write a `\n` before the event (this also subsumes
the `tell() == 0` check for a zero-byte file). Per AGENTS.md the fix needs a
test that fails first: append after truncation, assert the next event reads
back. Caveat for the check step: the brief's own test list does not cover this
case, so an argument that it is out of task scope is possible — but it
contradicts the module's stated purpose in its own docstring and brief ("a
truncated last line is ignored" is only half the story).

**2. Non-blocking — the event contract is documented but not enforced
anywhere.** The brief defines `Event` as requiring `"type"` (one of `schema`,
`match`, `health`, `break`, `steps`, `checks`, `verdict`, `cost`) and `"ts"`.
`append_event` accepts anything JSON-serializable, and the module exports no
list of the allowed type names. A typo'd event type is written happily and only
surfaces when a later consumer (`results.py`, `site.py`, verdict
recomputation, the schema-validator gate design section 17 plans) cannot find
an event. Enforcement is planned downstream, so this is not a violation — but
exporting the name list now would give the gate and the consumers one source of
truth instead of three copies.

**3. Non-blocking — `WRITER_VERSION = "0.1.0"` (line 10) hand-duplicates the
`pyproject.toml` version.** When the package version bumps, either the schema
line keeps claiming the old writer version or someone updates one copy and not
the other. The writer version's whole job is making schema drift detectable in
committed recordings, so it should come from
`importlib.metadata.version("pager-duel")`, or at minimum a test should assert
the two agree.

**4. Informational — `flush()` without `fsync()`** matches the brief exactly
("flush after each write"), so no action against the brief. A process crash
loses nothing; only a machine/power crash can lose the last line — which is
precisely the truncated-line state finding 1 compounds.

### Checked and found sound

- Schema-line contract: written once, first line, never rewritten on append
  (`test_schema_line_is_written_once`); `handle.tell()` in append mode
  correctly reports file size, and a pre-existing zero-byte file receives the
  schema on first append.
- Truncated last line is skipped on read, as the brief requires (verified by
  running the test, and by reading the raw file in the reviewer's repro).
- One line per event: `json.dumps` escapes embedded newlines, so an event can
  never span lines.
- Parent-directory creation, UTF-8, `sort_keys=True` round-trip equality all
  behave.
- `type Event = dict[str, Any]` needs Python ≥ 3.12; `pyproject.toml` requires
  ≥ 3.15 and `pyrightconfig.json` pins 3.15 — fine.
- No contradiction with the north star or design section 12 on event names,
  JSONL format, or the `recordings/` convention (the module is path-agnostic;
  the folder convention lives with callers, which is right).
- Gate scripts and strict types pass on the committed tree.

## Check

**Finding 1 — CONFIRMED.** Reproduced exactly as claimed. A throwaway script
wrote a valid event via `append_event`, wrote the fragment `{"type": "steps",
"ts":` with no trailing newline (simulating a crash mid-write), then called
`append_event` once more: the raw file showed the fragment and the new event
merged into one line, `read_events` returned only schema + match, the new event
was absent. A second script confirmed the corruption is never repaired
(repeated reads identical; later appends survive as their own lines). Exactly
one event — the first written after resuming into the same file — is lost.
Root cause verified: `recording.py:21-24` opens in append mode and writes
without ever checking whether the file ends with a newline; the `tell() == 0`
check only detects a brand-new file.

On the scope tension: the brief's test `test_partial_last_line_is_ignored`
reads after truncation only — it never appends after a truncated last line, so
the reviewer's caveat is accurate. The plan's hazard list requires only that "a
match interrupted mid-write must leave a readable recording (… partial last
line ignored)" — the recording *is* readable; the fragment is skipped. The plan
does not mandate the fix. Design sections 12/13 say append-only and "an
interrupted match is replayed from scratch" but say nothing about rotating or
repairing the file. North star line 51 requires runs "stopped, resumed and left
alone overnight" and line 169 requires publishing abandoned matches — both
accurate citations. The brief neither mandates nor excludes the fix; whether it
blocks is the response step's call, but the finding describes true behavior of
this PR's code.

**Finding 2 — CONFIRMED as factually accurate.** `append_event` performs no
validation; the module exports no allowed-type list; the brief defines the
names only as prose. But the recording-schema gate is owned by Task 15
(`gates/checks/recording_schema.py`), and Task 1's brief contains no validation
step — a real gap, scoped to a later task. The reviewer's own NON-BLOCKING
label fits.

**Finding 3 — CONFIRMED as factually accurate.** `recording.py:10` hardcodes
`WRITER_VERSION = "0.1.0"`; `pyproject.toml:3` has `version = "0.1.0"`;
`rg` finds no `importlib.metadata` usage and nothing asserting the two agree,
so drift would go undetected today. The brief specifies the schema line carries
"the writer's version" but does not pin its source — not a brief violation, a
maintenance observation.

**Finding 4 — CONFIRMED** (accurate, informational, matches the brief: "flush
after each write", `recording.py:25`, no fsync).

Supporting checks: `uv run pytest tests/test_recording.py -v` — 4 passed;
`uv run pyright` — 0 errors, 0 warnings.

**Overall verdict:** Finding 1 is reproduced and is the only blocking
candidate; Findings 2 and 3 are accurate but scoped to later tasks or
maintenance; Finding 4 is informational.

## Response

**Finding 1 — fixed** (commit `fix(recording): recover from a truncated last
line before appending`). Test-first, per AGENTS.md: `test_append_after_truncated_line_recovers`
(append an event, write a truncated fragment with no newline, append again,
assert all events read back) failed before the fix with
`IndexError: list index out of range` at `assert lines[2] == STEPS` — the
merged line lost the event, exactly the reproduced behavior. The fix probes the
file's last byte before appending and writes a newline when the file is
non-empty and does not end with one, so a crash-left fragment becomes its own
unparseable line (skipped on read) and the next event survives. After the fix:
`uv run pytest tests/test_recording.py -v` → 5 passed; full fast suite
`uv run pytest --ignore=tests/cluster -q` → 130 passed; `uv run ruff format`,
`uv run ruff check`, `uv run pyright` → 0 errors; `uv run python gates/run.py`
→ exit 0.

**Finding 3 — fixed** in the same commit: `WRITER_VERSION = version("pager-duel")`
from `importlib.metadata`, so the schema line can never drift from
`pyproject.toml`. The schema line's value is unchanged ("0.1.0").

**Finding 2 — not fixed here, deferred to Task 15 with a reason.** The plan
assigns event-contract enforcement to the `recording_schema` gate (Task 15),
which is the natural single source of truth for the allowed type names. Adding
an unused export in Task 1 would create a second copy until Task 15 lands, and
the plan's interface for Task 15 does not yet consume one. Task 15's brief will
say where the list lives.

**Finding 4 — no action**, matching the brief; the truncation recovery above
covers the crash state it compounds.