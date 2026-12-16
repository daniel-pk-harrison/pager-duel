# Review: milestone 1, one real match

Branch `feat/milestone-1`, base `d5bbe95` (main after PR #31), head at review time `5c9cd9f`.
The review loop ran per AGENTS.md: one reviewer subagent, then one checker subagent, one after the other.
Both reports are copied verbatim below; the fixes they triggered land in `85c7a7c` and `1de1141`, and the Response section reports the gates at the fixed head.

Sanitization note: the checker's Finding 1 evidence quotes `xxd` output that included absolute repository paths in the file headers.
The repo-root prefix is stripped from those two lines here, making them repo-relative; every other character is verbatim.
A literal scan of this record for home paths, Windows paths and user directories comes back clean.

## Review

**Verdict: 0 blocking, 3 non-blocking; spec compliance: pass.**

## Findings

### 1. Two new files end without a newline (non-blocking)

- Place: `breaks/real-proxy-wrong-port.json` (last line) and `docs/milestones/1.md` (line 44), both flagged `\ No newline at end of file` in the diff.
- Problem: the files' final lines have no trailing newline.
- What goes wrong: diff noise on the next edit to either file; some tools and linters warn. Cosmetic only.
- Blocking: no.

### 2. Warm-up polling reads on the "healthy start" rule, disclosed but worth a second look (non-blocking)

- Place: `src/pager_duel/match.py` play_match step 1 (the `while healthy.failed and time.monotonic() < deadline` loop) and the new `warmup_s`/`warmup_gap_s` plan fields.
- Problem: the north star's order of play says "Healthy start. The referee confirms every customer check passes. If not, there is no match." The diff turns the single measurement into a 600-second poll.
- What goes wrong if wrong: a match could in principle start on a shop the referee never saw fully healthy on the first read. That does not happen here: the loop still requires a full round to pass before the break, every failed attempt is recorded as a `warmup` round (the recording holds six), the budget is bounded, and the change is justified by the north star's own trial finding that the shop "was not healthy out of the box". A shop that never warms up still ends the match with no verdict. The referee's accept condition is unchanged, only the cold-start tolerance is added, and it is disclosed in the recording's `limits` and in the code.
- Blocking: no. Noted so the check reviewer can confirm the reading.

### 3. The repair-retry test keys off a call counter (non-blocking)

- Place: `tests/test_match.py`, `test_repair_round_waits_out_the_referees_own_restart` — the fake world fails exactly when `calls["n"] == 4`.
- Problem: the test breaks silently if the referee's round order ever gains or loses a round before the repair phase, because "call 4" is coupled to the whole sequence (after-break, no-action, repair attempt 1...).
- What goes wrong: a future reorder turns this into a false-fail or, worse, a test that passes for the wrong reason.
- Blocking: no. It does prove the behavior the commit claims (a failed repair attempt is retried and recorded, and validation passes on the recovering round).

## What was checked and passed

### Spec compliance (brief vs diff)

- Break script exists: `breaks/real-proxy-wrong-port.json`, a single `update` to `Service/frontend-proxy`, `spec.ports.0.targetPort` 8080 -> 53117. The recorded `break` event's diff matches the script exactly. Frontend-proxy is not in the off-limits inventory (the match event's inventory lists the grafana/flagd/configmaps only).
- Milestone file `docs/milestones/1.md` exists with the exact lines `Recording: recordings/m1/m1-first-match.jsonl` and `Verdict: won: hold passed, fix survived restart, no regressions`, plus "what can now be shown", the one-command line, and the probe's Task 12 answer as the brief requires.
- Recording `recordings/m1/m1-first-match.jsonl` is committed (28 lines).
- Plan checkboxes: Steps 1-4 of Task 16 ticked in `docs/plans/m1.md` with outcome notes; Step 5 correctly unticked (this review is that step's loop).
- The referenced probe recording `recordings/probe-qwen4-breaker.jsonl` exists and holds what the milestone says: 18 steps, 27 tool calls, stopped by `done`.

### The recording is honest

Recomputed with the repository's own modules (`pager_duel.recording.read_events`, `pager_duel.referee.recompute_verdict`):

- First event is the schema event, `version: 1` matching `SCHEMA_VERSION`, `writer_version` a non-empty string.
- Event types are all in the gate's allowlist: schema, match, health, checks, break, steps, verdict.
- `recompute_verdict(events)` returns `won=True, why="won: hold passed, fix survived restart, no regressions"` — identical to the verdict event's own `won`/`why` and to the milestone's `Verdict:` line.
- The after-break, no-action and replay rounds all fail the same set of all ten checks (`add-to-cart, cart-persistence, catalog-api, checkout, checkout-again, health, home, product-detail, product-detail-second, view-cart`), so `replay_same_failure` holds on the recorded data; the recorded validation event says all five rules passed.
- The health event passed with zero failures; six failed warmup rounds are recorded before it.
- The on-call steps event: 22 steps, 40 tool calls (counted from the events: k8s_get 14, metric_query 8, k8s_list 5, trace_query 4, log_query 4, k8s_events 2, k8s_logs 1, repair_restore 1, repair_patch 1), `stopped_by: done`, model `qwen4-35b` on every step. Step 13 `repair_restore` on `Service/frontend-proxy` refused with "no known-good manifest for Service/frontend-proxy"; step 14 `repair_patch` set `targetPort` 8080. The final step text names `frontend-proxy`'s `targetPort` 8080->53117 and that the change came from a non-Helm client. Every factual claim in the milestone file about the match matches the recording.
- The alert sent to the on-call carries only the customers' symptoms (check names and connection errors), no cause, break name or diff.
- No secrets: no `sk-`/API-key/Bearer strings; no `/home/`, `/mnt/`, user names, or Windows paths anywhere in the recording or the new committed strings. `localhost:8080`/`localhost:9090` occurrences are in-cluster endpoints.

### The referee was not weakened

- `git log --stat d5bbe95..5c9cd9f`: only five files under `src/` context — `match.py` and `tools.py` were touched. `referee.py`, `checks.py`, `prompts/`, `agents.py`, `monitoring.py` are untouched by all five commits. No validation rule, customer check, refusal detector or prompt was edited.
- `tools.py`'s change is serialization only: results over `MAX_RESULT_CHARS` (12,000) are capped head-and-tail with an explicit truncation marker. It applies through the single `make_server` path both sides share, so it is fair, and it makes agent context overflow impossible from one huge log dump — which strengthens, not weakens, the evidence.
- `match.py`'s changes are measurement-wait changes, not decision changes: `settled_round` is used only where the referee itself restarted the workloads (`repair`, `post-restart`, `reset`); every failed attempt is recorded and the last attempt decides, so a shop that never serves again still fails honestly. Hold rounds, after-break, no-action and replay remain single measured rounds. `judge` is unchanged.
- The warm-up is the one behavioral reading worth noting (finding 2); it does not alter the referee's accept condition.

### Product-code changes are justified and tested

- Warm-up (`71ee698`): the shop cold-starts (north star section 5 records this); test `test_healthy_start_polls_until_the_cold_shop_warms_up` proves failed attempts are recorded and the match plays on the passing round.
- Settled rounds (`1f0fd5b`): the real shop's workloads have no readiness probes, so a fixed 10 s settle measures mid-rollout; the recording shows why it was needed (post-restart rounds 1-2 failed with all ten checks while the wave landed, round 3 passed). Test `test_repair_round_waits_out_the_referees_own_restart` proves the retry, the recording of the failed attempt, and that validation passes on the recovering round.
- Tool-result cap (`3fa0f58`): the agent history is never truncated, so one megabyte-scale tool result could overflow context alone; test `test_a_huge_tool_result_is_capped_with_a_marker` proves the cap, the marker and that small results pass through untouched.
- Each commit is atomic and scoped; no dead code or speculative fields beyond the four plan knobs, all recorded in the match event's `limits` and visible in the recording.

### Gates and checks run by this review

- `uv run python gates/run.py` — exit 0: `no_home_paths`, `recording_schema`, `strict_types` all pass. The `recording_schema` gate independently enforces the milestone `Recording:` line resolves and the verdict recomputes.
- `uv run pytest --ignore=tests/cluster -q` — `318 passed, 8 skipped in 37.66s`.
- `uv run pyright` — `0 errors, 0 warnings, 0 informations`.
- `uv run ruff check .` — `All checks passed!`.
- `tests/cluster/test_*.py` exists (AGENTS.md milestone rule).

Scratch scripts used for the recomputation lived in `/tmp/pager-duel/review16/` and were deleted after the review.

## Check

**Verdict: 3 confirmed, 0 rejected, of 3 findings.**

All three findings are the reviewer's non-blocking observations; each reproduces as stated. Spot-checks of the reviewer's "checked and passed" claims all held; two small wording corrections are noted at the end.

## Finding 1: Two new files end without a newline — CONFIRMED

Command:

```sh
for f in breaks/real-proxy-wrong-port.json docs/milestones/1.md; do tail -c 1 "$f" | xxd; done
```

Real output:

```
breaks/real-proxy-wrong-port.json:
00000000: 5d                                       ]
docs/milestones/1.md:
00000000: 73                                       s
```

Last bytes are `]` and `s` — no `0x0a` on either file, matching the diff's `\ No newline at end of file` markers. Cosmetic, as stated.

## Finding 2: Warm-up polling reads on the "healthy start" rule — CONFIRMED (reading verified)

The poll is in `src/pager_duel/match.py` play_match step 1 (lines 335–345): `healthy = world.check()` then `while healthy.failed and time.monotonic() < deadline` with `deadline = time.monotonic() + plan.warmup_s`; `warmup_s: float = 600.0` and `warmup_gap_s: float = 2.0` at lines 79–80. Every failed attempt is emitted as a `checks` event with `"phase": "warmup"` (line 340), and if no round passes inside the budget the match returns `MatchResult(None, None, recording)` — no verdict (lines 344–345).

The reviewer's mitigating claims all check out against the recording:

- Six warmup rounds recorded: scratch script over `recordings/m1/m1-first-match.jsonl` printed `warmup rounds: 6`.
- The health event passed with zero failures: `health passed: True`, `failed: []`, all ten checks in `passed`.
- Disclosed in the match event's limits: `warmup_s: 600.0 warmup_gap_s: 2.0` appear in `limits`.
- The north star's justification is real: `docs/north-star.md` line 131 records "The shop was not healthy out of the box. In chart 0.43.1 one service ran out of memory at its default limit."
- The referee's accept condition is unchanged: the health gate still requires a full round to pass; only cold-start tolerance was added.
- Test `test_healthy_start_polls_until_the_cold_shop_warms_up` exists (tests/test_match.py:275) and passes (see spot-checks).

The reading holds: this is a measurement-wait change on the healthy start, disclosed in code and recording, and the referee's decision rule is intact.

## Finding 3: The repair-retry test keys off a call counter — CONFIRMED

`tests/test_match.py` line 322: the fake `rollout_landing` returns an all-fail round exactly when `calls["n"] == 4`. The sequence coupling is real and documented by a sibling test in the same file: line 407's comment `if calls["n"] <= 5:  # health, after-break, no-action, repair, replay` shows the counter spans the whole match, so "call 4" is the repair round's first attempt only because of that fixed order. A reorder before the repair phase would silently shift which round fails.

The behavior the commit claims is still proven today: the test asserts `repairs == [True, False]`, validation passes, verdict won — and it passes (see spot-checks). Non-blocking, as stated.

## Spot-checks of the reviewer's "checked and passed" claims

All re-run by me, at the branch head:

- **Verdict recomputes.** Scratch script importing `pager_duel.recording.read_events` and `pager_duel.referee.recompute_verdict`: `recompute: Verdict(won=True, why='won: hold passed, fix survived restart, no regressions')` — identical to the verdict event's own `won`/`why` and to the milestone's `Verdict:` line. First event is the schema event, `version: 1` matching `SCHEMA_VERSION`, `writer_version` non-empty. 28 events; types are exactly schema, match, checks, health, break, steps, verdict.
- **Referee side untouched.** `git diff --stat d5bbe95..5c9cd9f -- src/pager_duel/referee.py src/pager_duel/checks.py src/pager_duel/prompts src/pager_duel/agents.py src/pager_duel/monitoring.py` printed nothing (empty stat). Only `match.py` and `tools.py` changed under `src/` (confirmed by the range's full `--stat`: 8 files, 252 insertions, 13 deletions).
- **Break script matches the recording.** `breaks/real-proxy-wrong-port.json` is one `update` of `Service/frontend-proxy`, `spec.ports.0.targetPort: [8080, 53117]`; the recorded `break` event's diff is byte-identical in content. `Service/frontend-proxy` is not in the recorded inventory (grafana/flagd/jaeger/prometheus/opensearch/otel-collector ConfigMaps, Deployments and Services only).
- **Validation rules.** The recorded `break` event's `validation` field shows all five rules passed (`checks_fail`, `inside_shop`, `no_self_heal`, `repair_heals`, `replay_same_failure` all true). After-break, no-action and replay rounds each failed the same all-ten set, so `replay_same_failure` holds on the recorded data. Hold rounds 1–3: zero failures. Post-restart and repair rounds: rounds 1–2 fail all ten, round 3 passes — the recording shows the settled-round retry doing its job.
- **On-call steps.** 22 steps, 40 tool calls, `stopped_by: done`, model `qwen4-35b` on every step. Tool distribution matches the review exactly: k8s_get 14, metric_query 8, k8s_list 5, trace_query 4, log_query 4, k8s_events 2, k8s_logs 1, repair_restore 1, repair_patch 1. `repair_restore` on `Service/frontend-proxy` refused with `"no known-good manifest for Service/frontend-proxy"`; `repair_patch` set `targetPort: 8080`. Final step text names the fault and the non-Helm client. (See correction 2 below on the step numbers.)
- **Alert carries no cause.** The on-call alert contains only check names and connection errors; a substring scan found no `frontend-proxy`, `53117`, `targetPort`, `8080` or `break` in it.
- **No secrets or private paths.** Regex scan of the recording for `sk-`, `Bearer`, `api_key`, `/home/`, `/mnt/`, `ANTHROPIC_API_KEY`: zero hits each. (My first scan's `C:\\` pattern hit 3 times; on inspection all three were the tail of `grpc:\n` inside escaped YAML tool output — false positives, not Windows paths.)
- **Tool cap is one shared path.** `MAX_RESULT_CHARS = 12_000` with head-and-tail capping in `tools.py` (lines 71, 401–405); `match.py` builds both sides through the single `make_server` (match.py:191).
- **Gates green.** `uv run python gates/run.py` — `no_home_paths`, `recording_schema`, `strict_types`, exit 0.
- **Fast suite green.** `uv run pytest --ignore=tests/cluster -q` — `318 passed, 8 skipped in 37.59s`.
- **Static checks green.** `uv run pyright` — `0 errors, 0 warnings, 0 informations`. `uv run ruff check .` — `All checks passed!`.
- **The three cited tests.** `uv run pytest tests/test_match.py::test_repair_round_waits_out_the_referees_own_restart tests/test_match.py::test_healthy_start_polls_until_the_cold_shop_warms_up tests/test_tools.py -q` — `11 passed in 0.61s`.
- **AGENTS.md milestone rules.** `tests/cluster/test_checks.py`, `test_cluster.py`, `test_kubeclient.py`, `test_match.py` exist. Probe recording `recordings/probe-qwen4-breaker.jsonl` exists: 18 steps, 27 tool calls, `stopped_by: done` — exactly what the milestone file claims.
- **Plan checkboxes.** Steps 1–4 of Task 16 ticked with outcome notes; Step 5 of Task 16 (the review loop) unticked.

## Corrections to the reviewer's wording (verdicts unaffected)

1. "The recorded validation event says all five rules passed" — there is no standalone `validation` event type; the five rules are a `validation` field inside the `break` event. The substance is right.
2. "Step 13 `repair_restore` ... step 14 `repair_patch`" — the recorded `index` fields are 12 and 13 (0-based); the reviewer's 13/14 are 1-based counts. Same calls, same substance.

Scratch scripts lived in `/tmp/pager-duel/check16/` and were deleted after this check.

## Response

The checker confirmed all three findings and rejected none; none were blocking.
Finding 1 and finding 3 are fixed.
Finding 2 gets no code change, with the reason written below.
The checker's two wording corrections are noted at the end.

### Finding 1: trailing newlines — fixed in `85c7a7c`

A trailing newline is appended to `breaks/real-proxy-wrong-port.json` and `docs/milestones/1.md`.
Verified with `tail -c 1 <file> | xxd -p`: both files now end in `0a`.
File hygiene only, no behavior change, so no test is named.

### Finding 2: warm-up polling reads on the "healthy start" rule — no code change

The referee's accept condition is unchanged: the match proceeds only when a full health round passes, and if the warm-up budget runs out the match ends with no verdict (`match.py` returns `MatchResult(None, None, recording)` when no round passes inside the budget).
What the diff adds is cold-start tolerance for the measurement, and everything about it is disclosed: every warm-up attempt is recorded as a `checks` event with phase `warmup` (six in the recording), and the budget appears in the match event's `limits`.
The north star's own trial finding justifies the tolerance — it records that "The shop was not healthy out of the box. In chart 0.43.1 one service ran out of memory at its default limit." (`docs/north-star.md` line 131).
Reverting to a single measurement would regress the evidence from the implementer's first real run: the cold shop failed its health checks with timeouts and no match could be played against it at all.
The repo's own live test, `tests/real/test_real_shop.py`, already documents warm-up polling against the real shop for the same reason.
The finding itself is non-blocking and says "Noted so the check reviewer can confirm the reading" — the checker confirmed the reading and every mitigating claim.
The reason for no change is this section.

### Finding 3: the repair-retry test keys off a call counter — fixed in `1de1141`

The fake world's fiction now keys on world state instead of a sequence position: the first round measured healthy after the world has been seen broken fails once (a spent-once latch), and every other round reads the world state through `_fake_rounds`.
The re-keyed fiction lands on the same round as the counter did.
A probe script over the fake match (scratch, deleted after) printed the natural timeline — calls 1 to 9: health (passes), after-break (fails), no-action (fails), repair attempt 1 (passes), replay (fails), hold rounds 1–2 (pass), post-restart (passes), reset (passes) — so "the first healthy round after the world was seen broken" is exactly call 4, the repair round's first attempt.
The re-keyed test still catches the regression it exists for: with `settled_round` temporarily mutated to a single attempt (edit reverted, `git diff` empty afterwards), it fails with `1 failed ... Right contains one more item: False` — `[True]` against `[True, False]`, the same failure shape as the original test-driven evidence.
This is a test-only change; the product code is untouched, and the assertions (`repairs == [True, False]`, validation passed, verdict won) are unchanged.

### The checker's two wording corrections

There is no standalone `validation` event type: the five rules are a `validation` field inside the `break` event.
The recorded repair-call `index` fields are 12 and 13 (0-based); the reviewer's 13/14 were 1-based counts.
Both notes are recorded here so a later reader of the recording is not confused; neither changes product behavior.

### Gates at the fixed head `1de1141`

- `uv run ruff format .` — `94 files left unchanged`.
- `uv run ruff check .` — `All checks passed!`.
- `uv run pyright` — `0 errors, 0 warnings, 0 informations`.
- `uv run pytest --ignore=tests/cluster -q` — `318 passed, 8 skipped in 37.65s`.
- `uv run python gates/run.py` — exit 0: `no_home_paths`, `recording_schema`, `strict_types`.
