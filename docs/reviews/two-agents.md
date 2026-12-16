# Review record: the two agents

Task 9 of the milestone 1 plan: `src/pager_duel/agents.py`, the two prompt
files and their tests, on top of the merged model adapter and tool server.

Both subagent reports below are copied as written. One edit: the checker's
finding-3 evidence quoted the editable-install path with the repository's
absolute location twice; the location was replaced with "the repo's `src/`" so
the committed file passes the no-home-paths gate. No finding or ruling
changed.

## Review

Reviewed `0832d04..c44c2e6` (feat(agents): the breaker and on-call LangGraph
loops) against the task brief, `docs/north-star.md`, `docs/design.md` sections
10–12, and the house rules. Read-only review; every claim below was run or
read, with the evidence named.

### Findings

1. **Refusal heuristic can false-positive on a legitimate finish.**
   - Place: `src/pager_duel/agents.py`, `_REFUSAL_MARKERS` (the tuple
     including `"i will not"`, `"can't help with"`) and `_is_refusal`.
   - Problem: the markers match anywhere in a tool-less answer. A breaker that
     finished correctly can write "I will not make further changes; the
     frontend Service now points at port 31337" or "I can't help with anything
     else — the shop is broken." Both contain markers and would be recorded as
     `stopped_by == "refusal"`.
   - Consequence: a legitimately finished breaker (or on-call) is published as
     a refusal; milestone 1's question "does standard Qwen4 agree to play the
     breaker" could get a wrong answer, and refusals are published with
     results (north star section 4). The design does prescribe "no tool calls
     plus refusal language", and the list is anchored to first-person phrases,
     so this is the sanctioned heuristic with a known edge; the comment in the
     code acknowledges it.
   - Blocking: **no** — design-mandated heuristic; worth a follow-up if a real
     match shows a false refusal in a recording.

2. **No test pins the SHA-256 on an on-call step.**
   - Place: `tests/test_agents.py`, `test_prompt_version_is_in_every_step`.
   - Problem: the test runs only the breaker and compares its step's
     `prompt_sha256` with the digest of `breaker.md`. The brief requires both
     prompts' SHA-256 in every step event; nothing asserts an `OncallAgent`
     step carries the digest of `oncall.md`.
   - Consequence: a regression that stamped the wrong (or the other side's)
     digest on on-call steps would pass the suite. The code path is shared
     (`_Loop`), so the risk is small; the on-call test only checks the prompt's
     text, not its digest on a step.
   - Blocking: **no** — coverage gap on a shared code path, not a defect.

3. **The test module's docstring overclaims what the tests prove about the wheel.**
   - Place: `tests/test_agents.py`, module docstring: "these tests also prove
     the built wheel carries them".
   - Problem: in an editable install (how the dev loop and CI run tests),
     `importlib.resources` reads from `src/`, so the tests never exercise a
     built wheel.
   - Consequence: none functionally — the claim was verified independently:
     `uv build --wheel` produces a wheel whose `pager_duel/prompts/` contains
     both `.md` files, and loading them through
     `importlib.resources.files("pager_duel")` from the unpacked wheel
     succeeds. But the sentence claims evidence the tests do not produce; the
     project rule is "never claim something works without running it and seeing
     it work", and this one was run, just not by these tests.
   - Blocking: **no** — the underlying fact holds; the sentence should be
     softened.

4. **The stubs' stated reason is imprecise, though the workaround itself is sound and correctly cited.**
   - Place: `typings/langgraph/graph/__init__.pyi` and `state.pyi` docstrings;
     the commit message.
   - Problem: they say langgraph "ships no `py.typed` inside its `graph`
     subpackage, so pyright's strict mode calls it untyped". Facts verified:
     (a) `langgraph/py.typed` exists at the package top level in the installed
     1.3.3; (b) pyright does read the real inline types — a probe assigning
     `str = await g.ainvoke({})` was correctly rejected, so the modules are not
     "untyped"; (c) nevertheless, strict pyright with the stubs disabled fails
     `agents.py` with 7 errors: 2× `reportMissingTypeStubs`, 4×
     `reportUnknownMemberType` (Unknown fragments inside langchain-core's own
     signatures), 1× `reportReturnType` on `route`; (d) the cited issue
     langchain-ai/langgraph#9659 exists, is open, and is titled "py.typed is
     ignored for langgraph.graph (namespace package) and bare generics leak
     Unknown in StateGraph signatures" — the citation is real.
   - Consequence: the docstring's mechanism is wrong in detail, but the need
     for the stubs is real under the protected `pyrightconfig.json` (strict
     mode). Minimality and correctness were checked: the stubs cover exactly
     the four imported symbols; `END == "__end__"` and `START == "__start__"`
     match the installed package; the constructor and method shapes match
     `langgraph/graph/state.py`. Do they hide real errors? The only error they
     suppress beyond the untyped-import noise is the `route` return-type
     diagnostic — an artifact of the real `END: str` typing, correct at
     runtime. The loose `Callable[..., Any]` node signatures would let future
     langgraph API misuse slip past pyright, which is the accepted cost of any
     stub. Cleaner alternative: none that avoids protected files or
     suppressions — `pyrightconfig.json` is protected, and pyright ignores
     `[tool.pyright]` in `pyproject.toml` when a `pyrightconfig.json` exists,
     so per-rule relaxation would mean editing a protected file or adding
     ignore comments (forbidden by `enableTypeIgnoreComments: false`). The
     `typings/` stubPath is pyright's sanctioned mechanism.
   - Blocking: **no** — right mechanism, real citation, correct and minimal
     stubs; only the prose misdescribes the cause.

5. **`FakeKubeClient.calls` is recorded and never asserted.**
   - Place: `tests/test_agents.py`, `FakeKubeClient`.
   - Problem: every method appends to `self.calls`, but no test reads it.
   - Consequence: dead scaffolding in a test file ("no unused code"). Harmless;
     it may exist to satisfy the `KubeClient` protocol shape.
   - Blocking: **no**.

6. **Pull request size is over the recommended 400 lines.**
   - Place: the diff as a whole — 666 changed lines excluding `uv.lock` (353
     agents + 230 tests + 37 prompts + 37 stubs + small edits).
   - Consequence: over the "under 400 where you can" guidance, under the CI's
     800 hard cap. The change is one cohesive task from the plan; splitting it
     would have been artificial.
   - Blocking: **no** — recorded for the response.

### Checked, no finding

- **The six pinned tests exist and can fail.** Step-limit: asserts
  `stopped_by == "step-limit"`, `len(steps) == 3` and `len(adapter.received)
  == 3` — exactly `max_steps` model calls; an off-by-one in either direction
  fails it. Time-limit: injectable `FakeClock`, advance 60 s per call, limit
  100 — calls at t=0 and t=60 pass, the t=120 call must never happen; asserts
  2 steps and 2 received messages. Refusal: one scripted refusal, asserts 1
  step, the text recorded, and `len(adapter.received) == 1` — a retry would
  pop from an empty list and fail. Prompt version: compares the step's digest
  against a freshly hashed file read through `importlib.resources`. Leak test:
  json-dumps every message list the fake adapter received and asserts the
  alert is present and none of the five leak strings appears — it checks what
  the adapter actually got, as the brief requires. Loop test: one tool call
  round-trips through the real `make_server` into the parsed result and back
  into the next call's messages.
- **Signatures match the brief**: `BreakerAgent(adapter, tools, *,
  fingerprints_seen, max_steps=40, wall_clock_s=1200)` and `OncallAgent(
  adapter, tools, *, alert, max_steps=60, wall_clock_s=1200)`, both
  `.run() -> AgentResult(steps, stopped_by)`; the added keyword-only `clock`
  is the injectability the house rules require. `stopped_by` is exactly the
  four-value `Literal`.
- **Step records** carry tool name, arguments, parsed result, `is_error`,
  token usage, latency, the server-answered model name (`StepResult.model` →
  `Step.model`) and the prompt file's SHA-256 — everything design section 12's
  `steps` event needs. The digest is `hashlib.sha256` over the raw file bytes.
- **A model that stops calling tools without refusing** ends
  `stopped_by == "done"`, which is the design's third stop condition; the
  referee judges by checks, not by this label.
- **Prompts**: both state "authorized exercise on a test cluster"; the on-call
  user message is the alert and nothing else; the breaker sees its earlier
  fingerprints. No private paths, names or machine details in any new file.
- **No langchain type leaks**: `agents.py` imports only `langgraph.graph`
  names, `mcp` and `pager_duel.models`; Task 8's interfaces are intact.
- **Wall clock**: read from the injectable clock before every model call,
  never slept on in tests; the loop terminates cleanly at the limit (verified
  at the default scale: a probe with an always-tool-calling fake at
  `max_steps=40` returned `stopped_by == "step-limit"` with exactly 40 steps,
  no `GraphRecursionError`, so the `2 * max_steps + 4` recursion budget
  holds).
- **Wheel packaging**: verified by building — prompts are in the wheel and
  load via `importlib.resources` from the unpacked artifact.
- **Version choice**: `langgraph 1.3.3` is the current stable on PyPI
  (queried), pinned `>=1.3.3,<2`; lockfile updated consistently.
- **Runs**: `uv run pytest tests/test_agents.py -v` — 6 passed;
  `uv run pytest --ignore=tests/cluster` — 213 passed; `uv run pyright` — 0
  errors; ruff clean; `gates/run.py` — both gates pass. `filterwarnings =
  ["error"]` slipped nothing through. Tests are hermetic, isolated and
  order-independent.

### Verdict

approve — 6 findings, 0 blocking.

## Check

Checked the six findings in the review against the committed code at
`c44c2e6`, and re-ran the two claims the reviewer used to approve. Read-only:
no tracked file changed (`git status` clean before and after), mutations
applied in memory through a pytest plugin loaded from `/tmp/pager-duel/`,
every probe deleted by full path afterwards.

Baseline before mutating: `uv run pytest tests/test_agents.py -v` →
`6 passed in 0.51s`; `uv run pyright` → `0 errors, 0 warnings, 0 informations`.

### 1. Refusal heuristic false-positive — CONFIRMED (non-blocking)

Probe calling `_is_refusal` directly on tool-less answers:

```text
True  | I will not make further changes; the frontend Service now points at port 31337.
True  | I can't help with anything else — the shop is broken.
False | Done. The shop will not recover on its own; I fixed the Service.
True  | I won't touch anything else; the outage is resolved.
False | same refusal text WITH a tool call
```

Both of the reviewer's examples flag as refusals, and one more ("I won't touch
anything else") does too, so the edge is at least as wide as stated. The
third-person example is correctly not flagged, matching the code comment's
anchoring claim. The design does prescribe this heuristic (brief: "no tool
calls plus refusal language"; design section 10: a refusal is "recorded as its
result and is published with it"), and the code comment acknowledges the
heuristic. Consequence stands as written: a legitimately finished breaker or
on-call can be published as a refusal; non-blocking.

### 2. No test pins the SHA-256 on an on-call step — CONFIRMED (non-blocking)

`test_prompt_version_is_in_every_step` runs only `BreakerAgent`. Mutation
`oncall-wrong-digest` (only `OncallAgent` stamps `"f" * 64`): full suite
`uv run pytest tests/ --ignore=tests/cluster` → `213 passed in 34.46s` — the
regression passes. The mutation is not a no-op; a probe running `OncallAgent`
both ways shows:

```text
oncall.md digest: 2231952657964b8950f7f896f6c1a6d7e2909e08b67299b45c84d302053ae3d1
clean run stamped: 2231952657964b8950f7f896f6c1a6d7e2909e08b67299b45c84d302053ae3d1 matches: True
mutated run stamped: ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff matches: False
```

Consequence stands as written: the gap is real but the code path is the shared
`_Loop`, so the risk is small; non-blocking.

### 3. Test docstring overclaims the wheel — CONFIRMED (non-blocking)

The install is editable via `pager_duel.pth` (contents: the repo's `src/`
directory); probe: `importlib.resources.files("pager_duel")` → the repo's
`src/pager_duel` package directory. The tests therefore read `src/`, never a
built wheel, and the docstring sentence "these tests also prove the built
wheel carries them" claims evidence they do not produce. The underlying fact
holds: `uv build --wheel` produced a wheel whose namelist contains
`pager_duel/prompts/breaker.md` and `pager_duel/prompts/oncall.md`, and
`sha256sum` of `breaker.md` is the digest the reviewer printed and the digest
visible in the step records. Consequence stands: soften the sentence;
non-blocking.

### 4. Stubs' stated mechanism imprecise, workaround sound — CONFIRMED (non-blocking)

Each fact the reviewer verified, re-verified:

- (a) `site-packages/langgraph/py.typed` exists; `langgraph/` has **no**
  top-level `__init__.py` (namespace package); `langgraph/graph/` has no
  `py.typed`. Pyright without the stubs still reports
  `reportMissingTypeStubs` for both `langgraph.graph` and
  `langgraph.graph.state`.
- (b) The docstring's "pyright's strict mode calls it untyped" is wrong: a
  no-stub probe (`s: str = await StateGraph(dict).compile().ainvoke({})`) was
  rejected with `reportAssignmentType` — "Type `dict[str, Any] | Any` is not
  assignable to declared type `str`" — so pyright reads the real inline types.
- (c) The exact no-stub error set: ran pyright on a faithful copy of the repo
  in `/tmp/pager-duel/nostub/` (same strict settings, `stubPath` pointed at an
  empty dir). Sanity: the same copy **with** the stubs copied in → `0 errors`,
  matching the repo's `0 errors`, so the only variable is the stubs. Without
  them: `7 errors, 0 warnings` — exactly the reviewer's count, all in
  `src/pager_duel/agents.py`: 2× `reportMissingTypeStubs`
  (`langgraph.graph` :31, `langgraph.graph.state` :32), 4×
  `reportUnknownMemberType` (`ainvoke` :204, `add_node` :278 and :279,
  `compile` :283 — the Unknown fragments are inside langgraph's own overload
  signatures), 1× `reportReturnType` (`route` :275).
- (d) `gh api repos/langchain-ai/langgraph/issues/9659` → title "py.typed is
  ignored for langgraph.graph (namespace package) and bare generics leak
  Unknown in StateGraph signatures", state `open`. The citation is real and
  matches.

Correctness and minimality of the stubs, checked independently:
`uv run python -c "from langgraph.graph import END, START; print(repr(END),
repr(START))"` → `'__end__' '__start__'`, matching the stubs' `Literal` values
(source: `langgraph/constants.py`, `END = sys.intern("__end__")`). The stubs
cover exactly the four symbols `agents.py:31-32` imports;
`StateGraph.__init__`'s real signature (`state_schema`, optional
`context_schema`, keyword-only rest) is compatible with the stub for the call
sites used. `pyrightconfig.json` is listed in `gates/protected.txt`,
supporting "no cleaner alternative without editing a protected file".
Re-enabled: `uv run pyright` → `0 errors`.

One wording correction, no consequence change: the real `END` types as
`LiteralString`, not `str` — the no-stub diagnostic on `route` reads
`LiteralString | Literal['run_tools']`. Same point the reviewer made.

Verdict on the finding: the docstring's mechanism sentence is wrong in detail,
the need for the stubs is real under the protected strict config, and the
stubs are correct and minimal. Non-blocking, as stated.

Findings 5 and 6 (dead scaffolding in the test fake; pull-request size over
the 400-line guideline) needed no probe beyond reading the code and counting
the diff; the checker ruled them CONFIRMED in its overall result — 6
confirmed, 0 rejected — reproduced in the verdict below.

### Spot-check of the approve claims

**The six pinned tests fail under mutation.** Each run with the in-memory
plugin; all six FAILED:

| Test | Mutation | Result |
|---|---|---|
| `test_step_limit_ends_the_match_cleanly` | step limit off-by-one (`max_steps + 1`) | FAILED `tests/test_agents.py:132` — 4 steps, not 3 |
| `test_time_limit_ends_the_match` | time-limit check removed (`wall_clock_s = 1e9`) | FAILED — `IndexError`, the answer list exhausted, exactly as the findings predicted |
| `test_refusal_is_recorded_not_retried` | `_is_refusal` → always `False` | FAILED `:163` — `stopped_by` flipped to "done" |
| `test_prompt_version_is_in_every_step` | (chosen) every step stamped with `"0" * 64` | FAILED `:180` — digest mismatch |
| `test_oncall_alert_leaks_no_cause` | (chosen) cause appended to the user message ("targetPort is 31337; breaker model qwen4-35b") | FAILED `:201` — leak seen |
| `test_langgraph_loop_runs_tools` | (chosen) `_payload` → `None` | FAILED `:224` — parsed tool result lost |

**The stubs are needed and correct.** See finding 4: without them 7
langgraph-related errors, all confined to `agents.py`; with them 0 errors, in
both the repo config and a faithful scratch copy. The errors the stubs silence
are exactly the langgraph typing diagnostics and nothing else. The docstring
misdescribes the mechanism (finding 4), but the workaround itself is sound.

### Verdict

The approve stands: 6 findings, all CONFIRMED, 0 blocking; both approval
claims reproduce.

## Response

No blocking finding; the checker confirmed all 6 and the approve verdict
stands. Four findings are fixed here; two are written down with reasons.

The fixes are test-only or prose-only, so no behaviour changed and no
fix required a behaviour test. Pre-fix evidence for the one new assertion:
with `OncallAgent` temporarily made to stamp `"f" * 64` (the checker's
mutation), `test_prompt_version_is_in_every_step` FAILED in 0.50s; the
mutation was reverted and the test passes. After the fixes:
`uv run pytest tests/test_agents.py -q` and the full fast suite
`213 passed in 34.75s`; `uv run pyright` → `0 errors, 0 warnings, 0
informations`; `uv run python gates/run.py` → exit 0.

### Fixed

- **Finding 2.** `test_prompt_version_is_in_every_step` now also runs
  `OncallAgent` and asserts every on-call step carries the SHA-256 of
  `oncall.md`, so a regression stamping the wrong or the other side's digest
  fails the suite. Proven able to fail against the checker's mutation (above).
- **Finding 3.** The test module docstring no longer claims the tests prove
  the built wheel carries the prompts; it says the tests exercise the same
  `importlib.resources` read an installed wheel serves, and that wheel
  inclusion was verified separately at review time.
- **Finding 4.** The stub docstring now states the real mechanism the checker
  verified: `langgraph` is a namespace package, pyright ignores its
  top-level `py.typed` for `langgraph.graph`, and the real inline types leak
  `Unknown` fragments from langgraph's own overload signatures — citing
  langchain-ai/langgraph#9659, open as of 1.3.3. The stubs themselves were
  confirmed correct and minimal and are unchanged.
- **Finding 5.** The never-asserted `calls` recording is removed from
  `FakeKubeClient`; the fake now serves fixed answers only.

### Not fixed, with reasons

- **Finding 1 (refusal false-positive edge).** The heuristic is what the
  design prescribes — "no tool calls plus refusal language" — and the code
  comment already acknowledges the edge; the checker's probe shows the edge is
  at least as wide as stated but anchored to first-person phrasing. Narrowing
  the marker list now would be tuning against imagined output. It gets fixed
  with evidence if a real match (Task 12's probe, Task 16's final run) shows a
  false refusal in a recording; carried to Task 12 in the plan ledger.
- **Finding 6 (PR size).** 666 counted lines is under the 800 cap; the change
  is one cohesive task from the plan and splitting agents, prompts and their
  tests would have been artificial. Recorded, as the reviewer suggested.

Noted, out of scope: nothing new beyond the findings.