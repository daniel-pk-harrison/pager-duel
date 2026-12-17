# Review record: the loop error unwrap

Branch fix/loop-error-unwrap, commits 209381c and ffadb3c, base main at dad4f5f.
The fix for issue #91: a mid-loop ModelCallError surfaces as the clean CLI error, not a traceback of groups.

## Review

Reviewed the diff on `fix/loop-error-unwrap` (209381c, ffadb3c; base dad4f5f) against the two
requirements: (1) unwrap `ModelCallError` and subclasses out of exception groups at the agent-loop
or CLI boundary so a mid-match failure produces the same clean error and exit code either way;
(2) a test proving a mid-loop `ModelCallError` surfaces as the clean error, not a traceback, red first.

### What was checked

- The fix itself (`src/pager_duel/agents.py`): `_call_error_in` (agents.py:201-213) recurses into
  `BaseExceptionGroup` at any depth and mirrors `_identity_in` from issue #87 exactly; the catch in
  `_Loop.run` (agents.py:243-255) checks identity first, then call errors, then re-raises any other
  group unchanged. The precedence and the `raise` fallback preserve #87's behavior.
- The subclass requirement: `HostedKeyError` and `BudgetExhausted` are `ModelCallError` subclasses
  (`src/pager_duel/models.py:57-62`), so `isinstance` in `_call_error_in` covers them.
  `ModelIdentityError` is deliberately not a subclass (models.py:48-55), so the two helpers cannot
  collide and the identity-first ordering is safe either way.
- `BudgetExhausted` is caught inside the model node (agents.py:295-297) and returns a clean
  `stopped_by: "budget"` state, so the unwrap is belt-and-braces for it — consistent with the
  package's claim, verified by reading the node.
- The full propagation chain to the CLI: `_Loop.run` raises the bare error → `play_match`
  (`src/pager_duel/match.py:567`) catches nothing between the agent and the caller →
  `src/pager_duel/cli.py:659` catches `(ModelCallError, ModelIdentityError, OSError, ValueError)`,
  prints `error: {err}` and returns 1, and the run command marks the entry interrupted
  (test_cli.py:1255-1290 proves both). So "same clean error and exit code whether it escapes inside
  a node or outside one" holds: inside a node it is unwrapped to the same bare exception the CLI
  already handled; outside a node it was never wrapped.
- The test (`tests/test_agents.py::test_a_mid_loop_call_error_surfaces_bare`): a scripted adapter
  answers once with a tool call, then raises `ModelCallError` on the second call — a genuine
  mid-loop failure inside the real LangGraph task group and MCP client exit stack, not a stubbed
  group. It asserts the exact bare type and message, which is what distinguishes the fix from the
  pre-fix `ExceptionGroup`. The message matches `ALL_KEYS_FAILED` (models.py:40), the real error a
  hosted run produces, and it contains no key material.
- End-to-end coverage: the CLI-side clean path is separately covered
  (`tests/test_cli.py::test_all_keys_failed_surfaces_as_a_clean_error_before_any_verdict` and
  `test_a_match_that_raises_is_marked_interrupted_and_stops_the_run`), and all three files pass
  together.
- Checks run on this review:
  - `uv run pytest tests/test_agents.py tests/test_cli.py -q` → **100 passed in 4.62s**
  - `uv run ruff check src/pager_duel/agents.py tests/test_agents.py` → All checks passed;
    `ruff format --check` → already formatted
  - `uv run pyright src/pager_duel/agents.py tests/test_agents.py` → **0 errors**
- Red first: not independently re-runnable under this review's read-only constraint (reproducing
  red needs the base `agents.py`, which would mean modifying the tree). It is nonetheless
  analytic: at base, the `except ExceptionGroup` handler in `_Loop.run` unwraps only
  `ModelIdentityError`, so a `ModelCallError` raised in a node propagates as the nested
  `ExceptionGroup`, and `pytest.raises(ModelCallError)` fails on it. The controller's package
  records the actual failing output (`ExceptionGroup: unhandled errors in a TaskGroup (1
  sub-exception)`). Acceptable.
- The second commit (ffadb3c): one sentence under Task 4 step 3 of `docs/plans/m5.md` saying the
  parked issue is filed right after this fix merges. Harmless, accurately worded, correctly a
  separate `docs(plans)` commit; not part of the fix and carries no risk.
- Conventions: commit messages follow conventional format; diff is ~59 lines; the new helper
  mirrors the existing `_identity_in` style (docstring, `cast`, recursion) rather than inventing a
  second pattern; the test follows the file's existing scripted-adapter and docstring conventions.

### Findings

1. **Non-blocking — siblings of an unwrapped error are dropped.** In `_Loop.run`,
   `raise call from None` discards any other exception that shared the group (e.g. an unrelated
   tool-node bug occurring in the same task-group shutdown as a model failure). The same tradeoff
   shipped with #87 for identity errors, a group holding both is unlikely in practice (the graph
   stops on the first node failure), and the CLI's clean-stop requirement argues for surfacing the
   model error in preference to a traceback either way. No action needed for this issue.
2. **Non-blocking — two near-identical helpers.** `_identity_in` and `_call_error_in` could be one
   helper parameterized by exception type. Kept as-is deliberately: the twins mirror each other,
   each docstring names its issue, and #87's helper is untouched. Consistent with "simple over
   clever"; not worth a follow-up on its own.

No blocking findings.

### Verdict

APPROVE

## Check

I tested each finding in `issue-91-review.md` against the actual code on the branch, reproduced
where I could, and added no findings of my own.
All commands ran read-only against the repo; scratch work lives in `/tmp/pager-duel-check-91/`.

### Verification point 1: the fix's core claim (test green, red first)

**CONFIRMED.**

Green, on the branch as checked out:

```sh
uv run pytest tests/test_agents.py -q
# 10 passed in 0.57s
uv run pytest tests/test_cli.py -q
# 90 passed in 4.43s
```

The review's combined claim (100 passed for the two files) matches 10 + 90.

Red, reproduced independently.
I copied `src/`, `tests/` and `pyproject.toml` to `/tmp/pager-duel-check-91/red/`, replaced
`src/pager_duel/agents.py` with the base version (`git show dad4f5f:src/pager_duel/agents.py`),
kept the HEAD test file, and confirmed the override resolved before running
(`pager_duel.agents.__file__` pointed at the scratch copy and `_call_error_in` was absent).
Then, from the scratch directory:

```sh
PYTHONPATH=/tmp/pager-duel-check-91/red/src <repo>/.venv/bin/python -m pytest \
  tests/test_agents.py::test_a_mid_loop_call_error_surfaces_bare -q
# FAILED ... — 1 failed in 0.48s
# ExceptionGroup: unhandled errors in a TaskGroup (1 sub-exception)   (two nested layers)
#   ... pager_duel.models.ModelCallError: every hosted key failed; the run stops with an error, never a silent skip
#   ... During task with name 'call_model'
```

This matches the package's recorded red evidence exactly: the bare test fails on the base code
with the nested `ExceptionGroup`, and passes with the fix (the 10-passed run above includes it).
The review's own note that red was "not independently re-runnable" under its read-only constraint
does not weaken anything — the red state reproduces from a scratch copy.

### Finding 1 (non-blocking): siblings of an unwrapped error are dropped

**CONFIRMED** — the described behavior is real.

Code: `src/pager_duel/agents.py:252-254` raises `call from None`, so any other exception sharing
the group is discarded; the same is true of the identity path at 250-251 (the review's "same
tradeoff shipped with #87" is accurate on reading).

Reproduced with a scratch script (`/tmp/pager-duel-check-91/siblings.py`) that runs the real
`_Loop.run` with `_run_graph` replaced by one raising
`ExceptionGroup("task-group shutdown", [ModelCallError("model failed"), ValueError("unrelated tool bug")])`:

```text
raised type: ModelCallError
raised message: model failed
is a group: False
ValueError visible anywhere in the raise: False
```

Only the bare `ModelCallError` surfaces; the `ValueError` sibling vanishes silently, exactly as
the finding describes. The reviewer's framing (non-blocking: the group-with-both case is unlikely,
and the CLI's clean-stop requirement favors the model error) is a judgment, not a factual claim,
and nothing in the code contradicts it.

### Finding 2 (non-blocking): two near-identical helpers

**CONFIRMED** — the duplication claim is accurate.

`_identity_in` (`src/pager_duel/agents.py:187-198`) and `_call_error_in` (201-213) are structurally
identical: same recursion over `BaseExceptionGroup`, same `cast`, same early return; the only
differences are the `isinstance` target (`ModelIdentityError` vs `ModelCallError`) and the
docstrings. The review's statement that one parameterized helper could replace both is factually
correct. Its decision to leave them as twins is a style judgment consistent with the repo's
"simple over clever" rule; nothing to fix.

### Verification point 3: the second commit (ffadb3c)

**CONFIRMED** — it is what the review says it is.
`git show ffadb3c --stat`: one file, `docs/plans/m5.md`, 2 insertions (one sentence plus a blank
line) under Task 4 step 3, saying the parked issue is opened right after this fix merges.
No code, no tests, no config touched. Correctly a separate `docs(plans)` commit.

### Verification point 4: the full fast suite

**CONFIRMED.**

```sh
uv run pytest --ignore=tests/cluster -q
# 542 passed, 9 skipped in 49.74s
```

Matches the package's claim (542 passed / 9 skipped) exactly.

### Supporting claims spot-checked

- Exception hierarchy: `HostedKeyError` and `BudgetExhausted` are `ModelCallError` subclasses
  (`src/pager_duel/models.py:57-62`); `ModelIdentityError` is deliberately not one
  (models.py:48-55, with a docstring saying so) — the two helpers cannot collide, as the review says.
- The test's asserted message equals `ALL_KEYS_FAILED` (models.py:40) verbatim.
- CLI chain: `src/pager_duel/cli.py:659` catches `(ModelCallError, ModelIdentityError, OSError,
  ValueError)`, prints `error: {err}` and returns 1 — a bare `ModelCallError` from the loop
  boundary lands on the existing clean path, so the CLI is genuinely unchanged.
- `BudgetExhausted` is caught inside the model node (`agents.py:295-297`) and returns a clean
  `stopped_by: "budget"` state — the unwrap is belt-and-braces for it, as claimed.
- Working tree clean before and after my checks; I modified nothing in the repo.

### Verdict

The review's APPROVE stands: zero blocking findings is correct, both non-blocking notes are
confirmed as accurately described, the red-first evidence reproduces, and the full fast suite
claim matches (542 passed / 9 skipped).

## Response

The review approved with zero blocking findings.
The checker confirmed both non-blocking notes as real and accurately described, reproduced the red-first evidence independently (the new test fails with the nested `ExceptionGroup` on the base code), and matched every suite claim in the package.
Neither confirmed note blocks; both are documented here as declined, with the reasons.

**Note 1 — siblings of an unwrapped error are dropped.**
`raise call from None` discards any other exception that shared the group; the reviewer confirmed this is real and left as no-action, and this response keeps it that way.
The boundary exists so the match stops with a bare, actionable error and never a traceback of groups — preserving sibling tracebacks would regress the very thing issue #91 asks to fix.
The identity twin from issue #87 shipped the same tradeoff, and the graph stops on the first node failure, so a group holding two real failures is unlikely in practice.
If a dropped sibling was a real bug, the match is marked interrupted and the run resumes: a re-run surfaces it on its own.
Changing this would be a behavior change beyond the issue's scope and would carry its own test and review.

**Note 2 — two near-identical helpers.**
`_identity_in` and `_call_error_in` stay deliberate twins.
The codebase separates the two error families on purpose — `ModelIdentityError` is deliberately not a `ModelCallError` subclass (src/pager_duel/models.py:48-55: the agent loop must never take it as one) — and one parameterized helper would couple families the design keeps apart.
Each helper's docstring names its issue, and issue #87's reviewed helper stays untouched.

No fix was applied, so no behavior changed beyond the fix itself and no new test was needed.
The test that proves the fix, `tests/test_agents.py::test_a_mid_loop_call_error_surfaces_bare`, failed red before the agents.py change — the package carries the failing output (`ExceptionGroup: unhandled errors in a TaskGroup (1 sub-exception)` burying the `ModelCallError` raised during the `call_model` task) — and the checker reproduced that red run on the base code.
