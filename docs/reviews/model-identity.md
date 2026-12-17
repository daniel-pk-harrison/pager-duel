# Review record: model-identity

The fix for issue #87: a match must notice when a model server answers as a different model than asked.
Branch fix/model-identity, commits 107e29c..aa07da6 on main efc95e0, plus the review fix c96666e.
Review and check ran as fresh subagents, one after the other; the response is the controller's.

## Review


Reviewed the three commits `107e29c`, `d323fab`, `aa07da6` on `efc95e0`, against the brief
(issue #87 verbatim and the six controller rulings) and the north star. The implementer's
report was treated as claims; every one below was re-checked against the tree.

### What was verified, and how

- Working tree clean; diff matches the package stat (8 files, +519/−30); no changes under
  `recordings/`, `gates/` or `site/` (`git diff efc95e0..HEAD -- recordings gates site` is empty);
  all eight changed files end with a trailing newline; all three commits carry
  `Assisted-by: Qwen4-35B-A3B`.
- Chain re-run on the committed state:
  - `uv run ruff format --check .` — "150 files already formatted"; `uv run ruff check .` — "All checks passed!"
  - `uv run pyright` — "0 errors, 0 warnings, 0 informations"
  - `uv run pytest --ignore=tests/cluster -q` — **528 passed, 9 skipped in 49.38s** (matches the claimed 516→528)
  - `uv run python gates/run.py` — no_home_paths / recording_schema / recording_validation / strict_types, exit 0
- Ruling 1: `ModelIdentityError(Exception)` sits beside `ModelCallError` in `src/pager_duel/models.py`,
  is not a subclass of it (the test asserts `not isinstance(..., ModelCallError)`); both adapters
  raise it in `complete()` after parsing, outside `_post_with_retries`; the local message names the
  server URL, the answered name and the requested name; no key material anywhere. `call_model` in
  `agents.py` still catches only `BudgetExhausted`, so the loop cannot take it as a step failure.
- Ruling 2: in `HostedAnthropicAdapter.complete` the `budget.commit` runs before the raise;
  `test_a_hosted_answer_with_a_different_model_raises_after_the_spend_is_committed` checks
  `ledger.committed_usd()` against the exact price arithmetic on a real `BudgetLedger`.
- Ruling 3: `match.py` has no `except` around the agents' `run()` (only two call sites, lines 460
  and 525), so the error propagates out of `play_match` bare; the agents.py unwrap
  (`_Loop.run` + `_identity_in`) is needed and correct — it re-raises only a found
  `ModelIdentityError`, and re-raises every other group untouched. A `BaseExceptionGroup` holding a
  `BaseException` (e.g. cancellation) does not match `except ExceptionGroup` and still propagates,
  which is right. `test_an_identity_error_mid_match_stops_the_match_with_the_cluster_down_and_no_verdict`
  asserts teardown ran, the recording holds only `["schema", "match", "health"]`, and no steps or
  verdict event exist. The CLI except tuples in `cmd_match`, `_run_one_match` and `_get_invention`
  add `ModelIdentityError`; tests cover the match, run and replay paths (exit 1, clean message,
  interrupted ledger mark).
- Ruling 4: helper is in `cli.py` next to `_adapter_for`, as its placement decision records.
  It skips `scripted` (before `resolve_model`, which would raise on that name) and hosted specs,
  dedupes on `(url, name)`, probes through `LocalOpenAIAdapter` with a 30 s timeout, and fails as
  `SystemExit` naming the model and server. In `cmd_match` it runs after plan construction and
  before `_play_one`, inside the outer try, so the ledger-closing `finally` still runs; in `cmd_run`
  it runs after context build and before the entry loop. The three preflight tests use a loopback
  `ThreadingHTTPServer` on port 0 and patch every cluster touchpoint to `pytest.fail`; port 9932 is
  never touched, and `cli.LOCAL_MODEL_URL` is monkeypatched.
- Ruling 5: `_refuse_mismatched_models` compares each steps event's step `model` to the side's
  requested name from the match event; missing `model` fails closed; only `breaker`/`oncall` sides
  are compared. `test_every_committed_recording_answers_the_model_it_requested` runs the check over
  all twelve committed recordings (11 match summaries + the probe's pre-existing no-match-event
  refusal) and passes. The two updated `test_models.py` tests asserted exactly the behavior this
  issue removes (kept answered name; dated snapshot name); updating them is correct, and the issue
  itself states hosted recordings answer with the exact requested name.
- Ruling 6: scope holds — the only file beyond the issue's three areas is `agents.py`, judged below.
- Six required test cases: all six exist and pass; red-then-green evidence in the report is
  plausible (collection `ImportError` before the class existed, `DID NOT RAISE` and the
  `ExceptionGroup` failure after) and the final green state is independently confirmed.

### The agents.py edit, judged

Necessary and correct. Without it a `ModelIdentityError` raised in a model node escapes as
`ExceptionGroup: unhandled errors in a TaskGroup` (LangGraph runs nodes in a task group; the MCP
`Client` exit stack adds another), which no CLI `except ModelIdentityError` matches — the match
would die with a traceback, not a clean stop, violating ruling 3. The unwrap is minimal (one helper,
one catch), touches no other error path, and the `BudgetExhausted` step-level handling is unchanged.
It is within ruling 3's requirement, not a scope breach.

### The reported concern (ExceptionGroup wrapping of `ModelCallError`)

Real and pre-existing: the same task-group wrapping applies to any exception escaping a node, so a
mid-match `ModelCallError` (retries exhausted, every hosted key failing) would surface as an
`ExceptionGroup` the CLI's `except ModelCallError` cannot catch. It predates this diff (the wrapping
was there before), the existing test for that path stubs `play_match` and never exercises the loop,
and ruling 6 limits this fix to the issue's three asks. The handling here is correct as scoped: only
the identity error is unwrapped, every other group is re-raised as raised. Not a finding against
this diff; worth a follow-up issue.

### Findings

1. **Preflight probe against a hung server costs minutes, not the docstring's seconds — non-blocking.**
   Place: `src/pager_duel/cli.py:180` (`LocalOpenAIAdapter(url, name, timeout_s=PREFLIGHT_TIMEOUT_S)`)
   and the `PREFLIGHT_TIMEOUT_S` docstring at `cli.py:92-93`. The probe keeps the default
   `max_retries=3`, so against a black-hole (accepted-connection, never-answering) server the probe
   burns 4 × 30 s plus 7 s of backoff — roughly two minutes per distinct local model — while the
   constant's docstring promises "a wrong or unreachable server must cost seconds". What goes wrong:
   a hung server delays the run by minutes before the clean stop instead of seconds. The core
   scenario the issue names (a server that answers with the wrong model) is one immediate request
   and stops instantly, and even the worst case is far cheaper than a match's 300 s timeout with its
   retry budget, so the ruling's intent ("a wrong server costs seconds") is met for the case that
   matters. Passing `max_retries=0` would make the docstring true. Non-blocking.

No other findings. In particular checked and cleared: hosted models are correctly not probed
(identity is checked on every hosted call, spend is the ring's); `summarize_recordings` letting a
mismatched recording's `ValueError` propagate is the ruling's fail-closed refusal, matching the
existing no-match-event behavior; the run-command `SystemExit` path is inside the try whose
`except (OSError, ValueError)` cannot catch `SystemExit`, so the non-zero exit survives; no test
reaches port 9932, Docker, the key file, or the network beyond loopback fakes.

Verdict: APPROVE

## Check


I re-checked every claim in `review.md` against the tree at `aa07da6`, reproducing what I could
with read-only commands, the fast suite, the gates and one scaled-down reproduction of the
finding. I add no findings of my own.

### Claims from "What was verified, and how"

### C1. Tree state and package match

Claim: clean tree; diff matches the stat (8 files, +519/−30); nothing changed under
`recordings/`, `gates/`, `site/`; all eight files end with a newline; all three commits carry
`Assisted-by: Qwen4-35B-A3B`.

Reproduction:

```sh
git status --short                      # (no output — clean)
git diff efc95e0..HEAD --stat | tail -1 # 8 files changed, 519 insertions(+), 30 deletions(-)
git diff efc95e0..HEAD -- recordings gates site   # (no output — empty)
# per-file tail -c1 | od: OK for all eight changed files
git log efc95e0..HEAD --format='%(h) %(s) | %(trailers:key=Assisted-by,valueonly)'
# three commits, each: Qwen4-35B-A3B
```

CONFIRMED.

### C2. The chain re-runs green

Claim: `ruff format --check` "150 files already formatted"; `ruff check` "All checks passed!";
`pyright` 0/0/0; `pytest --ignore=tests/cluster -q` 528 passed, 9 skipped; `gates/run.py` exit 0.

Reproduction (my own runs, committed state):

```text
uv run ruff format --check .  -> 150 files already formatted
uv run ruff check .           -> All checks passed!
uv run pyright                -> 0 errors, 0 warnings, 0 informations
uv run pytest --ignore=tests/cluster -q -> 528 passed, 9 skipped in 49.19s
uv run python gates/run.py    -> no_home_paths, recording_schema, recording_validation,
                                strict_types; exit=0
```

CONFIRMED.

### C3. Ruling 1 — the exception and its raise sites

Claim: `ModelIdentityError(Exception)` beside `ModelCallError` in `models.py`, not a subclass;
both adapters raise in `complete()` after parsing, outside `_post_with_retries`; the local message
names server URL, answered name and requested name; no key material; `call_model` in `agents.py`
still catches only `BudgetExhausted`.

Reproduction: the diff shows the raise inside `LocalOpenAIAdapter.complete` and
`HostedAnthropicAdapter.complete` after `_post_with_retries` returns and `_parse_*` runs; the
message f-strings carry only `self.base_url`, `answered` and `requested`. In `agents.py`,
`call_model`'s only `except` is `except BudgetExhausted:` (line 267). The test
`test_a_local_answer_with_a_different_model_is_an_identity_error_and_not_retried` asserts
`not isinstance(..., ModelCallError)` and passed (see C9).

CONFIRMED.

### C4. Ruling 2 — hosted spend committed before the raise

Claim: `budget.commit` runs before the raise; the test checks `ledger.committed_usd()` against
exact price arithmetic on a real `BudgetLedger`.

Reproduction: in the diff, `self.budget.commit(usage.cost_usd, ...)` precedes the
`raise ModelIdentityError` in `HostedAnthropicAdapter.complete`. The test asserts
`ledger.committed_usd() == pytest.approx((100*2.0 + 50*10.0)/1e6, abs=1e-12)`; ran green:
`uv run pytest tests/test_models.py::test_a_hosted_answer_with_a_different_model_raises_after_the_spend_is_committed`
(passed inside the 13-node run, C9).

CONFIRMED.

### C5. Ruling 3 — bare propagation and the agents.py unwrap

Claim: `match.py` has no `except` around the agents' `run()` (call sites at lines 460 and 525);
the `_Loop.run` unwrap re-raises only a found `ModelIdentityError` and re-raises every other group
untouched; a `BaseExceptionGroup` holding a `BaseException` does not match `except ExceptionGroup`;
the mid-match test asserts teardown ran, recording is `["schema","match","health"]`, no steps, no
verdict; the CLI except tuples add `ModelIdentityError`.

Reproduction:

```sh
grep -n "except" src/pager_duel/match.py | ...   # no except around .run() at 460/525
uv run python -c "... BaseExceptionGroup([KeyboardInterrupt()]) ..."
# -> "did NOT match except ExceptionGroup; caught as BaseExceptionGroup"
```

The unwrap code (`_identity_in`, `except ExceptionGroup`) matches the description in the diff;
`test_an_identity_error_mid_match_stops_the_match_with_the_cluster_down_and_no_verdict` passed
(C9). The except-tuple additions are visible in the diff for `cmd_match` (line 658),
`_run_one_match` and `_get_invention`.

CONFIRMED.

### C6. Ruling 4 — the preflight helper and its call sites

Claim: helper in `cli.py` next to `_adapter_for`; skips `scripted` and hosted; dedupes on
`(url, name)`; probes through `LocalOpenAIAdapter` with a 30 s timeout; fails as `SystemExit`
naming model and server; in `cmd_match` after plan construction, before `_play_one`, inside the
outer try so the ledger-closing `finally` still runs; in `cmd_run` after context build, before the
entry loop; the three preflight tests use a loopback `ThreadingHTTPServer` on port 0, port 9932 is
never touched, `cli.LOCAL_MODEL_URL` is monkeypatched.

Reproduction: read `cli.py:160-185` (helper) and `cli.py:644-666` — the preflight call at line 647
sits inside the outer `try` whose `except (OSError, ValueError)` is at 663 and `finally:` at 666,
before the inner `try: _play_one(...)`; `SystemExit` is a `BaseException`, so it passes both
`except`s and the `finally` runs. `cmd_run`'s call sits after `ctx = _RunContext(...)` and before
the entry loop. `grep -rn 9932 tests/` finds only `test_models.py:312` (sets the env var but
injects `httpx.MockTransport` and asserts the URL is `api.anthropic.com` — no connection) and
`tests/gates/test_hooks.py:13` (env dict handed to a simulated hook script — no network).

One wording imprecision: the review says all three preflight tests "patch every cluster
touchpoint to `pytest.fail`". Only two do (`_patch_no_cluster`); the third,
`test_the_preflight_probe_lets_a_correct_local_model_play`, patches them to `_noop` because the
match must proceed there. The substance — loopback servers on port 0, no real cluster, 9932 never
touched — holds for all three.

CONFIRMED (substance; the "all three ... pytest.fail" wording is imprecise for one test).

### C7. Ruling 5 — the results refusal

Claim: `_refuse_mismatched_models` compares each steps event's step `model` to the side's
requested name; missing `model` fails closed; only `breaker`/`oncall` compared; the twelve-recording
test passes; the two updated `test_models.py` tests asserted exactly the removed behavior.

Reproduction: the diff shows `requested` built only from `breaker`/`oncall`, `if not wanted:
continue`, and `answered = step.get("model")` — a missing model is `None`, which never equals the
requested name, so it raises. The old tests scripted `some-other-model` (asserted kept on the
result) and `claude-opus-5-5-20260101` for a `claude-opus-5-5` request — exactly the behavior the
issue removes. `test_every_committed_recording_answers_the_model_it_requested` (asserts 12
recordings, 11 summarized) passed in my run; `ls recordings` counts 12.

CONFIRMED.

### C8. Ruling 6 — scope

Claim: the only file beyond the issue's three areas is `agents.py`, judged necessary.

Reproduction: the stat lists exactly the four source files and four test files; `agents.py` is the
one beyond `models.py`/`cli.py`/`results.py`. The necessity argument is corroborated: at `efc95e0`,
`agents.py` had no `ExceptionGroup` handling (`git show efc95e0:src/pager_duel/agents.py | grep
ExceptionGroup` — no match), and the review's red-phase evidence (the mid-match test failing with
`ExceptionGroup: unhandled errors in a TaskGroup`) matches the code path.

CONFIRMED.

### C9. The six required tests exist and pass; final green independently confirmed

Reproduction: I ran the required cases plus their supporting tests as one pytest invocation of 13
explicit node ids:

```text
uv run pytest -q <13 node ids>  -> 13 passed in 3.82s
```

covering brief items 1–6 (local no-retry, local regression + fallback, hosted spend-committed,
the three preflight tests, the three results tests, mid-match propagation) and the CLI clean-stop
tests. Red-then-green history cannot be re-derived without rewriting files; the review only called
it "plausible" and the green state is mine now.

CONFIRMED.

### C10. The reported concern — ExceptionGroup wrapping of `ModelCallError` is pre-existing

Claim: the same task-group wrapping applies to a mid-match `ModelCallError`; the wrapping predates
this diff; the existing test for that path stubs `play_match`; not a finding against this diff.

Reproduction: `git show efc95e0:src/pager_duel/agents.py` has no `ExceptionGroup` handling, so
nodes raising bare exceptions were already wrapped by the task groups — the wrapping mechanism
predates the diff. The review's own scoping (only the identity error unwrapped; everything else
re-raised) matches the diff.

CONFIRMED.

### The finding

### F1. Preflight probe against a hung server costs minutes, not the docstring's seconds — non-blocking

Claim: `cli.py:180` builds `LocalOpenAIAdapter(url, name, timeout_s=PREFLIGHT_TIMEOUT_S)` keeping
the default `max_retries=3`, so a black-hole server costs 4 × 30 s plus 7 s of backoff — roughly
two minutes per distinct local model — while `PREFLIGHT_TIMEOUT_S`'s docstring (cli.py:92-93, now
95-96) promises "seconds". The core scenario (wrong model answers) is one immediate request; even
the worst case is far cheaper than a match's 300 s timeout; `max_retries=0` would make the
docstring true. Non-blocking.

Reproduction — code: `DEFAULT_MAX_RETRIES = 3` and `BACKOFF_BASE_S = 1.0` (models.py:26-27);
`_post_with_retries` retries `httpx.TimeoutException` with `sleep(1.0 * 2**attempt)` and only
raises `ModelCallError` after `attempt >= max_retries`; the preflight at cli.py:180 passes no
`max_retries`, so the default 3 applies.

Reproduction — measured, scaled (timeout_s=1 instead of 30, `sleep` injected to record, socket
server that accepts and never answers; scratch script deleted after):

```text
ModelCallError raised: the model server call failed: timed out
attempts on the wire (accepted connections): 4
backoff sleeps recorded: [1.0, 2.0, 4.0]  (sum 7.0 s)
scaled wall time (timeout_s=1): 4.0 s
scheduled time at the preflight's timeout_s=30: 4*30 + 7.0 = 127.0 s
```

Four attempts and a 1+2+4 s backoff schedule, exactly as claimed; at the preflight's 30 s timeout
that is 127 s ≈ two minutes per distinct local model, against a docstring that promises seconds.
The claim that the wrong-model answer costs one immediate request is corroborated by the passing
test asserting `len(PROBE_REQUESTS) == 1` for the identity error (the identity raise is outside
the retry loop) — a wrong *answering* server is fast; the slow case is a server that accepts and
hangs.

CONFIRMED (finding stands, correctly scoped as non-blocking).

### Cleaned-up list

The review's "checked and cleared" items I re-sampled: hosted models not probed (helper skips
`resolve_model(name).hosted` — in the code); the run-command `SystemExit` surviving
`except (OSError, ValueError)` (SystemExit is a BaseException — C5 semantics run, and
`test_a_run_whose_local_model_answers_the_wrong_name_stops_before_the_cluster` expects
`SystemExit` and passed); no test reaches port 9932 (C6 grep). All consistent.

Verdict: APPROVE stands — every review claim and the one non-blocking finding reproduced as reported (127 s hung-server worst case confirmed by measurement); the only correction is cosmetic wording in the ruling-4 test description.

## Response

Review: APPROVE, one non-blocking finding. Check: every claim and the finding reproduced (127 s hung-server worst case measured); the check's only correction is a wording imprecision in the review itself, which the check records beside the confirmed claim.

1. **The confirmed finding — the preflight inherited the adapter's retry budget — is fixed in commit c96666e.** The probe now builds its adapter with `max_retries=0`, so a failing or hung server costs exactly one attempt (a single 30 s timeout at worst) instead of four plus backoff. Test-first: `test_a_preflight_probe_to_a_failing_server_is_not_retried` failed red before the fix with `assert 4 == 1` (four requests, 8.26 s) and passes green after it (one request, 1.07 s). Full suite after the fix: 529 passed, 9 skipped (was 528); ruff format/check, pyright strict (0 errors) and gates exit 0.

2. **The check's wording correction** (the review said all three preflight tests patch every cluster touchpoint to `pytest.fail`; only two do — the third patches them to `_noop` because there the match must proceed): the review file stands as the reviewer wrote it, with the checker's correction beside it in this record. No code change: the substance of the claim — loopback port-0 servers, no real cluster, port 9932 never touched — holds for all three tests.

3. **The implementer's pre-existing concern is real and is filed as issue #91**: a `ModelCallError` escaping mid-loop gets wrapped in an `ExceptionGroup` by LangGraph's task group and the MCP client's exit stack, so the CLI's clean-error catches miss it; only `ModelIdentityError` is unwrapped here. The reviewer judged the handling in this diff correct as scoped (ruling 6 limits it to the issue's three asks) and the follow-up issue carries the fix with a test-first requirement.

4. **Exact string comparison accepted** (a server answering with a dated snapshot name would stop the match): that is what the issue asks for, all twelve committed recordings pass the new results check — proven by a test that runs the check over every one of them — and a variant name now surfaces as a clean stop before any cluster rises instead of a result carrying the wrong model's name.
