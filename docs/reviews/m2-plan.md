# Review: the milestone 2 plan

Branch `docs/m2-plan`, base `9b2e0b8` (main), head at review time `11ee41f`.
The artifact under review is the plan document itself, `docs/plans/m2.md` — a plan is an artifact of the north star's phase table and goes through the review loop once, like any other pull request.
The review loop ran per AGENTS.md: one reviewer subagent, then one checker subagent, one after the other.
Both reports are copied below; the five confirmed findings are fixed in `e4fe073`, and the Response section reports the gates at the fixed head.
One deviation from word-for-word: `ruff format` normalizes whitespace inside the checker's quoted Python block (it adds two blank lines after the `noop` definition), because CI's format gate checks this file; the reports' words are unchanged.
A literal scan of this record for home paths, Windows paths and user directories comes back clean; nothing needed sanitizing.

## Review

**Verdict: 0 blocking, 5 non-blocking; spec compliance: pass.**

Reviewed against `docs/north-star.md`, `docs/design.md`, `AGENTS.md` and the current code on `main`. The plan delivers north star section 11 item 2 and design section 19 item 2 — "Qwen4 invents, validates, replays and de-duplicates breaks" — ending in a milestone file, a committed recording and the recording gate, per AGENTS.md's milestone rules. Every interface claim I checked against the code is right except the five findings below, none of which blocks an implementer from writing one reasonable thing per step.

## Findings

1. **T1 Step 5 (m2.md line 57): the fixer claim does not match the test it names.** The plan says the new cluster test follows `test_scripted_match_on_the_stand_in` with "the fixer stays `_HealingScriptAgent(admin, invert_diff(changes))`". In `tests/cluster/test_match.py` that test's fixer is `_ScriptAgent(admin, invert_diff(changes))` (line 104) — a plain `_ScriptAgent`, two arguments. `_HealingScriptAgent.__init__` takes three arguments (`client, changes, kubeconfig`, lines 60-63) and belongs to the *other* test (`test_scripted_netpol_deny_match_on_the_stand_in`, line 203). What goes wrong: an implementer copying the plan literally writes a call that fails pyright and does not match the referenced test; they then have to guess whether the plan meant the wrong class or the wrong test. The referenced test needs no healing wait (its break is a Service port, its fix a patch), so `_ScriptAgent(admin, invert_diff(changes))` is the one reasonable thing. Non-blocking — pyright catches it in Step 6 and the referenced test shows the correct code — but the plan line should be corrected.

2. **T1 Step 1 and T2 Step 1 (m2.md lines 53, 72): the referenced monkeypatch pattern is misattributed.** Both CLI tests are to be written "as `test_a_typo_in_the_break_name_is_a_clean_error` does", described as "cluster entry points monkeypatched to explode". The actual test (`tests/test_cli.py:195-203`) does not explode anything: it monkeypatches `cluster_down` to a no-op and relies on `load_break` failing before `cluster_up` is ever reached. The explode pattern the plan describes does exist in the same file — `test_match_tears_down_by_name_even_when_startup_is_interrupted` (lines 206-221) raises inside `cluster_up` — and it is the stronger pattern for proving validation runs before the cluster. What goes wrong: at worst an implementer looks at the named test, finds no explosion, and wonders what was meant. The instruction is self-contained enough to implement. Non-blocking; naming the interrupt test instead would be exact.

3. **T3 Step 2 (m2.md line 91): the all-attempts-failed branch collides with the recording gate unless the milestone file omits the two required lines.** The plan decides the branch — honest result, say so in `docs/milestones/2.md`, open issue `M2: standard Qwen4 will not invent a valid break` — but a match that never validates records no `verdict` event, and `gates/checks/recording_schema.py` (`check_milestones`, lines 181-195) requires every `Recording:` line in a milestone file to resolve to a recording that holds a verdict event. If the implementer writes the milestone file in the AGENTS.md shape (with `Recording:` and `Verdict:` lines) in this branch, the gate fails and the plan does not say what to do. The coherent resolution is: omit both lines, the milestone stays parked, and the issue carries the `parked` label AGENTS.md requires for a milestone-blocking issue (m1's Task 12 said so explicitly; this plan does not). Non-blocking — the gate rejects the bad file loudly and AGENTS.md governs — but the branch should name the file's shape and the label.

4. **T3 and Global Constraints (m2.md lines 22, 92): how recordings get under `recordings/m2/` is left implicit.** `cmd_match` hardcodes `recorder_dir=RECORDINGS_DIR` (the `recordings/` root, `cli.py:65, 350`), so a run writes `recordings/<ts>-free.jsonl`, while the plan says real runs are "recorded under `recordings/m2/`" and Step 3 feeds `--seen recordings/m2/<first-valid>.jsonl`. The plan's Interfaces change no flag or path. What goes wrong: an implementer might add an unplanned `--recordings-dir` flag (scope creep against "build only what the current task needs") or forget to relocate the file and point `--seen` at a path that does not exist. Moving the file after each run is safe — a match recording carries no absolute paths (the `match` event holds only the checks file's base name) — but the plan should say "move each attempt's recording into `recordings/m2/` after the run" in one clause. Non-blocking.

5. **T1 Step 1 (m2.md line 53): the fake-world free tests cannot ride the existing `_play` helper as written.** `_play` itself calls `match.load_break(plan.break_name, BREAKS)` (`tests/test_match.py:153`), which cannot take `None`; a plan with `break_name=None` must therefore be played by calling `match.play_match` directly (mirroring `_play`'s ten lines) or by teaching `_play` to skip the load. The plan says "a fake-world match with `dataclasses.replace(_plan(), break_name=None)` and the existing `_factory`" without naming this, so the implementer has one small choice to make. Both choices are reasonable and the interface section already pins the behavior (`play_match` skips `load_break`), so this is a note, not a gap. Non-blocking. Related minor wording point in the same task: "breaker_model = LOCAL_MODEL (via `require_local_model`)" is a tautology — `require_local_model` gates a caller-supplied name, and `LOCAL_MODEL` is a constant; harmless, the intent (the free breaker is the same gated local model) is clear.

## What was checked and passed

- **Spec coverage.** North star section 11 item 2 and design section 19 item 2 map onto the tasks: free match mode (T1), repeat de-duplication seeded from past recordings (T2), real free-breaker matches with a milestone file, committed recordings and the recording gate (T3). Validation and replay are already inside `play_match` (milestone 1) and the plan correctly does not rebuild them. No requirement of the two sections has no task. The out-of-scope list matches milestones 3-5.
- **`MatchPlan.break_name` and `play_match`.** `break_name` is `str`, first field of the frozen dataclass (`match.py:66`); `play_match` uses it in exactly the three places the plan names — recording name (line 292), `match` event (line 309), `break` event (line 369) — plus the `load_break` validation call (line 295). The plan's "guards the `load_break` call and the three `plan.break_name` uses" is exact. All existing `MatchPlan` constructors pass a string (`cli.py:330`, both test files), so "`str | None` with every existing caller unaffected" holds.
- **`cli.py` names and behavior.** `LOCAL_MODEL`, `LOCAL_MODEL_URL`, `require_local_model`, `SCRIPTED_BREAKER`, `_agent_factory`'s on-call branch (`OncallAgent(LocalOpenAIAdapter(LOCAL_MODEL_URL, model), server, alert=alert)`, line 203), `--break` currently `required=True` (line 482) — all as the plan claims. The plan's `_free_agent_factory` breaker call matches `BreakerAgent.__init__` exactly (`agents.py:303-312`: positional adapter and tools, keyword-only `fingerprints_seen`, `max_steps=40`, `wall_clock_s=1200.0`, `clock`). `cmd_match`'s pre-`cluster_up` validation structure (lines 311-315) supports the plan's "bad invocation never leaves a cluster standing" claim.
- **Repeat rule wiring.** `tricks.fingerprint_set(changes) -> frozenset[str]` and `tricks.is_repeat(new, played)` exist with the plan's signatures (`tricks.py:118, 127`). The seeded-repeat path already exists in `play_match` (lines 364, 383-390): a repeat records the repeat verdict (`REPEAT_WHY`) before reset and the on-call is never paged — Review Focus item 5 needs no new referee code, consistent with the plan's "referee frozen" constraint. `checks_fail` is the real rule-1 key in `referee.validate_break` (`referee.py:106`), as T1's tests claim.
- **T2's recording claims.** The `match` event carries `requested_breaker_model` (`match.py:311`) and the `break` event carries `diff` (line 370) — the fields `seen_fingerprints` reads. `read_events` (`recording.py:40`) skips unparseable lines and raises plain `OSError` for a missing file, which `cmd_match`'s existing `except (OSError, ValueError)` (line 369) turns into a one-line error naming the path — Review Focus item 3 works with the current catch. A recording with a `match` event and no `break` event is real (unhealthy start returns at line 345), so "contributes nothing, legitimately" is right. The JSON round-trip hedge is sound: `Change["fields"]` values are `(old, new)` tuples (`snapshot.py:192`) that JSON serializes as two-element arrays, and `tricks._pair` already unpacks either shape — the plan's pre-decided fallback ("fix `tricks.fingerprint` to read array-shaped field values identically") covers the case where it does not, with a test that failed first.
- **Cluster test feasibility.** The agent RBAC (`cluster.py:26-51`) grants create/update/patch/delete on services, deployments and networkpolicies inside the namespace, so the `standin-wrong-port` change applied through the RBAC-scoped client — the plan's point of Step 5 — is permitted; the plan's escape hatch (fix `create_agent_rbac`, "not protected", say so in the PR) is decided and correct. The local `_ScriptAgent` in the cluster test takes `(client, changes)`, so `_ScriptAgent(agent, changes)` is a valid call.
- **Recording gate compatibility.** `gates/checks/recording_schema.py` scans `recordings/` recursively (so `recordings/m2/` works), does not constrain the `"break"` key's value (so `"break": "free"` passes), accepts an empty diff list (a free match that changes nothing), and recomputes every verdict event including the repeat verdict (`referee.py:176`). Milestone `Recording:` lines must resolve to verdict-bearing recordings — see finding 3 for the one branch that collides.
- **House style.** The plan's header (Goal / Architecture / Tech Stack / Spec / Global Constraints / Review Focus), task shape (Files / Interfaces / checkbox steps ending in gates-and-commit / PR titles) and out-of-scope section mirror `docs/plans/m1.md`. 101 lines, under the 800-line plan cap. T1 and T2 are each plausibly under 400 changed lines; T3 adds no product code and its recordings do not count toward PR size.
- **Honesty and safety.** No hosted model anywhere (both sides `qwen4-35b` on the local server; T3's commands carry no hosted flag). No referee rule, trick class or validation change; the only referee-adjacent edit pre-authorized is the behavior-preserving fingerprint array-shape fallback in T2. Failure branches — validation failure, refusal, no valid break in three attempts, seeded repeat, missing `--seen` file — are each decided and pinned to a task in Review Focus. Every cluster command names `.cluster/kubeconfig` and a `pager-duel*` name; runs are `timeout`-bounded and one at a time.
- **Baseline run.** `uv run pytest tests/test_match.py tests/test_cli.py -q` → 32 passed in 0.63s, confirming the harnesses the plan's tests build on are green as-is. The diff package equals the committed document (`git show 11ee41f:docs/plans/m2.md` identical to the working file).

## Check

**Verdict: 5 confirmed, 0 rejected, of 5 findings.**

Every command below was run read-only against the working tree at `11ee41f` (`git status` clean, `git log --oneline -1` → `11ee41f docs(plans): the milestone 2 plan`). No cluster, Docker or model-server commands were run.

## Finding 1: T1 Step 5 fixer claim does not match the test it names — CONFIRMED

`docs/plans/m2.md:57` says the new cluster test follows `test_scripted_match_on_the_stand_in` with "the fixer stays `_HealingScriptAgent(admin, invert_diff(changes))`". The referenced test's fixer is a plain `_ScriptAgent`:

```
$ grep -n "def test_\|_HealingScriptAgent\|_ScriptAgent" tests/cluster/test_match.py
77:def test_scripted_match_on_the_stand_in(...)
103:            return _ScriptAgent(admin, changes)
104:        return _ScriptAgent(admin, invert_diff(changes))
167:def test_scripted_netpol_deny_match_on_the_stand_in(...)
203:        return _HealingScriptAgent(admin, invert_diff(changes), KUBECONFIG)
```

`_HealingScriptAgent.__init__` takes three required positional arguments (`tests/cluster/test_match.py:60`: `client, changes, kubeconfig`), so the plan's two-argument call is both a pyright failure and not what the named test does. The healing agent belongs to the netpol test (line 203), where it is called with `KUBECONFIG` as the third argument. The wrong-port break needs no healing wait, so `_ScriptAgent(admin, invert_diff(changes))` is the reasonable fix, as the reviewer says. Confirmed as stated.

## Finding 2: T1/T2 Step 1 monkeypatch pattern misattributed — CONFIRMED

`docs/plans/m2.md:53` and `:72` both say to monkeypatch cluster entry points "to explode, as `test_a_typo_in_the_break_name_is_a_clean_error` does". The named test (`tests/test_cli.py:195-204`) does not explode anything:

```python
def noop(name: str, kubeconfig: Path) -> None:
    pass


monkeypatch.setattr(cli, "BREAKS_DIR", tmp_path)
monkeypatch.setattr(cli.cluster, "cluster_down", noop)
assert cli.main(["match", "--break", "does-not-exist", "--on-call", "qwen4-35b"]) == 1
```

It replaces `cluster_down` with a no-op and relies on `load_break` failing before `cluster_up` runs. The exploding pattern the plan describes exists in the next test, `test_match_tears_down_by_name_even_when_startup_is_interrupted` (`tests/test_cli.py:207-224`): `monkeypatch.setattr(cli.cluster, "cluster_up", interrupt)` where `interrupt` raises `KeyboardInterrupt`. The misattribution is real; the reviewer's suggested alternative (name the interrupt test) is the exact one. Confirmed as stated.

## Finding 3: T3 all-attempts-failed branch collides with the recording gate — CONFIRMED

The gate requires every milestone `Recording:` line to resolve to a recording holding a verdict event:

```
$ sed -n '181,195p' gates/checks/recording_schema.py
def check_milestones(root: Path) -> list[str]:
    """Every problem in the milestone docs: each Recording: line resolves to a verdict-bearing recording."""
    ...
            if not recording.is_file():
                problems.append(f"{doc}: Recording: {reference} does not exist")
            ...
            elif not any(event.get("type") == "verdict" for event in _dicts(events)):
                problems.append(f"{doc}: Recording: {reference} holds no verdict event)
```

A match that fails validation without a repeat records no verdict event: in `play_match`, the only verdict emissions are the repeat verdict (`src/pager_duel/match.py:385`, guarded by `if repeats:`) and the win/loss verdict (`match.py:412-419`, reached only when validation passed). A non-repeat failed validation returns at `match.py:389` with `outcome = None` and no verdict event. So a milestone file in the AGENTS.md shape (`Recording:` + `Verdict:` lines, as `docs/milestones/1.md:43-44` has) in that branch fails the gate, and `docs/plans/m2.md:91` decides neither the file's shape nor the issue label. The label omission is also real: `AGENTS.md:22` requires the `parked` label for a milestone-blocking issue, and m1's analogous branch (`docs/plans/m1.md:227`, Task 12 Step 2) said "labelled `parked`" explicitly; m2.md does not. Confirmed as stated.

## Finding 4: how recordings get under `recordings/m2/` is implicit — CONFIRMED

`cmd_match` hardcodes the recorder directory:

```
$ grep -n "recorder_dir\|RECORDINGS_DIR" src/pager_duel/cli.py src/pager_duel/match.py
src/pager_duel/cli.py:65:RECORDINGS_DIR = REPO_ROOT / "recordings"
src/pager_duel/cli.py:350:                    recorder_dir=RECORDINGS_DIR,
src/pager_duel/match.py:292:    recording = recorder_dir / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{plan.break_name}.jsonl"
```

The `match` subparser has no output-directory flag (`src/pager_duel/cli.py:479-492`: `--break`, `--shop`, `--on-call`, `--kubeconfig`-family and `--keep`; `--out` exists only on the separate `probe-breaker` subcommand, line 504). Meanwhile `docs/plans/m2.md:22` says real runs are "recorded under `recordings/m2/`" and `:92` feeds `--seen recordings/m2/<first-valid>.jsonl`, with no clause saying how the file gets there. The reviewer's safety note also checks out: the `match` event stores `"checks": plan.checks_path.name` (`match.py:314`, base name only) and no emitted event carries an absolute path, so moving the file after the run is safe. Confirmed as stated.

## Finding 5: fake-world free tests cannot ride `_play` as written — CONFIRMED

`_play` unconditionally loads the break script:

```
$ sed -n '153p' tests/test_match.py
    changes = match.load_break(plan.break_name, BREAKS)
```

`load_break(name: str, ...)` (`src/pager_duel/match.py:98`) builds `directory / f"{name}.json"`, so a `None` break name is a runtime failure and, after T1 widens the field to `str | None`, a pyright strict error at line 153:

```
$ uv run python -c "from pager_duel.match import load_break; load_break(None, Path('breaks'))"
FileNotFoundError [Errno 2] No such file or directory: 'breaks/None.json'
```

So a `dataclasses.replace(_plan(), break_name=None)` test must either call `match.play_match` directly or teach `_play` to skip the load — the choice the plan leaves open. The reviewer's related wording point is also accurate: `require_local_model(name)` only refuses names that are not `LOCAL_MODEL` (`src/pager_duel/cli.py:79-87`, `LOCAL_MODEL = "qwen4-35b"` at line 44), so the plan's "breaker_model = LOCAL_MODEL (via `require_local_model`)" describes a check that cannot fail — harmless, intent clear. Confirmed as stated.

## Spot-checks

Each item from the reviewer's "What was checked and passed" that the plan's correctness rests on:

- **`MatchPlan.break_name` field and uses — held.** `break_name: str` is the first field of the frozen dataclass (`match.py:66`); `play_match` uses it at exactly the four places the plan names: recording name (`:292`), `load_break` call (`:295`), `match` event (`:309`), `break` event (`:369`).
- **All existing `MatchPlan` constructors pass a string — held.** `cli.py:329-330` (`break_name=args.break_name`), `tests/test_match.py:123`, `tests/cluster/test_match.py:84, 181` — all strings.
- **`cli.py` names and behavior — held.** `LOCAL_MODEL` (`:44`), `LOCAL_MODEL_URL` (`:47`), `SCRIPTED_BREAKER` (`:57`), `require_local_model` (`:79`), the on-call branch `OncallAgent(LocalOpenAIAdapter(LOCAL_MODEL_URL, model), server, alert=alert)` (`:203`), `--break ... required=True` (`:482`). Pre-`cluster_up` validation structure at `:311-315` (comment, `load_break`, hash, then `cluster_up`) supports the "bad invocation never leaves a cluster standing" claim.
- **`BreakerAgent.__init__` signature — held.** `agents.py:300-312`: positional `adapter, tools`, keyword-only `fingerprints_seen: list[str]`, `max_steps: int = 40`, `wall_clock_s: float = 1200.0`, `clock`. The plan's `_free_agent_factory` call matches exactly.
- **Repeat-rule wiring — held.** `tricks.fingerprint_set` at `tricks.py:118`, `is_repeat` at `:127`, matching signatures. The seeded-repeat path exists in `play_match`: repeat verdict emitted before reset (`match.py:381-385`), validation returns without paging on-call (`:378-389`). `checks_fail` is rule 1 in `validate_break` (`referee.py:106`).
- **T2's recording-field claims — held.** `match` event carries `requested_breaker_model` (`match.py:311`); `break` event carries `diff` (`:370`). `read_events` skips unparseable lines and a missing file raises `FileNotFoundError` (an `OSError`) from `path.open` (`recording.py:40-43`), caught by `cmd_match`'s `except (OSError, ValueError)` at `cli.py:369` which prints one line and returns 1. An unhealthy start returns `MatchResult(None, None, recording)` at `match.py:345` — a recording with a `match` event and no `break` event is real. `Change["fields"]` values are `(old, new)` tuples (`snapshot.py:192`) and `tricks._pair` (`:199-202`) unpacks any `Sequence[Value]`, so tuples and JSON two-element arrays both work — the round-trip hedge is sound.
- **Cluster-test feasibility — held.** Agent RBAC (`cluster.py:25-52`) grants `create/update/patch/delete` on services, apps deployments and networking.k8s.io networkpolicies inside the namespace, so a `standin-wrong-port` change through the agent client is permitted. The cluster test's `_ScriptAgent.__init__` takes `(client, changes)` (`tests/cluster/test_match.py:33`), so the plan's `_ScriptAgent(agent, changes)` is a valid call.
- **Recording-gate compatibility — held.** `main` scans `recordings/` with `rglob` (`recording_schema.py:201-205`), so `recordings/m2/` works. The only `break`-related check inspects the diff list (`:170-175`); the event's `"break"` key value is unconstrained, so `"break": "free"` passes, and an empty diff list yields no problems. `recompute_verdict` handles the repeat verdict (`referee.py:176`, returning `REPEAT_WHY`). `uv run python gates/run.py` → all three gates pass, exit 0. The one collision is finding 3, which the reviewer already flagged.
- **House style and size — held.** m2.md has the same section skeleton as m1.md (Global Constraints, Review Focus, numbered tasks with Files/Interfaces/checkbox steps, Out of scope). The file is 100 lines by `wc -l` (the reviewer said 101 — trailing-newline counting; immaterial), far under the 800-line cap. `git show 11ee41f:docs/plans/m2.md | diff - docs/plans/m2.md` → identical; the diff package equals the committed document.
- **Spec coverage — held.** North star section 11 item 2 ("A free breaker. Breaks of the model's own invention, validated, replayed and checked for repeats", `north-star.md:294`) and design section 19 item 2 ("Qwen4 invents, validates, replays and de-duplicates breaks", `design.md:553-554`) map onto T1 (free mode), T2 (repeat seeding) and T3 (real matches, milestone file, gate). Out-of-scope list matches milestones 3-5 in both docs.
- **Baseline run — reproduced exactly.** `uv run pytest tests/test_match.py tests/test_cli.py -q` → `32 passed in 0.63s`, the same number and time the reviewer reports.

## Corrections to the reviewer's wording (verdicts unaffected)

- Finding 1: `_HealingScriptAgent.__init__` is one line (`tests/cluster/test_match.py:60`), not "lines 60-63".
- Finding 2: the typo test spans `tests/test_cli.py:195-204` and the interrupt test `:207-224` (reviewer said 195-203 and 206-221 — off by one to two at the ends).
- Finding 4 / green claims: the RBAC rules span `cluster.py:25-52` (reviewer said 26-51); the `cmd_match` `MatchPlan(` call starts at `cli.py:329` (reviewer said 330, which is the `break_name=` line).
- House style: the plan file is 100 newline-terminated lines by `wc -l`, not 101. Immaterial to the under-800 claim.

## Response

The checker confirmed all five findings and rejected none.
All five are defects in the plan document, so all five are fixed in `e4fe073`.
The artifact is a plan, not code: no product behavior changes, so no failing test is named; each fix is checked against the checker's evidence.

### Finding 1: the fixer claim — fixed

Task 1 Step 5 now says the fixer stays `_ScriptAgent(admin, invert_diff(changes))`, "as the named test's fixer is", and notes that `_HealingScriptAgent` belongs to the netpol test and takes a third argument.
The checker's grep is the evidence: `tests/cluster/test_match.py:104` is `_ScriptAgent(admin, invert_diff(changes))` in the named test, while `_HealingScriptAgent` appears only at line 203 in the other test, with `KUBECONFIG` as its third argument.

### Finding 2: the monkeypatch pattern — fixed in both places

Task 1 Step 1's `cmd_match` test now monkeypatches `play_match` to capture the plan and stubs the cluster entry points to no-ops, because that test must reach `play_match`; it no longer cites the typo test as an exploding pattern.
Task 2 Step 1's test now names `test_match_tears_down_by_name_even_when_startup_is_interrupted` and monkeypatches `cluster_up` to raise, which is the pattern that actually proves validation runs before any cluster exists.
The checker confirmed the misattribution: `test_a_typo_in_the_break_name_is_a_clean_error` replaces `cluster_down` with a no-op and relies on `load_break` failing first; it explodes nothing.

### Finding 3: the all-failures branch and the gate — fixed

Task 3 Step 2 now decides the branch's file shape and label: the issue carries the `parked` label AGENTS.md requires, and the milestone file omits both the `Recording:` and `Verdict:` lines, because the recording gate requires a `Recording:` line to resolve to a verdict-bearing recording and a match that never validated has no verdict — `play_match` emits a verdict event only on the repeat path or after validation passes.
An implementer following the plan literally can no longer write a milestone file the gate rejects.

### Finding 4: the recordings relocation — fixed

Task 3 Step 1 now says to move each run's recording into `recordings/m2/` after the run, notes that `cmd_match` writes to `recordings/` and the plan adds no flag, and records why the move is safe: no event carries an absolute path (the `match` event holds only the checks file's base name).
Task 3 Step 3's `--seen recordings/m2/<first-valid>.jsonl` is now consistent with where the files actually are.

### Finding 5: the `_play` helper and the tautology — fixed

Task 1 Step 1 now makes the choice instead of leaving it: the free-break tests call `match.play_match` directly, mirroring `_play`'s wiring minus its script load, because `_play`'s `load_break(plan.break_name, BREAKS)` cannot take `None`; the factory is built from `match.load_break("standin-wrong-port", BREAKS)`'s changes.
The Interfaces block drops "(via `require_local_model`)" — `require_local_model` gates a caller-supplied name, and `LOCAL_MODEL` is a constant, so the phrase described a check that cannot fail.

### The checker's wording corrections

Line spans in the findings (the typo test at `tests/test_cli.py:195-204`, the interrupt test at `:207-224`, the RBAC rules at `cluster.py:25-52`, the `MatchPlan(` call at `cli.py:329`) and the plan's length (100 newline-terminated lines, not 101) are noted.
None changes a verdict or a fix.

### Gates at the fixed head `e4fe073`

- `uv run ruff format .` — `96 files left unchanged`.
- `uv run ruff check .` — `All checks passed!`.
- `uv run pyright` — `0 errors, 0 warnings, 0 informations`.
- `uv run pytest --ignore=tests/cluster -q` — `318 passed, 8 skipped in 37.59s`.
- `uv run python gates/run.py` — exit 0: `no_home_paths`, `recording_schema`, `strict_types`.
