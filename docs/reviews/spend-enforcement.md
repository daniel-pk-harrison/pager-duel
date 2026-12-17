# Review record: spend enforcement

The review loop for milestone 3, task 5 (`feat(match): per-call spend, key fallback and the
budget stop`, branch `feat/spend-enforcement`, base 7dc37fb, head 9298251), recorded per
AGENTS.md: a fresh reviewer examined the diff against the task brief and the north star, a
second fresh subagent tested each finding and marked it confirmed or rejected, and the response
below is the controller's — what was fixed, with the test that failed before each fix, and the
rulings on the implementer's recorded departures.

All three findings were confirmed blocking; all three were fixed here, each with a test that
failed before the fix. The reviewer's and checker's reports are copied below with their
headings demoted one level, so this record's three mandated headings each appear exactly once;
wording is unchanged. Private paths are redacted.

## Review

Scope: commit `2b74420` (`feat(match): per-call spend, key fallback and the budget stop`),
base `7dc37fb`, 9 files, +367/−46. Read against `.superpowers/sdd/m3/task-5-brief.md`,
`docs/north-star.md` and `AGENTS.md`. The implementer's report
(`.superpowers/sdd/m3/task-5-report.md`) was read after the code, and its recorded
departures are weighed below.

Three findings, all blocking. Each was reproduced, not reasoned about alone.

### Findings

#### F1 (blocking): a key switch does not survive the call — the next call dies with "every hosted key failed"

- Place: `src/pager_duel/models.py`, `HostedAnthropicAdapter._post_with_retries` line 567
  (`key = self.api_key`) and `_next_key` lines 552–563.
- Problem: the adapter caches `self.api_key` at construction (`_adapter_for` passes
  `ring.current_key()` once). A key switch updates only the local `key` inside the current
  `_post_with_retries` call; `self.api_key` is never refreshed. On the next `complete()` —
  and every agent makes dozens of calls per match — the loop re-sends the dead key. With a
  two-key ring the second key gets no chance: the dead key's 401 drives `ring.note_failure()`
  past the end of the ring, so the run dies with `ModelCallError("every hosted key failed…")`
  even though the second key answers 200 on every request it actually receives.
- Proof: scratch script `/tmp/pager-duel/prove_stale_key.py` — MockTransport where key one
  always 401s and key two always 200s, ring over both keys, one ledger:

  ```text
  call 1 ok: hi | switches: [1]
  call 2 FAILED: ModelCallError - every hosted key failed; the run stops with an error, never a silent skip
  ```

- What goes wrong: Review Focus 2 says a dead key must fail over to the next key. In
  practice the first failover works inside one call, and the very next model call of that
  agent ends the run with a false "every key failed" error. The one scenario the whole
  feature exists for — a key that dies mid-match — kills the match instead of failing over.
  No test covers a second `complete()` after a switch; the new test
  `test_a_key_failure_switches_without_consuming_a_retry_and_commits_only_the_success`
  makes exactly one call.
- Fix direction: refresh the key on switch (`self.api_key = ...` in `_next_key`), or start
  each `_post_with_retries` from `self.ring.current_key()` when a ring is present (converting
  `AllKeysFailed` to the clean `ModelCallError`). Add a test that a second call after a
  switch still succeeds with the healthy key.

#### F2 (blocking): two pre-existing hosted CLI tests now read the owner's real key file, and fail in CI

- Place: `tests/test_cli.py::test_a_hosted_on_call_reaches_the_match_with_its_model`
  (line 575) and `tests/test_cli.py::test_a_hosted_breaker_model_reaches_a_free_match`
  (line 603).
- Problem: this diff moved `read_keys()` from inside `play_match` (faked in these tests)
  into `cmd_match`'s KeyRing construction, which runs even when `play_match` is stubbed.
  Neither test monkeypatches `cli.read_keys`, and no conftest or autouse fixture does, so
  both call the real `read_keys()` over the default path. Before this diff they never
  touched the key file; the diff introduced the reach.
- Proof: run with an empty HOME so no key file exists (the CI condition):

  ```text
  HOME=/tmp/pager-duel/nohome uv run pytest \
    tests/test_cli.py::test_a_hosted_on_call_reaches_the_match_with_its_model \
    tests/test_cli.py::test_a_hosted_breaker_model_reaches_a_free_match -q
  E   assert 1 == 0
  error: No key file. The owner supplies the hosted-model keys in …/keys, one per line.
  2 failed
  ```

- What goes wrong: CI has no key file, so both tests fail there — the required `gate`
  check cannot pass and the PR cannot merge as it stands. On the owner's machine the tests
  silently open `~/.config/pager-duel/keys`, which the brief's scope notes forbid ("no test
  reads the default path"; CLI tests monkeypatch `read_keys` with synthetic keys). The
  report's claim that the suite is green is true only on a machine where the key file
  exists.
- Fix direction: add `monkeypatch.setattr(cli, "read_keys", lambda: ["sk-ant-synthetic-one"])`
  to both tests, matching the pattern the new tests already use.

#### F3 (blocking): a breaker-side budget stop can still reach a verdict — the brief pins "there is no verdict in that case"

- Place: `src/pager_duel/match.py` — `budget_stop = breaker.stopped_by == "budget"` after
  the breaker's steps event; the validation-failed return and the normal return both carry
  the flag; only the on-call budget stop short-circuits (report decision 1).
- Problem: the brief pins `stopped_by_budget` as "set when either side ends `budget`;
  there is no verdict in that case." The implementation sets the flag on a breaker budget
  stop but lets the match play on. The report's reason — "a budget-stopped breaker leaves a
  partial or empty diff that fails validation on its own" — is a probability, not a
  guarantee: the loop raises `BudgetExhausted` only before a *next* model call, so a
  breaker whose last tool call already completed a valid break stops by budget with a
  fully valid diff behind it. Validation passes, on-call is paged, and if on-call finishes
  the match reaches a real verdict — with `stopped_by_budget=True` on the result, a verdict
  event in the recording, and `cmd_match` printing "stopped by budget" while hiding the
  verdict it just recorded.
- Proof: scratch test `/tmp/pager-duel/breaker-budget/prove_breaker_budget_verdict.py`,
  built on `tests/test_match.py`'s fake world; the breaker applies the stand-in break with
  its tool call and returns `stopped_by="budget"`:

  ```text
  stopped_by_budget: True
  verdict: won: hold passed, fix survived restart, no regressions
  verdict events in recording: 1
  ```

- What goes wrong: Review Focus 4 requires a budget-stopped match to be recorded honestly —
  "a budget marker, no verdict." This path produces a recording that contradicts itself
  (budget marker plus verdict) and an operator-facing line that suppresses a verdict the
  recording says happened. It also breaks the pinned Produces behavior on the breaker path.
- Fix direction (either, with a test that fails first): end the match without a verdict
  when the breaker stopped by budget (same shape as the on-call short-circuit), or refuse
  to emit any verdict event and clear `MatchResult.verdict` whenever `stopped_by_budget`
  is true. The current split — flag set, verdict allowed — satisfies neither reading.

#### Minor, non-blocking

- A missing key file is refused after `_model_gates` has already created (or opened)
  `.runs/budget.db`. Harmless — an empty ledger commits nothing — but a refused run is not
  quite side-effect-free. No action required.

### The recorded departures, weighed

1. **Breaker budget stop does not cut the match short** (report decision 1): rejected as
   recorded — it is finding F3 above.
2. **`cmd_match` catches all `ModelCallError`, not just the all-keys message** (decision 3):
   accepted. It serves Review Focus 2 ("stop with an error, never silently"), the messages
   carry no key material, and the test proves exit 1 with a clean line before any verdict.
3. **`_report_result` extraction for ruff's complexity gate** (decision 4): accepted. The
   print order and conditions are unchanged from the inline block, plus the new budget line
   and remaining figure; `gates` and ruff pass.
4. **On-call budget stop skips the reset, leaves the shop to teardown** (decision 2):
   accepted. It matches the repo's established pattern of throwing a cluster away when the
   state is in doubt, and the resumed-run replay (review focus 4, task 6/7) is unaffected.
5. **Margin check inside the retry loop, before every attempt** (decision 5): accepted and
   correct — it covers the key-switch re-send, and the in-flight call always completes and
   commits.
6. **First key from `ring.current_key()` in `_adapter_for`, `api_key` stays the required
   first parameter** (decision 6): accepted as the brief reads ("grows two optional
   parameters"), though see F1 — the cached value must be refreshed on switch.
7. **Missing-key-file test runs with `--keep`** (decision 7): accepted; the test proves
   `cluster_up` is never reached, which is the F3 carry requirement.

### Verified correct

Everything below was checked against the diff and re-run or re-read in the tree at
`2b74420`.

- **Spec surface**: `BudgetExhausted(ModelCallError)` exists and the margin check sits at
  the top of the retry loop, before every POST including the key-switch re-send
  (`models.py:570`); the commit happens after the 2xx parse under the requested registry
  name (`models.py:541-542`); nothing refunds a commit; `HostedKeyError` + ring routes
  through `_next_key` → `ring.note_failure()` with `attempt` untouched (a switch is not a
  retry), and past the last key becomes a clean `ModelCallError` with `from None` and no key
  material; `_Loop.call_model` catches `BudgetExhausted` and returns the limit-path shape
  (`agents.py`); `StoppedBy` grew `"budget"`; `MatchResult` grew the defaulted trailing
  field and the health-fail construction site is untouched; `cmd_match` builds the ring over
  `read_keys()` before `cluster_up`, catches `ModelCallError` around `play_match`, prints
  committed and remaining on success, prints `stopped by budget` instead of a verdict, and
  keeps the spend line off failure paths.
- **Carried F3**: the ring is built at the top of `cmd_match`'s try, before any cluster
  work; `read_keys`' `ValueError` becomes `error:` + exit 1 through the existing handler;
  `test_a_missing_key_file_is_a_clean_refusal_before_the_cluster` fails the test if
  `cluster_up` is reached, and it passes.
- **Key hygiene**: the diff contains only synthetic sentinels (`sk-ant-synthetic-*`,
  `sk-ant-test-key-not-real`); no key material in any src message; the all-keys error and
  the ring's ledger record carry the index only.
- **Test quality**: the four new/changed test groups prove what step 1 pins — switch with
  `max_retries=0` plus single commit plus `key_switches() == [1]`; sentinel scan of the
  all-keys message with zero committed; zero transport calls past the margin; the loop
  stops with its steps and the tool outcome kept; the match test asserts no verdict event,
  `stopped_by_budget is True`, and steps events `[("breaker","done",1),("oncall","budget",1)]`
  with the partial step's cost kept; the CLI tests prove exit 1 with a clean stderr line
  before any verdict and the spend line `$12.50 of $400.00 cap` / `$387.50 remaining` from
  a captured ledger. No sleeps; per-test tmp_path ledgers; the new tests all patch
  `read_keys`.
- **Commands run at head**:
  - `uv run pytest tests/test_models.py tests/test_agents.py tests/test_match.py tests/test_cli.py -q` → `109 passed in 12.79s`
  - `uv run pytest --ignore=tests/cluster -q` → `416 passed, 9 skipped in 44.78s`
  - `uv run ruff check .` → `All checks passed!`
  - `uv run pyright` → `0 errors, 0 warnings, 0 informations`
  - `uv run python gates/run.py` → gates pass (recording_schema, recording_validation, strict_types, …)
  - `HOME=<empty dir> uv run pytest <the two hosted CLI tests> -q` → `2 failed` (finding F2)
  - scratch proofs F1 and F3 above (files deleted after the run)
- **Public-safety**: no private paths, names or machine details in the committed diff; the
  commit carries `Assisted-by: Qwen4-35B-A3B`; the plan ticks are in the commit as the
  convention requires.

### Verdict

Do not merge as it stands. F1 breaks the failover the feature exists for, F2 breaks CI and
reads the owner's key file from tests, and F3 lets a budget-stopped match record a verdict
the brief forbids. All three are small fixes; F1 and F3 each need one new test that fails
first.

## Check

Checked the three findings in `task-5-review.md` against `2b74420` (base `7dc37fb`) on `feat/spend-enforcement`.
Repo state at check time: HEAD `2b74420`, `git status` clean.
No cluster, Docker, kubectl, helm, kind, port-9932 or network command was run.
`~/.config/pager-duel/` was never opened; the reach of the real key path was proved by running with `HOME` pointed at an empty
temp directory, never by reading the file.
Probes ran from `/tmp/pager-duel/task5-check/` against the repo's venv.

### F1 — A key switch does not survive the call; the next call dies with "every hosted key failed"

**Place and claim.** `src/pager_duel/models.py`: `HostedAnthropicAdapter._post_with_retries` starts with `key = self.api_key`
(a local), and `_next_key` updates only that local via `ring.note_failure()`.
`self.api_key` is cached at construction (`_adapter_for` passes `ring.current_key()` once) and never refreshed, so the next
`complete()` re-sends the dead key, whose 401 drives the ring past its end.

**Test.** Code read: `rg -n "self.api_key" src/pager_duel/models.py` shows the only assignments are `__init__` and the local
read at the top of `_post_with_retries`; no path writes `self.api_key` after construction.
`KeyRing.note_failure` (`src/pager_duel/ledger.py:106-112`) advances `_index` unconditionally and raises `AllKeysFailed` past
the end — it does not re-try the same key, so the second `note_failure()` on a two-key ring exhausts it.
Then a scratch script (`/tmp/pager-duel/task5-check/f1_stale_key.py`): `MockTransport` where key one always answers 401 and key
two always 200, `KeyRing` over both keys, one ledger, `max_retries=0`, and two `complete()` calls on the same adapter.
Also read `tests/test_models.py:433-460`: the switch test makes exactly one `complete()` call, and no test in the file issues a
second call after a switch — the gap is real.

**Evidence.**

```text
call 1 ok: 'hi' | switches: [1]
call 2 FAILED: ModelCallError - every hosted key failed; the run stops with an error, never a silent skip | keys sent: ['sk-ant-synthetic-one']
```

Call 2 sent the dead key and never sent key two: the first call's switch lived only inside that call.
The reachable path in a real run is every agent step: `_adapter_for` builds one adapter per side inside the factory's `make`
closure, and `_Loop` calls `complete()` on the same adapter for every step, so a key that dies mid-match succeeds on its last
switch and then ends the run on the very next step — the exact scenario Review Focus 2 exists for ("a dead or credit-exhausted
key must fail over to the next key and record the switch").
`cmd_match` turns the resulting `ModelCallError` into exit 1, so the match dies even though the healthy key answers 200 on every
request it actually receives.

**Verdict: CONFIRMED. Blocking.** The failover the feature exists for does not survive one call, and a key death mid-match kills
the run with a false "every hosted key failed".

### F2 — The two hosted CLI tests read the owner's real key file and fail in CI

**Place and claim.** `tests/test_cli.py::test_a_hosted_on_call_reaches_the_match_with_its_model` and
`test_a_hosted_breaker_model_reaches_a_free_match` do not monkeypatch `cli.read_keys`, and this diff moved a `read_keys()` call
from inside `play_match` (stubbed in both tests) into `cmd_match`'s `KeyRing(read_keys(), ledger)` line, which runs even when
`play_match` is stubbed.

**Test.** Read both tests (`tests/test_cli.py:575-620`): they patch `_budget_ledger` and `cli.match.play_match` only, and pass
`--hosted --cap 400`, so `ledger is not None` and `cmd_match` reaches `KeyRing(read_keys(), ledger)` with the unpatched
`read_keys` over its default path.
No `tests/conftest.py` exists and `rg` found no autouse fixture patching `read_keys`.
`read_keys`' default is `KEYS_PATH = Path.home() / ".config" / "pager-duel" / "keys"` (`src/pager_duel/ledger.py:9,70`).
The diff introduced the reach: `git show 7dc37fb:src/pager_duel/cli.py` shows `read_keys()` at exactly one call site, line 126
inside `_adapter_for`, which the factories' `make` closures only run inside `play_match` — stubbed in both tests.
Ran both tests with `HOME` at an empty temp directory (the CI condition; CI runs
`uv run pytest --ignore=tests/cluster` on a runner with no key file, `.github/workflows/ci.yml:80`), then the whole fast suite
the same way.

**Evidence.**

```text
$ env HOME=/tmp/pager-duel/task5-check/emptyhome uv run pytest \
    tests/test_cli.py::test_a_hosted_on_call_reaches_the_match_with_its_model \
    tests/test_cli.py::test_a_hosted_breaker_model_reaches_a_free_match -q
E   assert 1 == 0
error: No key file. The owner supplies the hosted-model keys in /tmp/pager-duel/task5-check/emptyhome/.config/pager-duel/keys, one per line.
2 failed in 0.59s

$ env HOME=/tmp/pager-duel/task5-check/emptyhome uv run pytest --ignore=tests/cluster -q
2 failed, 414 passed, 9 skipped in 45.23s   (the same two tests)
```

Exactly these two tests reach the default key path; every other test monkeypatches it.
On a machine where the key file exists both pass, which is why the suite looked green at implementation time — and there the
tests silently open the owner's real key file, which the brief's scope notes forbid ("no test reads the default path"; CLI tests
monkeypatch `read_keys` with synthetic keys).
The reviewer's claimed consequence follows: with no key file, both tests fail, the required `gate` check cannot pass, and the PR
cannot merge as it stands.

**Verdict: CONFIRMED. Blocking.** CI has no key file, so the two tests fail there, and on the owner's machine the tests read the
real key file the scope notes put off limits.

### F3 — A breaker-side budget stop can still reach a verdict

**Place and claim.** `src/pager_duel/match.py`: `budget_stop = breaker.stopped_by == "budget"` sets the flag, but the match plays
on — only the on-call budget stop short-circuits (report decision 1).
The brief pins `stopped_by_budget` as "set when either side ends `budget`; there is no verdict in that case".
The claimed reachable path: the loop raises `BudgetExhausted` only before a *next* model call, so a breaker whose last tool call
already completed a valid break ends `budget` with a fully valid diff; validation passes, the on-call is paged and finishes, and
the match reaches a verdict with `stopped_by_budget=True` and a verdict event in the recording.

**Test.** Code read of `play_match`: the flag is set after the breaker's steps event and carried into both the validation-failed
return and the final return; nothing else in the function reads it; `_report_result` (`src/pager_duel/cli.py`) prints
`stopped by budget` **instead of** the verdict when the flag is set.
Then a scratch pytest on `tests/test_match.py`'s fake world
(`/tmp/pager-duel/task5-check/f3_breaker_budget_verdict.py`): the breaker applies the stand-in break with its action and returns
`AgentResult(..., stopped_by="budget")` with a cost-carrying step; the on-call is a normal done agent.

**Evidence.**

```text
stopped_by_budget: True
verdict: Verdict(won=True, why='won: hold passed, fix survived restart, no regressions')
verdict events in recording: 1
event types: schema match health steps checks checks checks checks break steps checks checks checks verdict checks
```

The recording holds both the budget marker (the breaker's steps event carries `stopped_by: "budget"`) and a verdict event, and
`cmd_match` would print `stopped by budget` while hiding the verdict it just recorded — a self-contradicting recording and an
operator-facing line that hides the outcome.
The path is reachable, not hypothetical: the shared ledger's margin check runs before every model call on both sides, and
`_Loop.call_model` catches `BudgetExhausted` and returns `stopped_by="budget"` after the completed tool call's steps, so a
breaker that finished its last valid action before the margin was crossed ends by budget with a valid diff behind it.
Judgement call, noted: the brief sentence "set when either side ends `budget`; there is no verdict in that case" reads plainly as
either side, so the breaker-side short-circuit the implementer declined to make is the deviation — Review Focus 4's "a budget
marker, no verdict" is broken on this path.

**Verdict: CONFIRMED. Blocking.** A pinned Produces behavior ("there is no verdict in that case") is violated on a reachable
path, and the recording contradicts itself.

### Summary

| # | Verdict | Blocking | Basis |
|---|---------|----------|-------|
| F1 | CONFIRMED | Yes | Second `complete()` after a switch re-sends the dead cached key; the ring exhausts and the run dies with a false "every hosted key failed" while the healthy key never gets a request |
| F2 | CONFIRMED | Yes | Both hosted CLI tests reach `read_keys()`' default path; both fail with an empty HOME (the CI condition), and on the owner's machine they read the real key file the brief forbids |
| F3 | CONFIRMED | Yes | A breaker that ends `budget` with a valid diff reaches a real verdict: recording holds budget marker plus verdict event, `stopped_by_budget=True`, and `cmd_match` hides the verdict |

## Response

All three findings were confirmed blocking by the checker. All three are fixed, each with a
test that failed before the fix. The implementer's first recorded departure is rejected and
was the substance of F3; the other two stand.

## F1 — the dead key was re-sent after a switch (confirmed, fixed)

`_post_with_retries` started every call from `self.api_key`, the constructor argument. A key
switch inside one call re-sent that call correctly, but the next `complete()` started again on
the dead key: with a two-key ring the healthy key never got a request, the ring exhausted, and
the run died with "every hosted key failed" while a working key sat unused. The checker
reproduced exactly this (`keys sent: ['sk-ant-synthetic-one']` on the second call).

Fix: a new `_active_key()` reads the ring's current key at the start of every call, so a switch
outlives the call that made it; a ring whose every key already failed raises the same clean
`ModelCallError` as failing the last key mid-call, and that message is now the shared
`ALL_KEYS_FAILED` constant. The class docstring says the key is the ring's current key when
there is a ring. Red test, failing output before the fix:

```text
$ uv run pytest tests/test_models.py::test_the_next_call_after_a_switch_starts_on_the_healthy_key -q
E   AssertionError: assert ['sk-ant-synt...ynthetic-one'] == ['sk-ant-synt...ynthetic-two']
```

The second call captured the dead key again. After the fix the test passes and the keys sent
are one, two, two.

## F2 — the two hosted CLI tests read the owner's key file (confirmed, fixed)

The diff moved `read_keys()` into `cmd_match` (the key ring is built before `cluster_up`), but
the two pre-existing hosted CLI tests never patched it. On a clean CI machine they failed
("No key file"); on the owner's machine they read the real key file, which the brief's scope
notes forbid. The checker reproduced the CI condition with an empty temporary HOME:
`2 failed, 414 passed`, and showed these are the only two tests that reach the key path.

Fix: both tests patch `cli.read_keys` with a `_synthetic_keys` helper (a synthetic key string,
never the real file). The red evidence is the checker's empty-HOME run above. After the fix:

```text
$ env HOME=<empty temp dir> uv run pytest tests/test_cli.py -q
42 passed
```

## F3 — a breaker-side budget stop let the match reach a verdict (confirmed, fixed)

`play_match` set `stopped_by_budget` from the breaker's stop but let the match play on, so a
reachable path — a hosted breaker that runs out of budget after completing its break, against a
local on-call that has no budget of its own — recorded a full verdict event with the flag set,
while `_report_result` printed "stopped by budget" *instead of* the verdict and hid it. That
breaks the brief's pin ("there is no verdict in that case") and Review Focus 4 (a budget stop
is recorded honestly, with no verdict). The checker reproduced it on the fake world:
`stopped_by_budget: True`, verdict `won: …`, one verdict event in the recording. The
implementer's decision 1 — that only the on-call stop short-circuits — does not hold.

Fix: a breaker-side budget stop ends the match right after its steps event:
`MatchResult(None, None, recording, True)` — no break event, no page, no verdict; the steps and
the committed spend are the record, and the shop is left to the teardown. The `budget_stop`
variable is gone (provably false on every path after the early return; the two remaining
construction sites use the field's default). Extracting the hold loop into `_hold_rounds`
keeps `play_match` under ruff's complexity gate (it reached 13 > 12 with the new branch); the
helper is behavior-identical. Red test, failing output before the fix:

```text
$ uv run pytest tests/test_match.py::test_a_budget_stopped_breaker_ends_the_match_with_no_verdict -q
E   AssertionError: assert Validation(passed=False, rules={...}, repeats=False) is None
```

The match had played on past the breaker's budget stop into validation. After the fix the test
passes: validation and verdict both `None`, no break or verdict events, one steps event saying
`("breaker", "budget")`.

## The implementer's recorded departures

- Decision 1 (a breaker-side budget stop does not cut the match short): REJECTED — this is
  finding F3, fixed above per the brief's pin and Review Focus 4.
- Decision 2 (`cmd_match` catches all `ModelCallError` from the match for a clean exit 1, not
  just the all-keys case): stands — the wider net serves the same clean-error contract; the
  reviewer judged it acceptable and the checker confirmed no finding on it.
- Decision 3 (the final report block moved to `_report_result` for ruff's complexity gate):
  stands — same reason the fix above extracted `_hold_rounds`.

## Verification at the amended head

`uv run pytest --ignore=tests/cluster -q` → `418 passed, 9 skipped` (416 at the reviewed head
plus the two new red-first tests); `uv run ruff format .`/`ruff check .` clean; `uv run
pyright` → `0 errors, 0 warnings`; all four gates pass; the CLI file also passes under an empty
HOME.

## Diff size

The amended head is 459 insertions / 53 deletions over nine files: over the 400-line guide
once the record-keeping tests and plan ticks count, well under CI's 800 limit. This record
under `docs/reviews/` does not count toward the pull request's size.
