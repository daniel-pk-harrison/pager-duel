# Review record: budget-ledger-threads

The review loop for the one-commit fix that milestone 3's first hosted run forced: a match
plays its agents in a thread pool, and the budget ledger's single SQLite connection was made
on the main thread, so the first hosted call died with sqlite3.ProgrammingError. The fix
serves the connection from any thread under a lock, with a test that failed first.

A fresh subagent reviewed the diff (main...HEAD) against the north star and task 8 of the
milestone 3 plan; a second fresh subagent tested each finding and reproduced it where it
could. Neither saw the controller's reasoning. Their reports follow as written, headings
demoted to fit this record, then the response.

## Review


Scope: the brief at `.superpowers/sdd/m3/budget-threads-brief.md` and the package at
`.superpowers/sdd/m3/budget-threads-package.md` (one commit, `src/pager_duel/ledger.py`
and `tests/test_ledger.py`), against `docs/north-star.md` and task 8 of `docs/plans/m3.md`,
plus the surrounding code the brief names: `src/pager_duel/models.py` (`HostedAdapter.complete`,
`_post_with_retries`), `src/pager_duel/agents.py` (`call_model`), `src/pager_duel/cli.py`
(ledger call sites), `src/pager_duel/match.py` (how the sides play) and `src/pager_duel/tools.py`.

### What was checked and how

- **The crash mechanism reproduces and the fix removes it.** A scratch script
  (deleted after use) built a connection the old way (`autocommit=True`, no
  `check_same_thread=False`) on the main thread and read it from a pool thread: it raised
  `sqlite3.ProgrammingError: SQLite objects created in a thread can only be used in that
  same thread` — the exact error from the crash. The current `BudgetLedger` served the same
  pattern from a two-worker pool, including a write from a worker thread
  (`commit(0.25)` moved the total 1.5 → 1.75).
- **The test fails first, as task 8's rule demands.** Running the new test against the
  pre-fix tree (`git archive main`, new test copied in, pre-fix `src` on `PYTHONPATH`):
  `1 failed` with the same `sqlite3.ProgrammingError` from `committed_usd`.
  On the reviewed tree: `41 passed` for `tests/test_ledger.py`.
- **Lock coverage of every statement on the shared connection.** Every statement that
  touches `self._conn` in `BudgetLedger` now runs under `self._lock`: both `CREATE TABLE`
  statements in `__init__` (ledger.py:45-51), `committed_usd` (:55-56), `commit` (:71-72),
  `note_key_switch` (:80-81), `key_switches` (:85-86) and `close` (:91-92). That is every
  `_conn` use in the class. `remaining_usd`, `fits` and `at_margin` compose
  `committed_usd` and take the lock exactly once per call, so the plain (non-reentrant)
  lock cannot deadlock. `close()` takes the lock, so it serializes against in-flight
  statements; the flows close only after the agents have stopped.
- **The repo for the same flaw on paths this fix's flows reach.**
  `RunLedger` (ledger.py:170) has the same single-connection shape with no lock and no
  `check_same_thread`, but every call site is main-thread CLI code between matches
  (`cli.py:901-1004`, `1114-1122`, `1217`); no agent executor thread touches it.
  `tools.py:509` runs tool handlers with `asyncio.to_thread`, and the handlers touch the
  cluster only, never a ledger. `recording.py` writes JSONL files, no SQLite. No other
  `sqlite3.connect` exists outside `ledger.py` and one test. Verdict: no unfixed instance
  of the flaw on these paths.
- **The threading claim is accurate.** `agents.py:233` defines `call_model` as a plain
  function node; LangGraph runs synchronous nodes in a thread-pool executor under
  `ainvoke` (agents.py:207), which is why the ledger was first touched off its creating
  thread. `match.py` plays breaker then on-call, awaited one at a time (:459-460, :522-525),
  and `cli.py` plays matches sequentially, so today only one thread touches the ledger at
  a time — the crash was about thread identity, not concurrency.
- **Gates on the changed files.** `uv run pytest --ignore=tests/cluster -q`:
  `492 passed, 9 skipped`. `ruff format --check` and `ruff check` on both changed files:
  clean. `pyright` on both: `0 errors, 0 warnings`.

### Findings

### 1. The test pins cross-thread reads but not cross-thread writes

- **Place:** `tests/test_ledger.py:152-170` (`test_the_budget_ledger_serves_the_threads_that_play_the_match`);
  relates to `src/pager_duel/ledger.py:71-72` (`commit`) and `:80-81` (`note_key_switch`).
- **Problem:** The test submits only the read methods (`committed_usd`, `at_margin`,
  `key_switches`, `fits`) to the pool; its `commit` and `note_key_switch` calls run on the
  main thread, as in every other test in the file. The real path that crashed also *writes*
  from the worker thread: `HostedAdapter.complete` calls `budget.commit` inside `call_model`
  (models.py:545-546), which the executor runs.
- **What goes wrong:** A future change that drops the lock around `commit` or
  `note_key_switch` — or removes `check_same_thread=False`'s protection by moving writes to
  a cursor made elsewhere — would still pass this test, and the next hosted run would die
  the same way on the first committed call rather than the first read. (The scratch repro
  confirms writes from a pool thread work today, so nothing is broken now; this is about
  what the test fails to pin.)
- **Blocks merge:** No. The fix is correct for reads and writes; only the test's coverage
  is short. One added line (`pool.submit(led.commit, ...).result()` plus a total assertion)
  would close it; worth doing in this PR or the next ledger touch, not worth holding the
  run for.

### 2. KeyRing's index is mutated from the same worker threads, without a lock

- **Place:** `src/pager_duel/ledger.py:131-137` (`KeyRing.note_failure`, `self._index += 1`)
  and `:125-129` (`current_key`); callers `models.py:566` and `:579`.
- **Problem:** The fix made the ledger safe to serve from the threads that play, but the
  key ring riding the same path (`_active_key` per attempt, `note_failure` on 401/credit
  failures) still reads and increments a plain `int` with no synchronization. It is
  `note_key_switch` that got the lock; the decision it feeds did not.
- **What goes wrong:** Only if two threads ever fail a hosted key at the same time: the
  read-modify-write can lose an increment and skip a key, and `current_key` can hand one
  thread a key another thread has already marked failed. Today this is unreachable —
  `match.py` awaits the breaker's run before the on-call's, and runs play matches
  sequentially, so exactly one thread touches the ring at a time — which is also why this
  fix's crash never came from here.
- **Blocks merge:** No. Decision recorded: not fixed in this PR because the race has no
  reachable path in the current flows and task 8 says fix the exposed bug small. If a
  future change plays both hosted sides concurrently, the ring needs the same treatment
  first.

### Decisions made without asking

- Classified findings 1 and 2 as non-blocking: neither breaks the current flows, and task
  8's rule is to fix the product bug the run exposed, small, before the milestone continues.
- Treated "verify the test failed first" as satisfied by running the new test against the
  extracted `main` tree, since re-editing the repo to demonstrate it was out of bounds.

RESULT: 2 findings, 0 blocking

## Check


Verified the two findings of `budget-threads-review.md` against the current tree.
Method: read the code in place (`ledger.py`, `models.py`, `agents.py`, `match.py`, `cli.py`),
ran `uv run pytest tests/test_ledger.py tests/test_cli.py -q` on the tree as it stands
(116 passed in 2.45s), and ran one mutation experiment on a scratch copy under
`/tmp/pager-duel/` (deleted by full path afterwards; no repo file touched, `git status` clean).

### Finding 1 — the test pins cross-thread reads but not cross-thread writes

Place: `tests/test_ledger.py` (`test_the_budget_ledger_serves_the_threads_that_play_the_match`),
relating to `commit` (ledger.py:71-72) and `note_key_switch` (ledger.py:80-81).

**Verdict: CONFIRMED**

Evidence:

- The test calls `commit(1.5)` and `note_key_switch(1)` on the main thread; only the four read
  methods (`committed_usd`, `at_margin`, `key_switches`, `fits`) are submitted to the pool.
- The real crashed path writes from a worker thread: `budget.commit` is called at models.py:546
  inside `HostedAdapter.complete`, reached only from `call_model` (agents.py:239), a synchronous
  LangGraph node that `ainvoke` runs on a thread-pool executor; `note_key_switch` rides the same
  path via `note_failure` (models.py:579 → ledger.py:136).
- Mutation experiment (scratch copy, mutated src confirmed in use via
  `pager_duel.ledger.__file__`): removed only the two `with self._lock:` blocks around `commit`
  and `note_key_switch`, keeping every read lock and `check_same_thread=False`.
  `pytest tests/test_ledger.py -q`: **41 passed** — the new cross-thread test survives the loss
  of the write locks, exactly the future regression the finding describes.
- Sensitivity check on the same harness: also removing `check_same_thread=False` makes the test
  fail with `sqlite3.ProgrammingError: SQLite objects created in a thread can only be used in
  that same thread` (the production crash), so the experiment detects breakage it should detect.

The finding's claim is precisely true of the current test: reads and the connection flag are
pinned; the locks around the two writes are not.

### Finding 2 — KeyRing's index is mutated from the same worker threads, without a lock

Place: `src/pager_duel/ledger.py:131-137` (`note_failure`) and `:125-129` (`current_key`);
callers `models.py:566` and `:579`.

**Verdict: REJECTED**

The code facts are accurate — `_index` (ledger.py:123) is a plain int, mutated at ledger.py:133
with no synchronization, and the ring is reached from the executor thread that runs
`call_model`. But the failure scenario the finding names — two threads failing a hosted key at
the same time, losing an increment or handing one thread a key another already failed — cannot
occur against the current code, because every path to the ring is serialized:

- One ring per match (cli.py:561) or per run (cli.py:1160, `_hosted_budget`), shared by both
  adapters (cli.py:146; `_free_agent_factory` hands the same ring to both sides).
- Within a match, the sides never overlap: `play` awaits `_break_and_validate`, which awaits
  `breaker.run()` to completion (match.py:458-459, awaited at 608 and 684), before awaiting
  `_page_and_judge`, which awaits `oncall.run()` (match.py:522-525, awaited at 630 and 767).
  `rg` finds no `gather`, `create_task` or executor use in match.py, agents.py or cli.py — only
  `asyncio.sleep` and two `asyncio.run` calls.
- Within one agent, the graph is a strictly linear loop `call_model → run_tools → call_model`
  (agents.py:288-292): one superstep at a time, one `call_model` per superstep, and
  `run_tools` awaits its tool calls in a plain loop. `adapter.complete` — the only code that
  touches the ring — has exactly one call site, agents.py:239.
- Across a run, matches play one at a time: `cmd_run` loops entries synchronously
  (cli.py:1205-1206) and `_run_entry` loops the on-call specs sequentially (cli.py:1069+).
- `cmd_probe_breaker` builds only a `LocalOpenAIAdapter` — no ring at all (cli.py:1279-1283).

So exactly one thread can be inside `current_key` or `note_failure` at any moment in a real
match; the reviewer's own text concedes this ("Today this is unreachable"), and the conditional
scenario it describes has no reachable path. Under the check's rule — confirmed only if the
scenario is real against the current code — this is rejected.

RESULT: 1 confirmed, 1 rejected

## Response

The checker confirmed finding 1 and rejected finding 2. One fix, one documented refusal.

### Finding 1 — the test pins cross-thread reads but not cross-thread writes

Fixed. `test_the_budget_ledger_serves_the_threads_that_play_the_match` (tests/test_ledger.py) now runs every ledger operation from a pool thread: `commit`, `note_key_switch`, and each read. Failing evidence, from temporarily removing `check_same_thread=False` on the same tree (the mutation is reverted; the only difference from the fix commit is the test file):

```text
E           sqlite3.ProgrammingError: SQLite objects created in a thread can only be used in that same thread.
src/pager_duel/ledger.py:72: ProgrammingError
1 failed in 0.10s
```

That is the production error from the crashed hosted run, now caught by the test's write path. This is a test-only change pinning the behavior the fix commit already introduced; the behavior change itself had its own failing test first (the same test, against the unfixed ledger).

### Finding 2 — KeyRing's index is mutated from worker threads without a lock

Not fixed, and the checker rejected it with evidence: every path to the ring is serialized in the current code — the match awaits its sides one at a time, the agent graph is linear, and the match loop is sequential — so two threads cannot mutate the index at once. The budget lock fixes a crash that actually happened (connection thread affinity); locking the ring would guard a scenario the present code cannot reach. If later work plays both sides concurrently, this finding should be revisited; that decision is recorded here rather than in speculative code.
