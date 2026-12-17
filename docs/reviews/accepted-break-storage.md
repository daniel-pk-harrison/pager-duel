# Review record: accepted-break storage

## Review

Scope: commits `f328bb8` and `1401e2d` on `feat/accepted-break-storage` (the storage half of issue #42, per `.superpowers/sdd/m3/task-7a-brief.md` section 4). Diff: `src/pager_duel/ledger.py` (+46), `tests/test_ledger.py` (+75).

What was checked and found sound:

- SQLite discipline: the new `accepted_breaks` table is created and written with plain statements on the existing autocommit connection (`ledger.py:153-160, 203-207`); no `BEGIN`, no `commit()` — matches the memory note and the `BudgetLedger` precedent on this machine's Python 3.15.0.
- The upsert (`ON CONFLICT(break_key) DO UPDATE SET payload = excluded.payload`) gives the overwrite-on-second-save semantics the brief requires, and a test pins it.
- `break_key` is exactly `f"{break_label}|{breaker_model}"` and is a strict prefix of `match_key`; the join is pinned by `test_break_key_is_stable_and_joins_into_the_match_key`.
- The schema stamp (`{"schema": ACCEPTED_BREAK_SCHEMA, "break": payload}`) fails closed by design: the version is stored with the document, so a future reader can refuse rows it does not know. The literal `1` in the tests is deliberate — a bump must break the test and force a reader decision.
- Nothing in the new code can store or return key material: the payload is caller-built from diff/alert/validation; no key ring or `KEYS_PATH` involvement.
- The save-order docstring (`ledger.py:200-201`) states the required order — save payload before marking done, and a resumed run finding done-without-payload must invent again. That matches the brief and the crash-window reasoning (payload-then-done leaves a benign orphan row that the next save overwrites; the reverse order would leave a trusted gap).
- Invention status reusing `mark_done`/`mark_interrupted`/`status` with a `break_key` is tested (`test_the_invention_status_reuses_the_match_marks`).
- `uv run pytest tests/test_ledger.py::test_an_accepted_break_round_trips_through_the_run_ledger -q` → `1 passed in 0.07s`.
- Reopen behaviour verified by probe (probe file deleted): a fresh `RunLedger` on the same file reads the stored document back, and a state.db written by the pre-table code migrates cleanly via `CREATE TABLE IF NOT EXISTS` — both work today, which is why finding 1 is about the missing pin, not a defect.

### 1. No test pins accepted-break persistence across a reopen — the resume scenario itself

Place: `tests/test_ledger.py:377-423` (the three new accepted-break tests all use a single connection).

Problem: the entire purpose of this storage is that *a later process* — a resumed run — reads back what an earlier run saved. Every existing run-ledger test opens one ledger; the pre-existing `test_run_ledger_marks_survive_a_reopen` (tests/test_ledger.py:195) covers only the `matches` marks, not `accepted_breaks`.

What goes wrong: if a future change makes the new table non-durable (someone flips `autocommit`, moves the table creation behind a condition, or caches reads in-process), a resumed run reads `None` for an accepted break and silently re-invents — spending the hosted budget again and, worse, the run's guarantee that every on-call model faces the identical break quietly dissolves. Nothing fails; the fairness contract just erodes. A probe run during this review confirmed the behaviour is correct today, so this is a missing pin, not a bug.

Blocks: no. One added assertion — reopen the file with a second `RunLedger` and read the document back — closes it.

### 2. A corrupt stored row raises a bare `json.JSONDecodeError` from `accepted_break`

Place: `src/pager_duel/ledger.py:215-218`.

Problem: `accepted_break` casts `json.loads(...)` to `dict[str, Any]` with no guard. The row can only be corrupt through external tampering (the state file is private under `.runs/`), but when it is, a resumed run dies mid-play with a stdlib traceback mentioning "Expecting value", not a message naming the run's state file or the key.

What goes wrong: the resumed run crashes at the worst moment (after invention spend, before the grid) with an error that does not say which file or key is bad, pushing the operator into `sqlite3` by hand. The alternative shapes — return `None` (resumed run re-invents, the documented fail-closed path) or raise a domain `ValueError` naming the path and key — are both defensible; the brief does not pin either, and an unhandled exception is at least fail-closed, never fail-open.

Blocks: no. Decide when the reader lands in the engine PR: either wrap the parse with a naming error or document that `None` on a corrupt row means "invent again". No test covers corrupt rows today.

### 3. A break label containing `|` collides the break-key and match-key namespaces in the `matches` table

Place: `src/pager_duel/ledger.py:133-139` and `162-169` (invention status rides the `matches` table).

Problem: nothing validates that a break label or model name excludes `|`. `break_key("a|b", "c")` and `match_key("a", "b", "c")` are the same string `"a|b|c"`, and both live in the same `matches` table: `mark_done` for that invention would overwrite a real match's status (and `status`/`recording_of` would cross-read them).

What goes wrong: with a break script named to contain a pipe (plan-file break entries and `--break` names are free-form strings; no validator rejects `|` — `parse_run_plan` only checks types, and `load_break` only checks the file exists), one break's invention mark silently rewrites another match's resume state, and a resumed run either skips a match that never ran or replays one that did. In practice labels come from filenames under `breaks/` or the literal `"free"`, and model names are fixed, so the collision needs a deliberate or accidental odd name — which is exactly why a one-line validator or a docstring warning belongs somewhere before task 7b wires the `run` command.

Blocks: no. Cheapest fix when the run command lands: reject `|` in plan break entries and model names, or give inventions their own table.

### 4. "Round-trips through JSON unchanged" holds only for JSON-safe payloads; `net_diff` emits tuples

Place: `src/pager_duel/ledger.py:203-207` (save path) with `src/pager_duel/snapshot.py:11-13` (the `Change` pair contract).

Problem: `Change` values produced by `net_diff` carry `(old, new)` tuples; `snapshot.py` documents that "JSON has no tuples" and that `apply_diff`/`invert_diff` normalise through `_pair`. `json.dumps` silently converts those tuples to arrays, so a caller who hands `save_accepted_break` the raw `invention.diff` gets back a list-paired payload — equal on disk (recordings serialise the same way) but not equal in memory to the original `Invention`.

What goes wrong: in the engine PR, if a resumed run rebuilds an `Invention` from the stored payload and a test or gate compares the copied break event to the invention's *in memory* (not via JSON), tuple-vs-list shows up as a spurious mismatch, or someone "fixes" it by adding tuple coercion inside the ledger — the wrong layer. The ledger cannot enforce JSON-safety on an arbitrary `dict[str, Any]`, so the contract belongs in the `save_accepted_break` docstring ("payload must be JSON-safe; diff pairs come back as lists") or in the engine's serialisation step.

Blocks: no. Worth one sentence in the engine PR's brief or the docstring so the normalisation is deliberate, not discovered.

### 5. The `RunLedger` class docstring no longer describes the class

Place: `src/pager_duel/ledger.py:142-147`.

Problem: the class docstring still says the file holds "which of its planned matches are pending, done, or interrupted"; it now also holds the accepted-break documents and the inventions' statuses. The module and method docstrings are thorough — this one line drifted.

What goes wrong: nothing at runtime; a first-time reader looking for where accepted breaks live would miss it, which matters in a repo whose stated rule is to write for a reader seeing it for the first time.

Blocks: no. One clause added to the existing sentence.

Findings: 5 (blocking: 0)

## Check

Scope: the five findings in `.superpowers/sdd/m3/ledger-review.md`, checked against commits `f328bb8` and `1401e2d` on `feat/accepted-break-storage`.
Method: read the code at each cited place, ran one probe script in `/tmp/pager-duel/` (deleted afterwards), and ran the five relevant pytest cases by name.
No files in the repository were modified.

### Finding 1 — No test pins accepted-break persistence across a reopen

Verdict: CONFIRMED (missing pin, not a defect — as the review itself states).

Evidence:
- The three new tests each build a single `RunLedger` (`tests/test_ledger.py:393, 413, 428`) and never reopen the file.
- The only reopen test, `test_run_ledger_marks_survive_a_reopen` (`tests/test_ledger.py:195-206`), exercises `mark_done`/`status`/`recording_of` on the `matches` table only; it never touches `save_accepted_break`/`accepted_break`.
- The behaviour itself is correct today: my probe saved a document through one `RunLedger`, closed it, opened a second `RunLedger` on the same file, and read the stored document back equal to `{"schema": 1, "break": payload}` (probe output: `reopen reads back: True`).
- So the finding stands as written: the resume scenario has no test pinning it.

### Finding 2 — A corrupt stored row raises a bare `json.JSONDecodeError` from `accepted_break`

Verdict: CONFIRMED.

Evidence:
- `accepted_break` (`src/pager_duel/ledger.py:209-218`) parses with `cast("dict[str, Any]", json.loads(...))` and no guard, exactly as described.
- Probe: I wrote a row whose payload is `not-json{` directly with `sqlite3`, then called `accepted_break` on a fresh `RunLedger`. It raised `json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0)` — no mention of the state file path or the key.
- `grep -i "corrupt\|JSONDecode\|tamper" tests/test_ledger.py` returns nothing, confirming the review's note that no test covers corrupt rows today.

### Finding 3 — A break label containing `|` collides the break-key and match-key namespaces

Verdict: CONFIRMED.

Evidence:
- `break_key` (`src/pager_duel/ledger.py:133-139`) and `match_key` (`:128-130`) are plain f-string joins with no validation of the label or model.
- Probe: `break_key("a|b", "c") == match_key("a", "b", "c")` → `True`, both are the string `'a|b|c'`.
- Invention status rides the same `matches` table (`mark_done`/`status`/`recording_of` take any key string; pinned by `test_the_invention_status_reuses_the_match_marks`).
- Probe of the consequence: `mark_done(match_key("a","b","c"), "recordings/real-match.json")` followed by `mark_done(break_key("a|b","c"), "recordings/invention.json")` writes one row, and `recording_of(match_key("a","b","c"))` then returns `recordings/invention.json` — the real match's resume state is silently rewritten by the invention mark, and the cross-read goes the other way too.
- Nothing upstream rejects `|`: no validator exists on `break_key`/`match_key` or on plan break entries in the current code.

### Finding 4 — "Round-trips through JSON unchanged" holds only for JSON-safe payloads; `net_diff` emits tuples

Verdict: CONFIRMED.

Evidence:
- `net_diff` builds Changes through `_change` (`src/pager_duel/snapshot.py:186-193`), whose `fields` dict holds `(old, new)` **tuples**.
- `snapshot.py:11-13` states it outright: "JSON has no tuples: a (old, new) pair round-trips as a two-element list... The diffs this module produces hold tuples."
- `save_accepted_break` (`src/pager_duel/ledger.py:203-207`) does `json.dumps` with no coercion or docstring caveat.
- Probe: a payload whose diff field is `{"spec.ports.0.targetPort": (8000, 53117)}` comes back from `accepted_break` as `[8000, 53117]` (`is list: True`). Equal on disk, not equal in memory — exactly the mismatch the review describes for a resumed run that compares a rebuilt `Invention` to the original without going through JSON.
- The round-trip test (`tests/test_ledger.py:394-410`) passes because it hand-builds list-paired JSON-safe payloads; it never exercises a `net_diff`-produced Change.

### Finding 5 — The `RunLedger` class docstring no longer describes the class

Verdict: CONFIRMED.

Evidence:
- `src/pager_duel/ledger.py:143-147`: the docstring still reads "One run's state file: which of its planned matches are pending, done, or interrupted" plus the done/interrupted resume sentence. Neither the accepted-break documents nor the invention statuses appear in it.
- The file now also creates the `accepted_breaks` table (`:158-160`) and stores invention-status rows under `break_key`s in `matches`; the module and method docstrings cover this, the class one does not.

### Spot-checks

SQLite discipline (plain statements, autocommit, no explicit BEGIN):
- `grep -i "begin\|commit()\|isolation_level\|execute_script" src/pager_duel/ledger.py` matches only the two discipline comments (`:38`, `:151`).
- Both connections use `sqlite3.connect(path, autocommit=True)` (`:153` for `RunLedger`, same for `BudgetLedger`); the new table creation (`:158-160`) and upsert (`:203-207`) are plain `execute` calls with no `commit()`. Discipline kept.

JSON round-trip faithful for a nested diff:
- `uv run pytest tests/test_ledger.py::test_an_accepted_break_round_trips_through_the_run_ledger ... -q` with the other three new tests and `test_run_ledger_marks_survive_a_reopen` → `5 passed in 0.14s`.
- Probe: a payload with a nested diff list and the stamp reads back byte-equal (`round-trip == stamp+payload: True`), with the caveat of Finding 4 for tuple inputs (equal on disk, list-shaped in memory).

Schema stamp makes a stale document distinguishable:
- The stored document is `{"schema": ACCEPTED_BREAK_SCHEMA, "break": payload}` (`ledger.py:206`).
- Probe: I inserted a row stamped `schema: 99` directly; `accepted_break` returns it with `schema` 99 against the known 1, so a reader comparing to `ACCEPTED_BREAK_SCHEMA` can refuse it. The reader-side refusal does not exist yet (engine PR, task 7b), but the stored data distinguishes the stale row, which is what the commit claims.

### Conclusion

All five findings reproduce as described; none contradicts the brief's section 4 requirements (the brief pins the upsert semantics, JSON-text storage, `None` for unknown keys, and the SQLite discipline — all present and tested). The review's non-blocking calls look right to me: findings 2, 3 and 4 are contract questions for the engine PR that reads and writes these rows, finding 1 is a one-assertion pin, finding 5 is a docstring clause.

Checked: 5 (confirmed: 5, rejected: 0)

## Response

- **F1 (CONFIRMED, non-blocking) — fixed.** New test `test_an_accepted_break_survives_a_reopen`: one `RunLedger` saves the document and marks the invention done, a second opens the same file and reads both back. The behaviour was already correct — the review's own probe confirmed it — so this test is a pin, not a red-first fix, and passed on its first run. Commit f6621d0.
- **F2 (CONFIRMED, non-blocking) — fixed.** `accepted_break` now catches `json.JSONDecodeError` and raises a `ValueError` naming the state file and the `break_key` (`RunLedger` keeps its path). Ruling: a named crash beats returning `None` — `None` would make a resumed run silently re-invent and spend the hosted budget again. New test `test_a_corrupt_stored_row_names_the_file_and_key` was red before the fix — the bare parse error's message, `Expecting value: line 1 column 1 (char 0)`, names neither the file nor the key — and passes after. Commit f6621d0.
- **F3 (CONFIRMED, non-blocking) — contract documented; the validator lands with the run command.** `break_key`'s docstring now states that neither part may contain `|` and that the run command must reject it in plan break entries. Ruling: the collision needs a pipe inside a label or model name, and the one-line validator in the `run` command (task 7b's brief carries the requirement) closes it cheaper than giving inventions a separate table — a schema split would not stop the same name from colliding inside `match_key` itself. Commit f6621d0.
- **F4 (CONFIRMED, non-blocking) — contract documented; the engine-side normalisation lands with its reader.** `save_accepted_break`'s docstring now states the payload must be JSON-safe and that a diff's `(old, new)` pairs come back as lists — the same normalisation the recordings go through, so a rebuild compares like with like. The check's probe confirmed `(8000, 53117)` returning as `[8000, 53117]`. Nothing reads the payload yet; task 7b's brief carries the requirement that the rebuild treats the round-tripped lists as the canonical form. Commit f6621d0.
- **F5 (CONFIRMED, non-blocking) — fixed.** The `RunLedger` class docstring now says the file holds the accepted breaks and that an invention's status rides the same marks under its `break_key`. Commit f6621d0.

Full chain after the fixes: 447 passed, 9 skipped, all four gates pass.
