# Review record: plan-ticks

The review loop for the seven checkbox ticks that finish milestone 3's plan: task 8's steps
went unticked in the milestone pull request (#78), and this PR ticks them. A fresh subagent
reviewed the diff and verified every tick against the repo and the GitHub state; a second
fresh subagent tested the one finding. Neither saw the controller's reasoning. Their reports
follow as written, headings demoted to fit this record, then the response.

## Review


Branch `docs/m3-plan-ticks`, one commit `a263195 docs(plans): tick milestone 3's
task-8 steps`. The diff changes only `docs/plans/m3.md`: 7 lines, each `- [ ]`
to `- [x]`, exactly task 8's steps 1-7 (`git diff main...HEAD --numstat`:
`7 7 docs/plans/m3.md`; the diff contains no other hunk). The diff matches
`.superpowers/sdd/m3/plan-ticks-package.md`.

### Evidence per ticked step

- **Step 1** — `gh issue view 76`: issue #76 exists, state OPEN, single label
  `parked`, title exactly `M3: gpt-oss-120b runs need the owner to start its
  server`. The body records what was tried, what is needed, and the play
  commands, with no private paths. Ticked: correct.
- **Step 2** — `recordings/m3/20261217T112039Z-real-proxy-wrong-port.jsonl` is
  committed and its 7 hosted steps carry `"model": "claude-sonnet-5-5"` with a
  verdict event. Cache reads: the first hosted call creates the prefix
  (`cache_creation` 2565, `cache_read` 0, as designed), then every later call
  reads back and climbs 2565 → 38,626 — not zero everywhere, so no silent
  invalidator. Ticked: correct.
- **Step 3** — `recordings/m3/20261217T115940Z-real-proxy-wrong-port.jsonl`
  carries 9 `"claude-opus-5-5"` steps and a verdict event
  (`"lost: checks did not still pass after the restart"`), standing beside the
  win as the plan requires. Ticked: correct.
- **Step 4** — two free-mode recordings are committed
  (`20261217T123730Z-free.jsonl`, `20261217T132619Z-free.jsonl`), both with
  hosted `claude-sonnet-5-5` breaker steps and no verdict — the two recorded
  refusals `docs/milestones/3.md` describes, within the plan's at-most-two
  attempts, every recording kept. The $20-remaining precondition held ($0.46
  committed of the $400 cap). Ticked: correct.
- **Step 5** — `docs/milestones/3.md` exists with
  `Recording: recordings/m3/20261217T112039Z-real-proxy-wrong-port.jsonl`
  (a recording that holds a verdict event) and
  `Verdict: won: hold passed, fix survived restart, no regressions`, which
  matches the recording's verdict `why` character for character. Ticked:
  correct.
- **Step 6** — rerun on this tree: `uv run python gates/run.py` exit 0 (four
  gates: no_home_paths, recording_schema, recording_validation, strict_types);
  `uv run pytest --ignore=tests/cluster -q` green (492 passed, 9 skipped). A
  scan for key material in `recordings/` and `docs/` found no real keys — the
  only `sk-ant-…` strings are the documented synthetic test sentinels in review
  records. Not re-run here: the `kind get clusters` check, because this review's
  process rules forbid running kind; the milestone PR merged with the `gate`
  check green and this tree passes the gates now. Ticked: correct.
- **Step 7** — `gh pr view 78`: PR #78 state MERGED at
  `2026-12-17T14:21:36Z`, merge commit `674af45` (the parent of this branch's
  commit), title `feat(milestone): milestone 3, any model on either side`, body
  ending with `Assisted-by: Qwen4-35B-A3B`, and `docs/reviews/milestone-3.md`
  committed. Ticked: correct.
- **Nothing else in the plan changed, nothing missed.** No `- [ ]` remains
  anywhere in `docs/plans/m3.md` (tasks 1-8 all ticked), and the commit ticks
  only task 8's seven steps — no step ticked that should not be.

### Findings

### 1. Issue #76's free-mode mirror command cannot run as written (non-blocking)

- **Place:** issue #76 body, the second command under "Then the builder plays";
  enforced by `src/pager_duel/cli.py` lines 418-421.
- **Problem:** the body gives
  `pager-duel match --breaker-model gpt-oss-120b --on-call qwen4-35b --shop real --break real-proxy-wrong-port`,
  passing `--breaker-model` and `--break` together. The CLI refuses exactly that
  combination: `--breaker-model picks the breaker of a free match; --break plays
  the scripted breaker. Pass --breaker-model or --break, not both.` The plan's
  step 1 asks for "the free-mode mirror with `--breaker-model gpt-oss-120b`" —
  a free match carries no `--break`.
- **What goes wrong:** whoever follows the issue literally (the owner reading
  it, or the builder resuming from it) gets an immediate exit on the second
  command instead of the intended two-hour free match. The tick of step 1 is
  still earned — the issue exists, is labelled `parked`, and its body carries
  the account — so this does not block the tick commit.
- **Blocking:** no. Fix by editing the issue body (drop `--break
  real-proxy-wrong-port` from that command) in this or a follow-up; no repo
  file changes.

RESULT: 1 findings, 0 blocking

## Check


### Finding 1. Issue #76's free-mode mirror command cannot run as written (non-blocking)

Verdict: CONFIRMED.

### Evidence

- Issue #76 body (`gh issue view 76`, state OPEN, label `parked`) gives the second
  command as
  `timeout 7200 uv run pager-duel match --breaker-model gpt-oss-120b --on-call qwen4-35b --shop real --break real-proxy-wrong-port`.
- `src/pager_duel/cli.py:552` — `free = args.break_name is None`, so `--break real-proxy-wrong-port`
  makes the run scripted, not free.
- `src/pager_duel/cli.py:418-422` — `_model_gates` raises `SystemExit` when
  `not free and args.breaker_model is not None`:
  `--breaker-model picks the breaker of a free match; --break plays the scripted breaker. Pass --breaker-model or --break, not both.`
  This fires before `cluster_up` and before any model call, so the command exits immediately.
- Reproduced without touching the cluster or the model server: a scratch script parsed the exact
  command with `build_parser()` and called `_model_gates` only.
  Output: `argparse: parsed OK; break_name = real-proxy-wrong-port breaker_model = gpt-oss-120b`
  then `gate: SystemExit -> --breaker-model picks the breaker of a free match; --break plays the scripted breaker. Pass --breaker-model or --break, not both.`
- Extra fact the review did not note: removing `--break` alone is not enough. The corrected
  `match --breaker-model gpt-oss-120b --on-call qwen4-35b --shop real` still exits:
  `gpt-oss-120b needs --model-url naming the owner-started model server's address`
  (`src/pager_duel/cli.py:432-433`, which applies to gpt-oss-120b on either side). The issue's
  body would need both edits: drop `--break real-proxy-wrong-port` and add `--model-url
  http://127.0.0.1:<port>`. The plan's step 1 phrasing ("the free-mode mirror with
  `--breaker-model gpt-oss-120b`") has the same gap, but step 1's own words do not contradict
  the CLI, and the tick concerns the issue's existence, label and body, not the command text.
- Control: the issue's first command (`--on-call gpt-oss-120b --model-url ... --break real-proxy-wrong-port`)
  passes the same gate check (`gate passed`), so only the second command is broken.

### Effect on the ticks

The finding is about the issue body, not the diff. The diff (`git diff main...HEAD --numstat`:
`7 7 docs/plans/m3.md`, 14 changed lines all checkbox lines) ticks exactly task 8's steps 1-7;
step 1's tick is earned because issue #76 exists, is labelled `parked`, and its body carries the
account. The seven ticks remain correctly done; the issue body still needs the fix (owner action,
not a repo change).

RESULT: 1 confirmed, 0 rejected

## Response

The checker confirmed the finding and rejected none, adding one edit the review had not noted: even without `--break`, a `gpt-oss-120b` side requires `--model-url` (src/pager_duel/cli.py:432-433).

Fixed outside the repo. Issue #76's body now gives the runnable free-mode mirror — `match --breaker-model gpt-oss-120b --model-url http://127.0.0.1:<port> --on-call qwen4-35b --shop real`, no `--break`, with a line saying why — and the edit was re-read from the issue after writing to confirm it landed. No repo file changed: the tick commit stands as it is. The reviewer and the checker both verified all seven ticks are earned, and the plan's step-1 wording ("the free-mode mirror with `--breaker-model gpt-oss-120b`") was never wrong — the broken command existed only in the issue body this session wrote, which is where the fix belongs.

This is a documentation fix with no behavior change, so the failing-test-first rule does not apply; the CLI's refusal of `--break` with `--breaker-model` is itself pinned by tests, and the checker reproduced the immediate exit through a parse-only script.
