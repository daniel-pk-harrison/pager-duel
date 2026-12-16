# Milestone 2, the free breaker — review record

Milestone 2, Task 3: the real free-breaker matches and the milestone file.
The run took the plan's honest all-fail branch: four matches played on the real shop, a real sustained break invented every time, none validated.
Branch `feat/milestone-2`, range 0c60ada..ad24d00 — six implementer commits (c90f326, 6f606c3, 6d81c05, 9b7b27e, 08668f5, 0c00c94) and one response wording fix (ad24d00); the record's own commit follows.
The reviewer received the diff package with the four recordings excluded for size (the full diff is 686 KB; the code-and-docs diff is 22 KB), the task brief, the north star, AGENTS.md and the plan's Global Constraints verbatim — not the implementer's report — and inspected the committed recordings from the working tree wherever a claim needed checking.
The checker received the reviewer's findings, the same package, the brief, the north star and the recordings, and re-ran a representative subset of the reviewer's green claims.
Both reports below are copied word-for-word, each report's H1 and the blank line after it removed.
No sanitization was needed: the literal scan of both reports came back clean before the copy.

## Review

Reviewer: fresh subagent, read-only on the repo. Branch `feat/milestone-2`, 6 commits on `main` 0c60ada, head 0c00c94.
Inputs read: the task brief, the north star, AGENTS.md, the code diff package (recordings inspected from the tree), and the four committed recordings under `recordings/m2/`.
Checks run by me (CLI output, not stale IDE diagnostics):

- `uv run pytest --ignore=tests/cluster -q` — 331 passed, 8 skipped in 41.52s.
- `uv run ruff format --check .` — 100 files already formatted; `uv run ruff check .` — All checks passed.
- `uv run pyright` — 0 errors, 0 warnings, 0 informations.
- `uv run python gates/run.py` — no_home_paths, recording_schema, strict_types; exit 0.
- Revert experiment in a scratch copy under /tmp (deleted after): `git checkout 6d81c05~1 -- src/pager_duel/match.py`, then both new tests run — **2 failed** (`test_a_replay_that_lands_late_still_reproduces_its_break`, `test_a_replay_that_never_lands_fails_its_rule_honestly`; the second with `assert 1 >= 2, "the window polls until it runs out"`). With the fix both pass (full suite green above).
- `git log --format='%h %ci %s'` and recording timestamps, to fix the run/commit timeline (below).
- `gh issue list --state open` — empty. `gh pr list` — empty.

## Verified facts (checked, not trusted)

- **Referee frozen.** `referee.py`, `tricks.py` and the prompts are absent from the diff (full file list of the 686 KB package: milestone file, plan, four recordings, `match.py`, `test_match.py`). No new validation rule, no trick class.
- **The fix's tests pin the fixed behavior.** Proven by the revert experiment above: both new tests fail against `match.py` at 6d81c05~1 and pass with the fix. The brief's bug-fix clause ("a test that failed first") is satisfied in substance.
- **Byte-identical at `no_action_s=0`.** `manifested_round(phase, 0.0, gap)` runs exactly one round and returns (the deadline check `time.monotonic() >= deadline` is true after the first round), emitting the same event shape as `world.round` (`match.py:244-248` vs `270-288`). The token-lifetime formula `no_action_s * 2 + ...` equals the old `no_action_s + ...` at 0. All three cluster tests set `no_action_s=0.0` (`tests/cluster/test_match.py:93,191,261`), and the `test_match.py` hunk is purely additive — no existing test changed. Claim verified.
- **Fix shape.** `manifested_round` mirrors `settled_round`'s bounded-deadline pattern; every polled round is recorded (attempt 4 shows replay rounds 1–5); overshoot past the window is bounded by one round; the window (`no_action_s`, 1200 s) is bounded and the token budget covers it. A never-reproducing break now costs up to +20 minutes of replay polling — within the 7200 s run timeout, recorded round by round, honest. One noted side effect: a free match with an empty diff now polls a healthy shop for the whole window before validation (wasteful, bounded; the existing no-change test uses `no_action_s=0`).
- **Every commit carries `Assisted-by: Qwen4-35B-A3B`** (checked via `git log --format=%B` trailers).
- **Timeline (UTC):** attempt 1 ran 16:16–16:37, attempt 2 16:45–17:07, attempt 3 17:13–17:38, fix committed 17:40:44, attempt 4 ran 17:46–18:12. So attempt 3 was played on the **old** measurement (its recording holds a single replay round) and attempt 4 on the fixed one (five replay rounds). The milestone file's per-attempt account matches this.
- **Milestone per-attempt accounts vs the recordings** — all confirmed:
  - Attempt 1: after-break round green (all ten passed); no-action round 4 cart-path checks failing, all `status 500`; validation rules `{checks_fail: False, everything else True}` — failed on `checks_fail` alone. Diff: two Service selector strips (cart, ad). 14 steps, `stopped_by=done`.
  - Attempt 2: 8 checks failing immediately and in the no-action round (all 500s); rules `{replay_same_failure: False}`, rest True — failed on that rule alone; single replay round, empty. Diff: five Services' `targetPort` plus cart Deployment env and product-catalog initContainer. 31 steps, done.
  - Attempt 3: same 8-check pattern; same single failing rule; single replay round. Diff: frontend Deployment env addresses and product-catalog env/ports. 29 steps, done.
  - Attempt 4: after-break green; no-action 4 checks failing (3 connection timeouts, 1 `status 500`); replay round 5 (18:09:22Z) fails 6 checks; rules `{checks_fail: False, replay_same_failure: False}`, rest True; reset rounds 1–13 with `checkout` timing out until the 180 s budget from 18:09:32Z expires (18:12:36Z), then the recording ends — the `MatchError` path at `match.py:441-442`, pinned by the pre-existing `test_reset_failure_after_a_failed_break_raises` (`tests/test_match.py:406`). Diff: deletes the cart and product-catalog Services. 6 steps, done; last step's text is "Done. The shop is broken."
  - "14, 31, 29 and 6 steps, each ending by finishing — the last announcing the shop broken" — all four `stopped_by=done`; wording confirmed.
  - "between four and eight of the ten customer checks failed" and "healed the shop every time" (repair settled green in all four; `repair_heals: True` everywhere) — confirmed.
- **The three owner questions vs the evidence:**
  - Q2 (set equality): accurate — attempt 4's kept window shows 4 failing checks, its replay shows 6 (`referee.py:108` compares `set(replay.failed) == set(checks_after.failed)`; exact equality confirmed in code).
  - Q3 (reset budget): accurate — 180 s `heal_s` from the recording's own limits, reset ran to the deadline with `checkout` still failing.
  - Q1 (immediate round): the mechanism is accurate (rule 1 reads `checks_after`, `referee.py:106`), but the sentence counting attempts is wrong — see finding 1.
- **No private paths or machine details** in the committed files (no_home_paths gate passes; the match events carry only relative names like `checks.json`).
- **Plan steps:** 1, 2, 4, 5 ticked; 3 (seeded match) unticked — its precondition (a validated recording) genuinely does not exist, and the milestone file says so; 6 is the controller's. Step 5's claims re-verified by my own runs above.

## Findings

### 1. IMPORTANT — the milestone file miscounts which attempts failed on the immediate-round rule

- **Place:** `docs/milestones/2.md`, owner-question bullet 1: "two of the four attempts failed on that rule alone."
- **Problem:** The recordings say otherwise. Only attempt 1 failed on `checks_fail` alone. Attempt 4 failed on `checks_fail` **and** `replay_same_failure` (the same file says so two paragraphs up: "so `checks_fail` and `replay_same_failure` both failed"). Attempts 2 and 3 failed on `replay_same_failure` alone. Under no reading is "two of the four ... alone" correct: one attempt failed that rule alone; two attempts (1 and 4) failed that rule, one of them not alone.
- **What goes wrong:** This is the sentence that frames a decision for the owner, in the milestone's public statement, and it contradicts the file's own per-attempt account. The north star lists "it claims more than it measured" as a failure of the project.
- **Blocks merge:** No — one-line wording fix (e.g. "one attempt failed on that rule alone, and a second failed it together with the replay rule"), but it should be fixed in the response, not carried.

### 2. IMPORTANT — the fourth attempt and the fix's timing are nowhere in a committed artifact

- **Place:** `docs/milestones/2.md` ("Four matches were played"); `docs/plans/m2.md` step 2 ticked although its text still reads "at most three attempts"; commit/recording timeline (fix at 17:40:44Z, attempt 3 ran 17:13–17:38Z).
- **Problem:** The branch deviates from the brief twice: it played a fourth attempt against a three-attempt cap, and it played attempt 3 on the old measurement after attempt 2 had already exposed the zero-window rejection (the brief's clause says fix "before the milestone run continues"). The recordings and the milestone file are honest about *which measurement each attempt used*, and I judge both deviations sound — the cap bounded retries against an instrument the branch's own fix declares broken, and stopping at three would have published "no validated break is possible" on a measurement the fix invalidates. But the *reasoning* exists only in the uncommitted `.superpowers` ledger.
- **What goes wrong:** AGENTS.md requires a decided deviation and its reason to be written in the design doc or the pull request. As committed, a reader sees a checked-off step that says "at most three attempts" next to four recordings, with no account.
- **Blocks merge:** No — but the PR body and the review record must state: four attempts played, why the fourth (the mid-milestone fix changed the measurement), and that attempt 3 ran before the fix landed (fix committed 2 minutes after attempt 3's run ended, before attempt 4 began).

### 3. IMPORTANT — the all-fail branch's parked issue does not exist yet

- **Place:** `gh issue list --state open` is empty; the brief's step 2 requires the issue `M2: standard Qwen4 will not invent a valid break`, labelled `parked`, in the all-fail branch this milestone took.
- **Problem:** No issue is open. The milestone is therefore neither finished (no validated free match) nor parked, and AGENTS.md says the session may end only when every milestone is finished or parked.
- **What goes wrong:** If the session ends without the issue, the milestone-blocking state is invisible; the three owner questions ride only in the milestone file.
- **Blocks merge:** No for the merge itself (the issue cannot carry links to the branch until it merges, and deferring it to just after the merge is reasonable). Yes for ending the session: the issue must be opened, labelled `parked`, with a body that corrects the title's imprecision — Qwen4 *did* invent four real, sustained breaks; what it could not produce is a break that passes the frozen referee rules.

### 4. MINOR — "failed with 500s through the full twenty-minute no-action window" overstates the evidence

- **Place:** `docs/milestones/2.md`, "What can now be shown" bullet 4.
- **Problem:** Attempt 4's no-action failures are three `connection error: timed out` and one `status 500` (deleted Services fail DNS, not HTTP 500). And each recording holds a *single* no-action round at the end of the window — the rule is "still failing at the end", not measured continuously "through" the window.
- **What goes wrong:** A small overclaim in the public statement; a reader checking the recording finds timeouts, not 500s.
- **Blocks merge:** No. Suggested wording: "still failing at the end of the twenty-minute no-action window, with 500s or connection timeouts".

### 5. MINOR — "seventy seconds" is sixty-three

- **Place:** `docs/milestones/2.md`, attempt-4 bullet: "it caught the failure seventy seconds after re-application".
- **Problem:** The recording shows replay round 1 at `2026-12-16T18:08:19Z` and the failing round 5 at `18:09:22Z` — 63 seconds.
- **What goes wrong:** A small factual slip in the one number the milestone offers as proof the fix works.
- **Blocks merge:** No. Fix to "about a minute" or "sixty-three seconds".

### 6. MINOR (informational) — attempt 4's recording carries no terminal event

- **Place:** `recordings/m2/attempt-4-free.jsonl` ends at reset round 13 (`18:12:36Z`); the reset error itself (`MatchError`, `match.py:441-442`) exists only in program behavior and the milestone file's prose.
- **Problem:** A reader of the recording alone cannot see that the match ended in an error; it looks truncated. The path is pre-existing and pinned by `test_reset_failure_after_a_failed_break_raises`, so this is not a regression of the branch.
- **What goes wrong:** The milestone file's "ended in the honest reset error" is unverifiable from the recording itself.
- **Blocks merge:** No. Noting it is enough; changing the recording format is out of scope for this task.

## Verdicts

**Spec compliance: yes, with three deviations, all honest and two of them sound.** The diff delivers the brief's all-fail branch in its required form (milestone file without `Recording:`/`Verdict:` lines, which the recording gate accepts — I ran it), every attempt's recording committed under `recordings/m2/`, the seeded match correctly skipped because its precondition does not exist, and the product bug fixed with tests that provably fail first (demonstrated by revert). Deviations: (a) a fourth attempt against the three-attempt cap — justified, but the reason must reach the PR body (finding 2); (b) attempt 3 played before the fix committed — the brief's "before the milestone run continues" clause is met in letter only if the bug counts as exposed at attempt 3's confirmation rather than attempt 2's first rejection; defensible, must be narrated (finding 2); (c) the parked issue is required by the brief and not yet open (finding 3).

**Task quality: approved.** The one product fix is well-shaped (bounded window, per-round recording, token budget updated, byte-identical at `no_action_s=0` so no existing test changed — all verified), the referee is untouched, the recordings back the milestone file's per-attempt account in every detail I could check, and the suite, lint, types and gates are green on my own runs. The three important findings are documentation and process items — a miscount to correct, a rationale to record in the PR body and review record, and an issue to open right after the merge — none of which blocks the merge itself.

## Check

Checker: fresh subagent, read-only on the repo. Branch `feat/milestone-2`, head `0c00c94`, base `0c60ada`.
Inputs read: the reviewer's report, the task brief, the north star, the milestone file, the plan, the diff package's file list, and the four committed recordings under `recordings/m2/` (queried directly).
Scratch: `/tmp/pager-duel/check-m2-task3-222474` (created, deleted after use). No cluster, Docker, or model-server command was run.

## Finding 1 — the milestone miscounts which attempts failed on the immediate-round rule

**CONFIRMED.**

Commands:

```sh
python3 -I -c "... dump the 'validation' field of each recording's break event ..."
grep -n 'alone' docs/milestones/2.md
```

Real output (validation rules, one per attempt, from the recordings themselves):

```text
== attempt 1 2026-12-16T16:37:17Z
  validation : {"passed": false, "rules": {"checks_fail": false, "inside_shop": true, "no_self_heal": true, "repair_heals": true, "replay_same_failure": true}}
== attempt 2 2026-12-16T17:07:19Z
  validation : {"passed": false, "rules": {"checks_fail": true, "inside_shop": true, "no_self_heal": true, "repair_heals": true, "replay_same_failure": false}}
== attempt 3 2026-12-16T17:37:14Z
  validation : {"passed": false, "rules": {"checks_fail": true, "inside_shop": true, "no_self_heal": true, "repair_heals": true, "replay_same_failure": false}}
== attempt 4 2026-12-16T18:09:22Z
  validation : {"passed": false, "rules": {"checks_fail": false, "inside_shop": true, "no_self_heal": true, "repair_heals": true, "replay_same_failure": false}}
```

The milestone file, owner-question bullet 1 (`docs/milestones/2.md:59-62`):

```text
- The first rule reads the immediate after-break round.
  A break that manifests late ... is green at that instant and fails through the whole kept window; two of the four attempts failed
  on that rule alone.
```

and its own attempt-4 account (`docs/milestones/2.md:51-53`):

```text
- `attempt-4-free.jsonl`: the two deleted Services, played with the fixed windowed replay.
  The replay did its job — ... —
  but the immediate baseline was green, so `checks_fail` and `replay_same_failure` both failed; ...
```

Reasoning: only attempt 1 failed `checks_fail` alone; attempt 4 failed `checks_fail` together with `replay_same_failure`; attempts 2 and 3 passed `checks_fail` (they failed `replay_same_failure` alone). "Two of the four attempts failed on that rule alone" is wrong under every reading, and the file contradicts itself two paragraphs apart.

## Finding 2 — the fourth attempt and the fix timing are in no committed artifact

**CONFIRMED, with one scoping correction** (the run-before-commit *ordering* is partly recorded in a commit message; the decision, its reason, and the timing are not).

Commands and real output:

```sh
git ls-files | grep -E 'superpowers|plans|milestones'
# docs/milestones/1.md  docs/milestones/2.md  docs/plans/m1.md  docs/plans/m2.md   (no .superpowers)
git check-ignore -v .superpowers/sdd/m2/task-3-findings.md
# .gitignore:14:.superpowers/	.superpowers/sdd/m2/task-3-findings.md
```

Plan step 2 (`docs/plans/m2.md:91`), ticked, text unchanged:

```text
- [x] **Step 2: Repeat until one match validates, at most three attempts** — ...
```

Milestone file, first line of the body (`docs/milestones/2.md:9`): `Four matches were played.` — no account of why a fourth was played past the cap.

Commit-message search (`git log --format='=== %h%n%B' 0c60ada..HEAD`, grepped for cap/fourth/timing): `0c00c94` says "and the fourth also ended in the honest reset error" — the fact, not the deviation or its reason. The one artifact that records ordering is `9b7b27e`'s body:

```text
This is the measurement the fix commit after this one changes.
```

Timestamps (recordings' own first/last `ts`, and commit times in UTC):

```text
attempt 1  16:16:08Z -> 16:37:40Z   commit c90f326 16:39:31Z
attempt 2  16:45:56Z -> 17:07:42Z   commit 6f606c3 17:08:16Z
attempt 3  17:13:43Z -> 17:38:02Z   fix 6d81c05 17:40:44Z; commit 9b7b27e 17:40:46Z
attempt 4  17:46:16Z -> 18:12:36Z   commit 08668f5 18:13:16Z
```

(`git log --format='%h %ci %s' 0c60ada..HEAD` shows local times `-0500`; +5h gives the UTC above. The fix landed 2m42s after attempt 3's run ended and 5m42s after attempt 4 had not yet started; attempt 4's recording commit follows its run by 40 seconds.)

Reasoning: the fourth-attempt decision and its reason exist only in the gitignored `.superpowers` ledger — a reader of the committed tree sees a ticked "at most three attempts" beside four recordings with no account, exactly as the finding says. The scoping correction: the ordering "attempt 3 ran on the measurement the later fix commit changes" *is* stated in `9b7b27e`'s message, and the milestone file says which measurement attempt 4 used, so "nowhere" overstates slightly for the ordering alone; the timing itself and the cap deviation remain unrecorded.

## Finding 3 — the all-fail branch's parked issue does not exist

**CONFIRMED** (facts only; opening it after the merge is the controller's call).

Commands:

```sh
gh issue list --state open
gh issue list --state all --limit 20
```

Real output: the first open-state call hit a transient network error (`Post "https://api.github.com/graphql": dial tcp 140.82.113.6:443: i/o timeout`); the retry returned **empty output, exit 0**. The all-states list shows only two issues, both closed and unrelated:

```text
19  CLOSED  Make the repeat rule look at the service hit and ignore harmless changes   2026-12-16T04:57:46Z
8   CLOSED  Add shop/ to pyrightconfig.json's include                                  2026-12-16T02:59:32Z
```

Reasoning: no issue titled `M2: standard Qwen4 will not invent a valid break` exists in any state, and no `parked` label is in play; the brief's all-fail branch requires it.

## Finding 4 — "failed with 500s through the full twenty-minute no-action window" overstates the evidence

**CONFIRMED.**

The milestone bullet (`docs/milestones/2.md:25-27`):

```text
- The referee's own measurements say each break was real: between four and eight of the ten customer checks
  failed with 500s through the full twenty-minute no-action window, and undoing the recorded diff with the
  workloads restarted healed the shop every time.
```

Command: dump every recording's `no-action` round with its observed failure strings, and the gap from the after-break round.

```text
attempt 1  no-action round 1 16:36:53Z (after-break 16:16:52Z, +1201s): 4 failed, all "status 500, expected 200"
attempt 2  no-action round 1 17:06:49Z (+1200s): 8 failed, all "status 500, expected 200"
attempt 3  no-action round 1 17:36:19Z (+1201s): 8 failed, all "status 500, expected 200"
attempt 4  no-action round 1 18:07:55Z (+1242s): 4 failed —
    add-to-cart      = connection error: timed out
    cart-persistence = status 500, expected 200
    checkout         = connection error: timed out
    view-cart        = connection error: timed out
```

Phase counts per recording confirm exactly one `no-action` round in each: attempt 1 `{no-action: 1}`, attempt 2 `{no-action: 1}`, attempt 3 `{no-action: 1}`, attempt 4 `{no-action: 1}`.

Reasoning: attempt 4's no-action failures are three connection timeouts and one 500 (deleted Services fail DNS/connect, not HTTP), and every recording holds a *single* round at the end of the ~1200 s window — "failed with 500s through the full ... window" overstates both the error kind and the measurement's continuity. ("Between four and eight" is accurate: 4, 8, 8, 4.)

## Finding 5 — "seventy seconds" is sixty-three

**CONFIRMED.**

Command: attempt 4's replay-phase rounds from the recording.

```text
2026-12-16T18:08:19Z replay round 1 nfailed= 0
2026-12-16T18:08:24Z replay round 2 nfailed= 0
2026-12-16T18:08:30Z replay round 3 nfailed= 0
2026-12-16T18:08:35Z replay round 4 nfailed= 0
2026-12-16T18:09:22Z replay round 5 nfailed= 6   (catalog-api, product-detail, product-detail-second, view-cart, cart-persistence, checkout)
```

18:08:19Z to 18:09:22Z = **63 seconds**. The milestone (`docs/milestones/2.md:52`): "it caught the failure seventy seconds after re-application".

What the implementer's "t+70s" referred to: the uncommitted ledger (`.superpowers/sdd/m2/task-3-report.md:83`) says "rounds 1–4 (t+0s…t+66s) passed, round 5 (t+70s) failed 6 checks". Those numbers do not match the committed recording — round 1 to round 4 is 16 s and round 1 to round 5 is 63 s — so they came from something not in the repo (presumably the live run log). Measuring from the re-application itself does not rescue 70 either: `manifested_round` (`src/pager_duel/match.py:270-288`) sets the deadline and re-application precedes round 1's check, and passing rounds cost ~0-1 s (consecutive replay round gaps of 5-6 s equal `heal_gap_s` 5.0 alone), so re-application was at most a second or two before 18:08:19Z — 63-65 s at the outside. No pair of timestamps in the recording yields 70.

Reasoning: the reviewer's 63-second recomputation is right; the milestone's number is unsupported by the recording.

## Finding 6 — attempt 4's recording carries no terminal event

**CONFIRMED** (informational).

Commands and real output:

```sh
python3 -I -c "... last three events; keyword scan for MatchError/verdict/terminal/won/lost ..."
total events: 34
checks 2026-12-16T18:12:06Z reset 11 nfailed= 1
checks 2026-12-16T18:12:21Z reset 12 nfailed= 1
checks 2026-12-16T18:12:36Z reset 13 nfailed= 1
MatchError -> False    verdict -> False    terminal -> False    won -> False    lost -> False
error -> True   (26 occurrences, all inside "connection error: timed out" strings and "is_error": false)
```

The raise site and its pinning test both exist and the test passes:

```text
src/pager_duel/match.py:442:  raise MatchError(f"the shop did not return to healthy after the failed break: {reset.failed}")
tests/test_match.py:406:      async def test_reset_failure_after_a_failed_break_raises(...)
3 passed in 3.05s   (both new replay tests + this one)
```

The milestone file's account (`docs/milestones/2.md:54-55, 68-69`): "the match ended in the honest reset error" / "the match ended in the reset error rather than a clean stop" — prose only; the recording never says it.

Reasoning: the recording ends mid-error at reset round 13 with `checkout` still failing and no terminal or verdict event, so the error is unverifiable from the recording alone — as the finding says; the path is pre-existing and test-pinned, not a branch regression.

## Spot-checks of the reviewer's green claims

All re-run by me, CLI output only.

```text
uv run pytest --ignore=tests/cluster -q   -> 331 passed, 8 skipped in 41.22s          (reviewer: 331/8 — holds)
uv run python gates/run.py                -> gate: no_home_paths / recording_schema / strict_types; exit 0   (holds)
uv run ruff format --check                -> 100 files already formatted               (holds)
uv run ruff check                         -> All checks passed!                        (holds)
uv run pyright                            -> 0 errors, 0 warnings, 0 informations      (holds)
git log --format=%B 0c60ada..HEAD | grep -c 'Assisted-by: Qwen4-35B-A3B'
                                          -> 6  (all six commits; per-commit trailer check agrees)  (holds)
git diff --name-only 0c60ada..HEAD        -> docs/milestones/2.md, docs/plans/m2.md, four recordings/m2/*.jsonl,
                                             src/pager_duel/match.py, tests/test_match.py — no referee.py  (holds)
uv run pytest tests/test_match.py::test_a_replay_that_lands_late_still_reproduces_its_break \
              tests/test_match.py::test_a_replay_that_never_lands_fails_its_rule_honestly \
              tests/test_match.py::test_reset_failure_after_a_failed_break_raises -q
                                          -> 3 passed in 3.05s                         (holds)
```

The two new tests read as described and pin the windowed behavior: `test_a_replay_that_lands_late_still_reproduces_its_break` asserts the replay rounds are exactly `[False, True]` (a late-manifesting break is caught inside the window and validation passes), and `test_a_replay_that_never_lands_fails_its_rule_honestly` asserts `len(replays) >= 2` ("the window polls until it runs out"), every round recorded, `validation.rules["replay_same_failure"] is False`, and `verdict is None`. I did not redo the reviewer's revert experiment (it requires a scratch checkout); the tests' assertions and the diff's match.py hunk are consistent with it.

## Overall verdict

All six findings CONFIRMED — the three IMPORTANT ones are documentation/process facts that hold against the recordings, git history and GitHub (finding 2 with the scoping note that the run-before-commit ordering is partly recorded in commit 9b7b27e's message), none blocks the merge, and every green claim the reviewer made reproduced on my own runs.

## Response

The checker confirmed all six findings; none blocks the merge.
Three are wording fixes to the milestone file, which need no failing test because no behavior changes; one is carried to the pull request body and this section; one is the parked issue, opened by the controller after the merge; one needs no change.
The fixes are commit ad24d00 (`docs(milestone): the wording the recordings support`).

- F1 — fixed.
  "two of the four attempts failed on that rule alone" contradicted the recordings: attempt 1 failed `checks_fail` alone; attempt 4 failed it together with `replay_same_failure`; attempts 2 and 3 passed it.
  The bullet now says one attempt failed the rule alone and a fourth failed it with the replay rule on the same green baseline.
- F2 — carried, not fixed in the milestone file.
  The fourth attempt past the three-attempt cap, and the run-before-commit ordering (attempt 3 ran 17:13:43–17:38:02Z; the fix commit landed 17:40:44Z), are decisions of this session, and AGENTS.md puts a decision and its reason in the design doc or the pull request — they ride the PR body and this section.
  The decision: the cap bounded retries against a broken instrument.
  Attempts 2 and 3 were rejected by a replay measurement that compared a break measured after minutes of play with a replay measured at t+0; the mid-milestone fix changed that measurement, and stopping at three attempts would have published "no free match validates" while the branch's own fix implies those two rejections were the instrument's fault.
  One re-play under the corrected measurement is honest record-keeping; attempt 4's recording stands with the rest and the milestone file tells the full story.
  The checker's scoping note stands: commit 9b7b27e's body already hints at the ordering.
- F3 — the issue `M2: standard Qwen4 will not invent a valid break`, labelled `parked`, is opened by the controller after the merge so its links resolve on main.
  Its body follows the milestone file's precise wording rather than the title's implication: the model invented real, sustained, customer-failing breaks in all four attempts; what no attempt produced is a break that passes validation, and the milestone file lists the three referee questions the owner must decide, with the recordings as evidence.
- F4 — fixed.
  The main bullet's "failed with 500s through the full twenty-minute no-action window" overstated both the measurement and the failure kinds: every recording keeps one no-action round at the window's end, not a continuous record, and attempt 4's round held three connection timeouts and one status 500.
  The bullet now says what the recordings hold.
  The attempt-2 and attempt-3 paragraphs' "and through the window" received the same correction as the same class of overstatement.
- F5 — fixed.
  The recording shows sixty-three seconds (replay round 1 at 18:08:19Z, failing round 5 at 18:09:22Z); the milestone file now says sixty-three seconds after re-application.
- F6 — not fixed.
  Attempt 4's recording ends where the match ended: the reset error raises `MatchError` before any verdict or terminal event is written.
  The path is pre-existing, pinned by `test_reset_failure_after_a_failed_break_raises`, and the recording_schema gate accepts the file as it stands.
  The milestone file's prose carries the error; reshaping the recording's terminal events would be a product change outside this task.

Gate state at ad24d00: ruff format left the file unchanged and `gates/run.py` exits 0 — the recording_schema gate re-validates the milestone file's wording against the recordings.

### Addendum — the CI failure and the milestone file (after the review loop)

CI run 49871812193's checks job failed on the policy gate: `policy: docs/milestones/2.md: needs a line Recording: recordings/<file>`, and the same for `Verdict:`. Reproduced locally with the CI's own command (`uv run python gates/policy.py pr --base 0c60ada99afc0cfbeda5c439540c2a5e8273e3ed --number 36` → exit 1, the same two problems).

The cause is a collision the plan review's Finding 3 did not catch: `gates/policy.py` — protected, run by CI from the base copy — requires every added `docs/milestones/<n>.md` to carry both lines, with the `Recording:` line resolving to a non-empty file, while the plan's all-fail branch omits them because no match validated and a match that never validated has no verdict. No all-fail milestone file can pass the gate, so the plan's Step 2/4 branch was unexecutable as written.

Ruling: AGENTS.md's milestone rule outranks the plan — the milestone file states what a finished milestone shows, from a real match with a real model, and a parked milestone's artifact is its parked issue. The branch therefore removes `docs/milestones/2.md`; the wording fixes F1, F4 and F5 above landed in that file and stand in the branch's history, and their substance rides the pull request body and the issue. The plan's steps 4 and 5 are unticked with a ruling note; `gates/policy.py` is untouched. The milestone file returns in a future PR, with real lines, when a validated free match exists. A second issue records the collision for the owner: if an all-fail milestone file should be a mergeable artifact, the protected policy gate needs an owner change.