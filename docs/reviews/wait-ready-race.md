# Review record: the wait_ready race fix

Pull request: `fix(cluster): wait_ready survives the empty-namespace race after apply`,
branch `fix/wait-ready-race` (base 8495cc9, head 25b1032). The fix surfaced from
PR #29's CI failure (run 49746016781): the race lives in `wait_ready`, which every
install-then-wait call site goes through, so it got its own branch off main and its
own review loop instead of riding the monitoring PR — which was also over the
800-line cap once the fix joined it.

Both subagent reports below were copied verbatim. A scan for machine-specific
paths (`/home/<user>`, Windows and macOS user directories) over both reports
found no literals.
## Review

Verdict: 0 blocking, 3 non-blocking findings. The fix is correct, minimal and matches the north star and AGENTS.md. Safe to merge once the review record is committed.

## Findings

### 1. wait_ready can run for up to about 2x timeout_s (non-blocking)

- Place: `src/pager_duel/cluster.py:172-190`
- Problem: The outer deadline only guards retries of the empty-namespace refusal.
  If the namespace stays empty for nearly `timeout_s` and a pod then appears but
  is not Ready, the next `kubectl wait` runs its own full `--timeout={timeout_s}s`
  (`cluster.py:183`), so total elapsed time can approach `2 x timeout_s`.
  Callers (`src/pager_duel/install.py:284` with 1200s, `src/pager_duel/cli.py:212,258,357`
  with 180s, `tests/real/test_real_shop.py:91` with 900s) pass `timeout_s` as if it
  bounded the whole wait.
- What goes wrong: In the worst case a step waits roughly twice as long as its
  stated timeout. It is bounded (each subprocess call also has its own
  `timeout_s + 60` cap), cannot loop forever, and only happens when the shop is
  genuinely failing to become Ready — a case that previously failed either way.
  The 10-minute CI budget is not at risk: the worst case here is a real install
  failure, which fails the job regardless.
- Blocks merge: No. A follow-up could pass the remaining deadline as the inner
  `--timeout` if exact upper bounds ever matter.

### 2. Retry keys on an exact kubectl message string (non-blocking)

- Place: `src/pager_duel/cluster.py:188`
- Problem: The retry decision is `"no matching resources found" not in str(err)`,
  a literal kubectl error string that can differ between kubectl versions.
- What goes wrong: If a future kubectl rewords the message, wait_ready stops
  retrying and raises immediately — exactly the pre-fix behaviour and the known
  CI failure, not a silent wrong answer. Failure mode is loud, and the phrase is
  corroborated by the real failing run (49746016781) and the regression test, so
  this is acceptable now.
- Blocks merge: No.

### 3. Committed test docstring cites a private-repo CI run id (non-blocking)

- Place: `tests/cluster/test_cluster.py:177-179`
- Problem: The docstring says "CI run 49746016781 failed exactly there."
- What goes wrong: The repo is private until the owner makes it public
  (north star section 6), so after that the run id no longer resolves for a
  reader, and it reads as session narration in a file written for strangers.
  AGENTS.md: "Write for a reader seeing the repo for the first time, as if it
  were already public." The sentence still carries its own explanation without
  the id, so removing or rephrasing is a one-line change.
- Blocks merge: No.

## Rule checks (AGENTS.md)

- External commands are argument arrays everywhere: `cluster.py:175-185` via
  `_kubectl`, and both `subprocess.run` calls in the new test pass list argv
  including `--kubeconfig` (test_cluster.py:180-187 and 200-206). No shell
  strings introduced.
- No machine-specific paths, names or personal details in the diff. The test
  namespace `pager-duel-wait-race` follows the project naming rule.
- Every kubectl call names `.cluster/kubeconfig`; nothing touches the machine's
  default context.
- Conventional commit title, imperative, with the `Assisted-by: Qwen4-35B-A3B`
  trailer, and the commit body records the failing-before output as the review
  loop requires.
- Diff size 63 changed lines across 2 files, well under 400.
- The review record `docs/reviews/<short-name>.md` is not in the diff; expected,
  since this review is the first step of the loop. The PR cannot merge without it.

## What was checked and passed

- Read `docs/north-star.md` in full and judged the diff against it: the change
  serves milestone 1's scripted-match gate (section 8's cluster CI check) and
  touches nothing the north star constrains otherwise.
- Read the full diff package
  `.superpowers/sdd/m1/review-8495cc9..25b1032.diff` and confirmed it matches
  `git diff 8495cc9..25b1032` (`git diff --stat`: 2 files, 63 insertions,
  12 deletions).
- Read `src/pager_duel/cluster.py` and `tests/cluster/conftest.py` and
  `tests/cluster/test_cluster.py` in the working tree; the fix's string match
  can work because `_run` (cluster.py:67-69) wraps stderr into the
  RuntimeError message, and kubectl writes "no matching resources found" to
  stderr.
- Timing analysis of the retry loop: the raise happens only once
  `time.monotonic() >= deadline`, so the test's `elapsed >= 5.0` assertion is
  deterministic — it cannot flake in the "too fast" direction. The 1s sleep is
  production retry pacing, not a test sleep, so the testing rule against
  `sleep()` in tests does not apply.
- Verified `except OSError, http.client.HTTPException:` at test_cluster.py:47
  is valid on this project's Python (3.15.0, PEP 758 unparenthesized except),
  is identical on `main`, and is not part of this diff.
- Did not run tests/cluster, tests/real, Docker, kind or kubectl, per the
  review constraints. The author's five cluster-test passes are taken as
  reported.
- Commands run:
  - `uv run pytest --ignore=tests/cluster -q` — `278 passed, 5 skipped in 44.92s`
  - `uv run pyright` — `0 errors, 0 warnings, 0 informations`
  - `uv run ruff check .` — `All checks passed!`
  - `uv run ruff format --check src/pager_duel/cluster.py tests/cluster/test_cluster.py`
    — `2 files already formatted`
## Check

Verdict: Finding 1 CONFIRMED (non-blocking). Finding 2 CONFIRMED (non-blocking). Finding 3 REJECTED.

Checked against `8495cc9..25b1032` (branch `fix/wait-ready-race` at 25b1032, working tree clean, `git status --short --branch` shows no changes). Simulation evidence comes from a throwaway script under a temporary directory that monkeypatches `cluster._kubectl`; no cluster, Docker, kind or kubectl was run.

## Finding 1: wait_ready can run for up to about 2x timeout_s — CONFIRMED (non-blocking)

Code walk-through of `src/pager_duel/cluster.py:172-190`: the deadline check at line 188
(`time.monotonic() >= deadline`) only guards the retry of the empty-namespace refusal. A
refusal arriving just before the deadline triggers one more `_kubectl` call whose own
`--timeout={timeout_s}s` (line 183) is the full timeout again. If pods exist but are not
Ready, that call blocks its full inner timeout before failing with a non-matching error,
which raises at line 189. Total elapsed approaches 2 x timeout_s.

Reproduced with a fake `_kubectl`: two immediate "no matching resources found" refusals
(t=0, t=1), then a third call that simulates kubectl blocking its full `--timeout=3s` on
not-Ready pods. With `timeout_s=3`:

```
finding1: timeout_s=3, elapsed=5.00s (stated bound would be ~3s)
```

Elapsed 5.00s for a 3s stated timeout confirms the ~2x behaviour.

The caller sites are as the finding lists them (verified with grep):
`src/pager_duel/install.py:284` passes `READY_TIMEOUT_S`, which is `1200` (install.py:46);
`src/pager_duel/cli.py:212,258,357` pass 180; `tests/real/test_real_shop.py:91` passes 900.

The bounding claims also hold: every subprocess call carries its own `timeout_s + 60` cap
(line 184), and the raise is guaranteed once `time.monotonic() >= deadline`, so no infinite
loop. The worst case needs the shop genuinely failing to become Ready, which failed before
this fix either. Non-blocking assessment stands; no action required.

## Finding 2: Retry keys on an exact kubectl message string — CONFIRMED (non-blocking)

`cluster.py:188` decides the retry on the literal `"no matching resources found" not in
str(err)`. Reproduced with a fake `_kubectl` raising a reworded refusal ("no matching pods
found in namespace") and `timeout_s=3`:

```
finding2: reworded refusal, timeout_s=3, elapsed=0.000s (deadline was 3s)
```

wait_ready raises at once with no retry — the pre-fix behaviour returns if kubectl rewords
the message.

Two checks on the reviewer's framing:

- The string is real and currently stable. The kubectl source (master and tag v0.35.2,
  `pkg/cmd/wait/wait.go`) defines `var errNoMatchingResources = errors.New("no matching
  resources found")` and returns it when `visitCount == 0`; the empty-namespace refusal is
  documented in kubernetes/kubectl issues back to 2020 (#96676, #1516). So this is a
  forward-looking fragility, not a present mismatch.
- The failure mode is loud, as claimed. If the wording changed, the CI cluster job fails
  with the refusal, and the regression test in `tests/cluster/test_cluster.py:192` — which
  matches the same literal via `pytest.raises(RuntimeError, match=...)` — fails with it.
  The fix cannot silently regress into wrong answers.

Non-blocking assessment stands; no action required.

## Finding 3: Committed test docstring cites a private-repo CI run id — REJECTED

The fact is true: `tests/cluster/test_cluster.py:178` says "CI run 49746016781 failed
exactly there", and a repo-wide grep shows that is the only occurrence outside the
review packages. But the stated harm does not hold:

1. The privacy argument is inverted. The finding says the run id "no longer resolves for a
   reader" after the repo goes public. A GitHub Actions run id resolves inside its own
   repository for every reader once it is public — going public can only make it more
   resolvable, never less. While the repo is private no outside reader sees the docstring
   at all, so nothing is lost now.
2. The cited rule does not cover run ids. AGENTS.md says "no private paths, names or
   machine details in files, recordings, reviews or messages". A run id is none of those
   three, and the repo routinely references issues and PRs as durable pointers
   (`Closes #123` style footers, issue-driven workflow in AGENTS.md).
3. Citing the failing CI run as the provenance of a regression test is standard practice,
   not session narration. The docstring's own explanation of the race stands on its own
   lines before and after the citation, which is exactly why the sentence is fine.

One nuance the finding did not make: GitHub deletes hosted-runner logs and artifacts after
90 days, so the run's logs will eventually expire while the run entry stays. That is a
mild staleness point, not the privacy problem described, and the finding as written does
not survive. No action required; if a later PR happens to touch this docstring, dropping
the id costs nothing.

## Spot-checks of the reviewer's green claims

Reran four of the reviewer's checked-and-passed claims rather than taking them on trust:

1. Diff package matches git. `git diff --stat 8495cc9..25b1032` prints
   `2 files changed, 63 insertions(+), 12 deletions(-)`, as claimed. Extracting the diff
   section of `.superpowers/sdd/m1/review-8495cc9..25b1032.diff` and diffing it against
   `git diff -U10 8495cc9..25b1032` prints `IDENTICAL` (the only difference from default
   `git diff` is the wider context, which the package uses).
2. Fast suite. `uv run pytest --ignore=tests/cluster -q` printed
   `278 passed, 5 skipped in 44.02s` (reviewer reported 44.92s — same counts).
3. Types and lint. `uv run pyright` printed `0 errors, 0 warnings, 0 informations`;
   `uv run ruff check .` printed `All checks passed!`.
4. The `except OSError, http.client.HTTPException:` claim. `git show
   8495cc9:tests/cluster/test_cluster.py` shows the identical unparenthesized except at
   the same place on the base commit, and neither diff hunk (test file hunks start at
   line 6 and line 158 of the new file) touches it. `pyproject.toml:7` has
   `requires-python = ">=3.15"`, so the PEP 758 syntax is valid on this project.

Also spot-checked the timing claim behind the regression test's `elapsed >= 5.0`
assertion: with a fake that refuses with the matching message forever and `timeout_s=5`,
the raise happened at elapsed 5.00s after 6 kubectl calls (roughly one per second, the
production retry pacing). The raise fires only when `time.monotonic() >= deadline`, and the
test measures `started` before entering wait_ready, so the assertion cannot flake in the
"too fast" direction. The 1s sleep is in production code, not the test.
## Response

Rulings on the three findings, after the checker's independent verdicts:

- Finding 1 (wait_ready can run for up to about 2x timeout_s — CONFIRMED): left
  as it stands. The bound only bites when the shop is genuinely failing to become
  Ready — a case that failed before this fix either — every caller already carries
  its own outer budget (180s in the CLI, 1200s in the real install, 900s in the
  live test), and every subprocess call is capped at timeout_s + 60. Passing the
  remaining deadline as the inner `--timeout` would tighten the bound, but that is
  extra machinery for a failure path that costs nothing today; the reviewer's own
  framing (a follow-up if exact upper bounds ever matter) is the right disposition.
- Finding 2 (the retry keys on the literal kubectl message — CONFIRMED): left as
  it stands. The checker verified the string is kubectl's current stable sentinel
  (`pkg/cmd/wait/wait.go`, master and v0.35.2), and the empty-namespace refusal
  has been documented in kubectl issues since 2020. If kubectl ever rewords it,
  the degradation is the loud pre-fix failure — the CI cluster job fails and the
  regression test fails matching the same literal — never a silent wrong answer.
  A fancier detection would add moving parts for a hypothetical change.
- Finding 3 (the docstring cites a CI run id — REJECTED): no action. The
  checker's rebuttal holds: a GitHub Actions run id resolves inside its own
  repository for every reader once the repo is public, and a run id is none of
  the "private paths, names or machine details" AGENTS.md forbids. Citing the
  failing run is provenance for the regression test, and the docstring's
  explanation of the race stands on its own lines before and after the citation.
  The checker's staleness nuance (hosted-runner logs expire after 90 days while
  the run entry stays) is real but minor; if a later PR touches this docstring
  anyway, dropping the id costs nothing.

No code changes came out of this loop. Gates at head 25b1032, run by the
controller on the committed tree:

```console
$ git status --short
(clean)
$ uv run ruff format .
86 files left unchanged
$ uv run ruff check .
All checks passed!
$ uv run pyright
0 errors, 0 warnings, 0 informations
$ uv run pytest --ignore=tests/cluster -q
278 passed, 5 skipped in 45.20s
$ uv run python gates/run.py
gate: no_home_paths
gate: strict_types
$ echo $?
0
```

The cluster tests — which the review loop's constraints bar the subagents from
running — were run by the controller before the PR opened: the five tests in
tests/cluster/test_cluster.py and tests/cluster/test_checks.py passed in 88.31s,
including the new regression test (which failed before the fix with
"wait_ready gave up after 0.2s, before its 5s deadline") and the test that CI
run 49746016781 failed on.
