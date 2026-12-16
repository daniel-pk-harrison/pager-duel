# Review record: refusal stops and per-call cost (milestone 3, task 2)

Range 9a4cdf4..19bbf3f plus the review fix 59d34ca; this record adds no
code. The Review and Check sections are the two subagents' reports copied
word-for-word. The Response is the controller's: the one confirmed
non-blocking finding is fixed in 59d34ca.

## Review

Reviewed: commit 19bbf3f (branch feat/refusal-stops-cost, one commit on top of main 9a4cdf4).
Inputs read: docs/north-star.md, .superpowers/sdd/m3/task-2-brief.md, docs/plans/m3.md (Global Constraints), .superpowers/sdd/m3/review-9a4cdf4..19bbf3f.diff, plus the touched files in the repo.
Review package faithfulness: the package's changed lines are identical to `git diff 9a4cdf4..19bbf3f` (only hunk context width differs):

```
$ diff <(sed -n '/^diff --git/,$p' .superpowers/sdd/m3/review-9a4cdf4..19bbf3f.diff | grep -E '^[+-]' | grep -vE '^(\+\+\+|---)') \
       <(grep -E '^[+-]' /tmp/pager-duel/task2-review-9a4cdf4/actual.diff | grep -vE '^(\+\+\+|---)')
CHANGED LINES IDENTICAL — review package faithful
```

## Findings

### 1. The new hosted-match test re-wires `play_match` instead of using the `_play` helper — NOT blocking

- Place: `tests/test_match.py:265` (`test_hosted_steps_carry_their_cost_and_cache_tokens`).
- Problem: the test calls `match.play_match(...)` inline with the full kwarg set (`recorder_dir`, `kubeconfig`, `client_factory`, `check_runner`, `teardown`, `breaks_dir`), while the existing `_play` helper (`tests/test_match.py:173`) already takes an `agent_factory` and supplies exactly this wiring; the test plays a scripted break (`_plan()` plus `match.load_break("standin-wrong-port", BREAKS)`), which is what `_play` is for.
- Consequence: if `play_match`'s signature or the harness wiring changes, this call site must be updated separately from the others; a small maintenance duplication, nothing observable in behavior today.
- Blocking: no. Other tests (`tests/test_match.py:542`, `:571`) also call `play_match` directly for free-break matches, so the pattern is not unprecedented, and the test passes.

No other findings.

## What was checked and passed

- **Brief: refusal mapping.** `src/pager_duel/agents.py:246-247` checks `result.stop_reason == "refusal"` before `_is_refusal` (line 248), which stays for structured refusals; both return `stopped_by="refusal"` with one recorded step. The test `test_api_level_refusal_stops_the_loop` (`tests/test_agents.py:183`) asserts refusal stop, one step, `text is None` and exactly one model call (no retry). Matches the brief verbatim.
- **Brief: cost keys only with cost.** `src/pager_duel/match.py:177-196` (`_recorded_step`): `cost_usd`, `tokens.cache_read`, `tokens.cache_creation` are added only when `step.usage.cost_usd is not None` (a correct `is not None` test, not truthiness, so a priced `$0.00` call still carries the keys). `steps_event` (`match.py:199`) is the only serializer of step dicts; the only other callers are `match.py:413`, `match.py:458` and `cli.py:480`, all through `steps_event`. No new event type: the event type is still `"steps"`.
- **Brief: local recording byte-identical.** `recording.py:33,36` serializes with `sort_keys=True`, so key order cannot change bytes. For a local step the new code emits exactly the old key set with the same values (`index`, `model`, `prompt_sha256`, `text`, `tokens{input,output}`, `latency_s`, `tools`). The pre-existing exact-shape assertion at `tests/test_match.py:236-241` pins `step["tokens"] == {"input": 10, "output": 5}` on a full local match and passes untouched; the new `test_a_local_match_records_no_cost_or_cache_keys` (`tests/test_match.py:286`) asserts no `cost_usd` and `set(step["tokens"]) == {"input", "output"}`. `LocalOpenAIAdapter` leaves `cost_usd=None` and `stop_reason=None` (`src/pager_duel/models.py:77,105`), so local behavior is unchanged.
- **Gate unchanged and still accepting.** `git diff 9a4cdf4..19bbf3f --stat -- gates/` is empty — no gate file, and no `gates/protected.txt` change, in this commit. `gates/checks/recording_schema.py` validates event types against `ALLOWED_EVENT_TYPES` (line 26) and the shape of `break`/`verdict` events only; the new keys live inside existing `steps` events, so nothing there needs to grow. Its test fixture (`tests/checks/test_recording_schema.py:15`) uses an empty steps list and is shape-independent.
- **Tests run:**
  - `uv run pytest tests/test_agents.py tests/test_match.py -q` → `29 passed in 3.16s`.
  - `uv run pytest --ignore=tests/cluster -q` → `342 passed, 8 skipped in 41.19s` (the 8 skips are the real-shop tests gated on `PAGER_DUEL_REAL_SHOP=1`, pre-existing).
- **Static checks and gates:**
  - `uv run ruff check` → `All checks passed!`
  - `uv run pyright` → `0 errors, 0 warnings, 0 informations`
  - `uv run python gates/run.py` → `gate: no_home_paths / recording_schema / strict_types`, exit 0 (this revalidates every committed recording under `recordings/`).
- **Commit shape.** Title and body match the brief's Step 5 (`feat(match): refusal stops and per-call cost in the recording`), ends with `Assisted-by: Qwen4-35B-A3B`. 129 insertions across 5 files, well under the 400-line guidance. `docs/plans/m3.md` change is only the five Step 1–5 checkboxes for Task 2, as the plan requires.
- **Public-safety.** No private path, name or machine detail in the diff (`grep -nE "/home/|dharr|C:\\\\|\.local|@.*(com|org|io)"` over the diff: no matches). Test fixtures use synthetic names (`fake-hosted`, `fake-model`).
- **Global constraints.** No tool, prompt or referee change (frozen per m3 plan); the diff touches only the loop's stop mapping, the step serializer and tests. Tests and CI call no hosted model (both new match tests use fakes).
- **Not run here (permitted-commands limit):** `tests/cluster` (needs Docker). Read instead: `tests/cluster/test_match.py:44` builds `Usage(input_tokens=0, output_tokens=0)` — a local usage, so its steps events keep the unchanged shape.

## Verdict

Verdict: PASS — 1 finding, 0 blocking; the change implements the brief exactly, the local recording's shape is provably unchanged, and the gate chain passes untouched.

## Check

Checked: commit 19bbf3f (branch feat/refusal-stops-cost), against the findings in `.superpowers/sdd/m3/task-2-review.md`.
Inputs read: the review, `.superpowers/sdd/m3/review-9a4cdf4..19bbf3f.diff`, `.superpowers/sdd/m3/task-2-brief.md`, and `tests/test_match.py` (helper `_play` at lines 173-196, the new test at 254-282, the direct-`play_match` call sites at 510, 542, 571), plus `src/pager_duel/match.py:340` (`keep_cluster` default).

## Finding 1: The new hosted-match test re-wires `play_match` instead of using the `_play` helper — NOT blocking

**Verdict: CONFIRMED** (non-blocking; the evidence is accurate, nothing observable in behavior).

### Restated finding

`tests/test_match.py:265` (`test_hosted_steps_carry_their_cost_and_cache_tokens`) calls `match.play_match(...)` inline with the full kwarg set (`recorder_dir`, `kubeconfig`, `client_factory`, `check_runner`, `teardown`, `breaks_dir`), while the existing `_play` helper (`tests/test_match.py:173`) already takes an `agent_factory` and supplies exactly this wiring. Consequence: a signature or harness change must be applied at this call site separately from the others — small maintenance duplication, no behavioral effect.

### What I verified

1. **The inline call exists as described.** Reading `tests/test_match.py:254-282`: the test builds a `HostedAgent` factory and then calls `match.play_match(_plan(), agent_factory=make, recorder_dir=tmp_path, kubeconfig=KUBECONFIG, client_factory=..., check_runner=_fake_rounds(client), teardown=lambda: None, breaks_dir=BREAKS)` — the full kwarg set, inline. Confirmed.

2. **`_play` would cover this test.** Reading `tests/test_match.py:173-196`: `_play` takes `agent_factory: match.AgentFactory | None` and forwards exactly the same wiring (`recorder_dir`, `kubeconfig`, `client_factory=lambda: (client, client)`, `check_runner` default `_fake_rounds(client)`, `teardown` default `lambda: None`, `breaks_dir=BREAKS`). It only refuses plans with `break_name is None` (line 183-184), and this test plays the scripted `standin-wrong-port` break via `_plan()`, so `_play(_plan(), client, tmp_path, agent_factory=make)` is a valid equivalent call. Confirmed.

3. **The wiring is equivalent, not just similar.** The inline call omits `keep_cluster`; `_play` passes `keep_cluster=False` and `play_match`'s default is also `False` (`src/pager_duel/match.py:340`: `keep_cluster: bool = False`), so substituting `_play` would change nothing. `_play`'s own `load_break` call would be redundant when `agent_factory` is passed but harmless. Confirmed.

4. **The "not unprecedented" claim holds.** `rg -n "match.play_match" tests/test_match.py` shows direct calls at lines 265 (new test), 510, 542, 571:

```
186:    return await match.play_match(      <- inside _play
265:    result = await match.play_match(    <- new hosted test
510:        await match.play_match(         <- test_malformed_break_or_checks_still_tear_down
542:    result = await match.play_match(    <- free-break test
571:    result = await match.play_match(    <- free-break, no-change test
```

   Lines 542 and 571 are the free-break tests the review cites; their docstring (lines 537-540) states the wiring mirrors `_play` minus the script load because `_play` cannot take `break_name=None` — a documented reason. The new hosted test has no such constraint, which is exactly what the finding says: this duplication is avoidable.

5. **The test passes and there is no behavioral effect.**

```
$ uv run pytest tests/test_match.py::test_hosted_steps_carry_their_cost_and_cache_tokens \
    tests/test_match.py::test_a_local_match_records_no_cost_or_cache_keys \
    tests/test_agents.py::test_api_level_refusal_stops_the_loop -q
...                                                                      [100%]
3 passed in 0.62s

$ uv run pytest tests/test_agents.py tests/test_match.py -q
.............................                                            [100%]
29 passed in 3.19s
```

### Reasoning

Every factual claim in the finding reproduces: the inline call, the helper's signature, the equivalence of the wiring, the existing direct-call precedent, and the test's passing state. The consequence is maintenance duplication only, and the review correctly marks it non-blocking — the direct-call pattern has documented precedent in this file for cases `_play` cannot serve, and the hosted test's inline wiring works today. The finding is accurate as filed; the fix, if taken, would be swapping the inline call for `_play(_plan(), client, tmp_path, agent_factory=make)`.

## Summary

1 finding checked: 1 confirmed (non-blocking), 0 rejected. No confirmed blocking finding.

## Response

One finding, confirmed by the checker, non-blocking: the new hosted-cost
test re-wired `play_match` inline instead of using the existing `_play`
helper, duplicating the harness wiring. Fixed in commit 59d34ca: the test
now calls `_play(_plan(), client, tmp_path, agent_factory=make)`. The
checker had verified the wiring equivalent before the fix (same kwargs,
`keep_cluster` False either way), so this is a test-only refactor with no
behavior change and no test-first requirement: `uv run pytest
tests/test_agents.py tests/test_match.py -q` passed 29 before and after
(3.19s and 3.29s).
