# Review record: repeat-free-break

The review loop for milestone 5 task 2 (let a run plan repeat the free break), run on branch
fix/repeat-free-break (commits db6de49 and bec891b, against main at 77714a9). The reviewer
got the diff, the north star and the task brief; the checker reproduced the finding against
the code; the response maps the confirmed finding to its fix.

## Review


Reviewed: `77714a9..db6de49` (one commit, `fix(cli): let a run plan repeat the free break`),
against the Task 2 brief and the binding ruling carried from `docs/plans/m5.md`.

### What was checked

- The guard change in `src/pager_duel/cli.py:716-727` against the ruling: only exact `free`
  entries are exempt (`named = [entry for entry in breaks if entry != "free"]`), so repeated
  scripted entries are still refused with the byte-identical existing error. A scripted entry can
  never be exempt by naming: `free` is not a legal script name because the entry loop in
  `_run_entries` (cli.py:785) treats the exact string `free` as a free entry before any script
  lookup.
- Validation order unchanged: `_refuse_duplicate_breaks` still runs first in `_run_entries`
  (cli.py:753), before model resolution, the pipe checks and the script-existence checks.
  Label composition (`free-{free_count}`, cli.py:789) and the breaker cycle
  (`breaker_specs[free_count % len(breaker_specs)]`, cli.py:786) are untouched.
- Ledger-key soundness of the exemption: free entries' keys are `free-<position>|<breaker>`,
  distinct by position, and a script named like a free position is still caught by the unchanged
  `_refuse_colliding_labels` (cli.py:730, existing test at tests/test_cli.py covers it).
- The diff matches the review package exactly: 9 lines in `cli.py`, 48 added in `tests/test_cli.py`,
  nothing else. `git status --short` was clean before the review.
- The report's claims, re-run locally:
  - `uv run pytest tests/test_cli.py -q` — 90 passed in 4.48s.
  - `uv run pytest --ignore=tests/cluster -q` — 539 passed, 9 skipped in 49.93s (baseline 537 +
    the 2 new tests, matching the report).
  - `uv run ruff check .` — All checks passed. `uv run ruff format --check .` — 154 files already
    formatted. `uv run pyright` — 0 errors, 0 warnings, 0 informations.
  - `uv run python gates/run.py` — all four gates ran with no failure output.
- Red-before-green: not re-run against the parent commit (that would mean moving the checkout).
  Verified by reading the old guard: `len(set(breaks)) != len(breaks)` refuses
  `["free", "free"]`, so the new repeat-free test would fail with exit 1 exactly as the report's
  quoted output shows. The repeated-scripted refusal side was red-free before the change too, as
  the report states.
- The report's two concerns: the 20-inventions-in-one-run point is a plan-file concern, not a code
  one, and the colliding-label refusal is confirmed unchanged and tested.

### Findings

1. `tests/test_cli.py` — `test_a_repeated_free_entry_plays_again_under_its_own_label` reuses the
   `_accepted_invention` fixture (tests/test_cli.py:1102), whose `event` hardcodes
   `"break": "free-0"` for both inventions. `cmd_run` writes `invention.event` into the match
   record (src/pager_duel/cli.py:863), so the fake mislabels the second entry's event as `free-0`.
   What goes wrong: nothing today — the test asserts ledger keys and breaker models, never the
   event label, and the assertions pass (verified: 90 passed). But the fixture is inaccurate for
   this test's scenario, and a future assertion that trusted the event label would test the fake
   instead of the code. This is a test-fidelity preference the plan does not mandate.
   **Not blocking.**

No other findings. The guard change does exactly what the ruling mandates: repeated `free` is
accepted with per-position labels and the existing cycle, repeated scripted entries stay refused
with the same error, and every other check keeps its order.

Verdict: APPROVE

## Check


Checked the reviewer's single finding (verdict was APPROVE; the finding is non-blocking).

### Finding 1 — fixture mislabels the second entry's event

The finding: `test_a_repeated_free_entry_plays_again_under_its_own_label` reuses the
`_accepted_invention` fixture (tests/test_cli.py:1102), whose `event` hardcodes
`"break": "free-0"` for both inventions. `cmd_run` writes `invention.event` into the match
record (src/pager_duel/cli.py:863), so the fake mislabels the second entry's event as `free-0`.
Nothing goes wrong today (the test never asserts the event label); it is a test-fidelity
preference, not blocking.

### Verdict: CONFIRMED

Every element of the finding checks out against the code:

1. The fixture hardcodes the label. `tests/test_cli.py:1115` —
   `event={"type": "break", "break": "free-0", "repeats": False}` — is the only event the
   fixture ever produces, for every caller.
2. The test calls the fake for both free entries. `tests/test_cli.py:1824-1826` — `fake_invent`
   returns `_accepted_invention(...)` unconditionally, so the `free-1` entry gets an invention
   whose event says `free-0`.
3. The event is stored verbatim. `src/pager_duel/cli.py:1048` —
   `ctx.run_ledger.save_accepted_break(key, _invention_payload(invented))` — and
   `_invention_payload` copies `"event": invention.event` unchanged (cli.py:863). So under the
   plan of this test, the accepted-break document stored for ledger key `free-1|SECOND_LOCAL_MODEL`
   carries an event labelled `free-0`.
4. Real code would not do that. `cli.py` calls `match.invent_break(played, break_label=entry.label, ...)`
   and `invent_break` builds its event as `"break": break_label` (src/pager_duel/match.py:487-488),
   so a real `free-1` entry stores `"break": "free-1"`. The fixture diverges from the code under
   test exactly as the finding says.
5. No assertion today trusts the event label. The test asserts only the breaker-model cycle
   (`[plan.breaker_model for plan in invented] == [cli.LOCAL_MODEL, cli.SECOND_LOCAL_MODEL]`,
   tests/test_cli.py:1836) and the ledger statuses `break_key("free-0", ...)` /
   `break_key("free-1", ...)` (tests/test_cli.py:1842-1843); ledger keys are composed from the
   entry label, not the event, so the mislabel is invisible to the assertions.

### Evidence

- `uv run pytest tests/test_cli.py -q -k "repeated_free_entry_plays_again or repeated_scripted_break"`
  — `2 passed, 88 deselected in 0.72s`: both new tests pass with the fixture as written,
  confirming "nothing goes wrong today".
- `uv run pytest tests/test_cli.py -q` — `90 passed in 4.49s`, matching the review's count.
- Code read: tests/test_cli.py:1102-1119 (fixture), tests/test_cli.py:1814-1845 (the test),
  src/pager_duel/cli.py:849-866 (`_invention_payload`), cli.py:1048 (store site),
  src/pager_duel/match.py:485-495 (real event takes `break_label`).

The finding is accurate: the fixture is inaccurate for this test's scenario, and a future
assertion that trusted the stored event label would test the fake instead of the code. It is a
test-fidelity improvement, not a defect in the shipped behavior.

## Response

The reviewer's verdict was APPROVE with one non-blocking finding; the checker CONFIRMED it. It is fixed rather than documented, because the fix is small and the test's name promises what its fixture undercut.

**Finding 1 (confirmed, non-blocking): the reused `_accepted_invention` fixture hardcodes `"break": "free-0"` in its event, so the repeated-free test's fake mislabels the second entry's invention.** Fixed in commit bec891b: the fixture takes a `break_label` parameter (default `"free-0"`, so the eight other call sites are unchanged) and the repeated-free test passes the label the run command actually sends — `kwargs["break_label"]`, matching the real `invent_break`, which emits the event with the entry's own `break_label` (cli.py passes `entry.label`). Test-only change: no behaviour change, so the test-first rule does not apply; `tests/test_cli.py` runs 90 passed after the fix, with ruff and pyright clean on the file.

The record joins this response, the review and the check sections in `docs/reviews/repeat-free-break.md`.

