# Review record: the model adapter

Task 8 of the milestone 1 plan is ~1040 counted lines, over the 800-line pull
request cap, so it is two pull requests at the module seam: this one carries
the model adapter (`src/pager_duel/models.py`), the next carries the
allowlisted MCP tool server and its own record.

Both subagent reports below are copied as written. One edit: the reviewer's
"checked and found correct" list contained a literal home-directory path
prefix in its own sentence about their absence; the phrase was reworded so
the committed file passes the no-home-paths gate. No finding changed.

## Review

Scope: the adapter half of task 8 — `ModelAdapter`, `LocalOpenAIAdapter`,
`tests/test_models.py`, `pyproject.toml`, `uv.lock`. The tools half is a
separate PR and is not reviewed here.

Evidence base: `uv run pytest tests/test_models.py -v` → 7 passed in 3.94 s.
`uv run python gates/run.py` → both gates pass. `uv run ruff format --check .`
and `uv run ruff check .` → clean. `uv run pyright` (strict, per
`pyrightconfig.json`) → 0 errors. Two behaviour probes were run against the
committed module from throwaway scripts in `/tmp` (deleted afterwards); both
are cited below.

### Findings

#### 1. `test_timeout_raises` cannot fail on the timeout — BLOCKING

- **Place:** `tests/test_models.py:372-376` (`test_timeout_raises`),
  interacting with `src/pager_duel/models.py:155-160`.
- **Problem:** The test scripts one `HANG` response and nothing after it. The
  first attempt times out at 0.3 s, the retry loop then makes a second
  request; `SCRIPTED` is now empty, so the fake server answers `200` with an
  empty body, and `_parse_completion` raises
  `ModelCallError("the model server answered with a body that is not JSON")`.
  That is the exception the test catches — not a timeout failure.
- **Consequence:** Proven with a probe script: running the identical scenario
  with `timeout_s=30.0` (so no timeout can ever fire) still raises
  `ModelCallError` with the same message ("the model server answered with a
  body that is not JSON", after the 5 s hang). If someone deleted the
  `httpx.Client(timeout=...)` argument entirely, this test would still pass —
  it would just take 5 seconds instead of 0.3. A pinned test that cannot fail
  on its named behaviour pins nothing; the 300 s per-call timeout the brief
  requires is unpinned.
- **Fix direction:** script `HANG` for every attempt and assert
  `ModelCallError` plus `len(REQUESTS) == 4` with the sleep injected (that
  also pins that timeouts are retried, which no test currently does), or
  assert on the error message.

#### 2. The server-reported model name is dropped — BLOCKING

- **Place:** `src/pager_duel/models.py:174-199` (`_parse_completion` never
  reads `body["model"]`), and `StepResult` at `src/pager_duel/models.py:47-54`
  (no model field).
- **Problem:** The OpenAI-style response carries the model name the server
  actually answered with. The adapter parses `choices`, `usage` and `message`,
  and discards `model`. `StepResult` has nowhere to put it, and after
  `complete()` returns the `httpx.Response` is gone — the name is
  unrecoverable by any caller.
- **Consequence:** Design section 11 says "Every recording holds the model
  name the server answered with", and `AGENTS.md` warns of exactly this
  failure: a run "played by the local model and recorded as Claude". If the
  local server is misconfigured and serves a different model than requested,
  the match is played by the wrong model and the recording cannot show it —
  the design requirement becomes unimplementable without re-opening this
  module and the `ModelAdapter` protocol. The task brief lists `StepResult` as
  "text, tool_calls, usage, latency", but the design wins over the brief per
  `AGENTS.md`, and the fix is one field.
- **Fix direction:** read `body.get("model")` in `_parse_completion`, add it
  to `StepResult` (and keep the protocol shape in step). A test asserting the
  parsed name equals what the fake server sent belongs with it.

#### 3. `Retry-After` is honored without any cap — non-blocking

- **Place:** `src/pager_duel/models.py:74-80` (`_retry_delay`).
- **Problem:** `max(0.0, float(header))` accepts any server-chosen value.
  Probe results against the committed function: `"86400"` → `86400.0` seconds
  of sleep; `"inf"` → `inf` (a `time.sleep(inf)` that never returns). Negative
  and `nan` collapse to `0.0`, which is fine.
- **Consequence:** A misbehaving server, proxy or load-shedder in the path can
  park a match thread for hours or forever inside a retry sleep. The agent's
  20-minute wall-clock limit (design section 10) is checked between steps, so
  it cannot interrupt an in-flight `complete()`. Low likelihood against a
  trusted local server, hence non-blocking — but a cap (for example
  `min(parsed, BACKOFF_BASE_S * 2**attempt)` or a hard ceiling) is one line and
  removes the hang class.

#### 4. HTTP-date `Retry-After` silently becomes exponential backoff — non-blocking

- **Place:** `src/pager_duel/models.py:79-80`.
- **Problem:** RFC 9110 allows `Retry-After` as an HTTP-date as well as
  delta-seconds. A date raises `ValueError` in `float()` and falls into the
  backoff branch, discarding the server's actual deadline. Probe:
  `"Wed, 21 Oct 2026 07:28:00 GMT"` → `1.0`.
- **Consequence:** With a server that uses dates, the client may retry earlier
  than the server asked, earning another 429. The local servers in scope send
  integer seconds (the pinned test proves the integer path), so this is a
  robustness note, not a live bug.

#### 5. The timeout is per socket operation, not per call — non-blocking

- **Place:** `src/pager_duel/models.py:153` (`httpx.Client(timeout=self.timeout_s)`).
- **Problem:** A scalar httpx timeout sets connect, read, write and pool each
  to 300 s; it is not a whole-call deadline. A server that trickles bytes
  faster than every 300 s can keep one call open indefinitely.
- **Consequence:** "300 s per-call timeout" (brief, design section 11) holds
  only against a server that stalls, not against a slow-drip one. httpx has no
  total-timeout knob, so honoring the letter of the rule needs a deadline
  wrapper. Against a trusted local model server this is a nuance, not a live
  failure.

#### 6. Unreachable code after the retry loop — non-blocking

- **Place:** `src/pager_duel/models.py:150` and `:171`.
- **Problem:** The final `raise ModelCallError(last_error)` after the `for`
  loop is unreachable: on the last iteration (`attempt == max_retries`) every
  path either returns or raises. The initial value of `last_error` ("the model
  server never answered") is likewise never observable, since the except
  branch reassigns it before raising.
- **Consequence:** Dead code the north star section 7 lists as a failure
  signal ("looks generated: padding, unused code"). It also misleads a reader
  into thinking the loop can fall through. Delete both.

#### 7. Malformed bodies leak non-`ModelCallError` exceptions — non-blocking

- **Place:** `src/pager_duel/models.py:94` (`json.loads(arguments)` when
  `arguments` is a non-string, e.g. a dict some servers or a degraded model
  emit → `TypeError`, not `JSONDecodeError`), and `:195-196`
  (`int(usage_data.get("prompt_tokens", 0))` when the field is present but
  `null` → `TypeError`).
- **Problem:** `_parse_completion`'s docstring promises "anything malformed is
  a `ModelCallError`", and `ModelCallError`'s docstring says the same, but two
  shapes escape as raw `TypeError`.
- **Consequence:** Callers that catch `ModelCallError` (the only documented
  failure) crash with an unhandled `TypeError` on a malformed answer. Model
  output is untrusted per design section 18, so a hostile or degraded server
  output can take down the agent loop with an exception type nobody handles.
  Low probability against the local server; non-blocking, but the guard is two
  `isinstance` checks.

#### 8. Empty tool list is always sent — non-blocking

- **Place:** `src/pager_duel/models.py:133-139`.
- **Problem:** The request body always contains `"tools": [...]`, including an
  empty list on calls with no tools (the referee-style and probe calls in the
  tests all send `"tools": []`).
- **Consequence:** Some OpenAI-compatible servers reject or misbehave on an
  empty `tools` array. The local server accepts it (all seven tests pass
  through this path), so nothing breaks today; omitting the key when `tools`
  is empty is the safer wire shape for the second local model and any future
  server.

#### 9. The backoff schedule is not pinned by any test — non-blocking

- **Place:** `tests/test_models.py:354-361` (`test_retry_gives_up_after_max_retries`).
- **Problem:** The test asserts `len(REQUESTS) == 4` but never inspects the
  injected `slept` list, and no test exercises the no-header fallback in
  `_retry_delay` (all four scripted 429s there have no header, so the fallback
  runs — unasserted). The only sleep assertion in the file is the
  `Retry-After: 2` one.
- **Consequence:** A regression that replaces the backoff with `sleep(0)` or a
  constant passes the whole suite. The brief's "backoff retry" has no pinning
  test for its schedule; `assert slept == [1.0, 2.0, 4.0]` in the gives-up
  test would pin it, and timeout-retry sleeps are unasserted too (see finding
  1).

#### 10. No static check that `LocalOpenAIAdapter` satisfies `ModelAdapter` — non-blocking

- **Place:** `src/pager_duel/models.py:66-71` (protocol), `:102` (class).
- **Problem:** Nothing asserts the conformance. Pyright only checks a class
  against a protocol where the annotation connects them; here no annotation
  does, so `complete()` could drift (parameter name, keyword-only-ness, return
  type) with green types and green tests while agents typed against the
  protocol break at runtime.
- **Consequence:** The protocol is the boundary the whole design leans on
  ("SDK types never leak past it", one-file model swap). One line —
  `_ADAPTER_CHECKS_PROTOCOL: ModelAdapter = LocalOpenAIAdapter("http://x", "m")`
  at module level or in the test file — makes pyright enforce it forever.

#### 11. Bare `object()` sentinel where 3.15 has `sentinel()` — non-blocking (cosmetic)

- **Place:** `tests/test_models.py:20` (`HANG = object()`).
- **Problem:** The project targets Python 3.15, which has the built-in
  `sentinel()` for exactly this; `object()` works but loses the name in reprs
  and tracebacks.
- **Consequence:** Cosmetic only. Note for consistency with house rules, not a
  defect.

### What was checked and found correct

- 4xx is never retried: the `>= 400` branch raises before any sleep, after the
  429/5xx branch; `test_no_retry_on_400` pins one request. A 429 is 4xx but is
  handled by the earlier retriable branch — intended.
- Max-3 bound: `range(self.max_retries + 1)` gives 4 total attempts;
  `test_retry_gives_up_after_max_retries` pins 4 requests then failure.
- `Retry-After: 2` is honored exactly (`slept == [2.0]`), and a missing header
  falls back to `1 * 2**attempt`.
- The 300 s default timeout is applied per attempt
  (`httpx.Client(timeout=self.timeout_s)`), and a real timeout fires (test
  duration 0.32 s with `timeout_s=0.3`) and is retried with backoff.
- SDK containment: `httpx` appears only in `src/pager_duel/models.py`; tests
  use the stdlib fake server and never import httpx. Callers see only
  `StepResult`/`ToolCall`/`Usage`/`ToolSpec`.
- Usage parsing matches the wire contract
  (`prompt_tokens`/`completion_tokens` → `Usage`), pinned by
  `test_usage_is_returned_for_cost_tracking`.
- Wire shape: request carries `model`, `messages`, `stream: false`, tools in
  OpenAI function shape (pinned by `test_tools_are_sent_in_the_openai_shape`);
  response parsing checks `choices`, `message`, tool-call names and JSON
  arguments.
- No network beyond loopback: the fake server binds `127.0.0.1:0`; no hosted
  model is reachable from these tests. No sleeps on the wall clock in client
  code (sleep is injected; the fake server's 5 s hang is server-side and
  daemon-threaded).
- `httpx>=0.29.0,<0.30` matches the current stable release (PyPI reports
  0.29.0 latest); `uv.lock` updated consistently.
- No home-directory paths in any file; `gates/run.py` passes; ruff
  format/check clean; pyright strict clean; tests isolated (fixtures clear the
  shared script/request lists; pytest runs them serially).

### Verdict

**request-changes** — findings 1 and 2 are blocking: the pinned timeout test
cannot fail on the timeout, and the server-reported model name the design
requires recordings to hold is dropped at the boundary.

## Check

Checked against the committed tree at `f8ec6d0` (verified `git rev-parse HEAD`,
`git status` clean, nothing changed by this check). Baseline reproduced first:
`uv run pytest tests/test_models.py -v` → `7 passed in 3.94s`. All probes ran
from `/tmp/pager-duel/` against the committed module via `uv run python` and
were deleted by full path afterwards; `git status` is clean.

### Result: 11 confirmed, 0 rejected

Both blocking findings confirmed. Two line-number corrections and one
consequence correction noted below.

#### Finding 1 — `test_timeout_raises` cannot fail on the timeout — CONFIRMED (blocking stands)

Two probes reproduced the reviewer's claims exactly.

Probe A — same scenario as the test (`script(200, HANG)`, injected no-op sleep)
but with `timeout_s=30.0`, so no timeout can fire:

```text
ModelCallError after 5.0s: the model server answered with a body that is not JSON
requests served: 1
```

Probe B — the test's own `timeout_s=0.3`:

```text
ModelCallError after 0.3s: the model server answered with a body that is not JSON
requests served: 2
```

Probe B confirms the mechanism the reviewer described: the first attempt times
out at 0.3 s, the retry sends a second request, `SCRIPTED` is empty so the fake
server answers `200` with an empty body, and `_parse_completion` raises the
not-JSON `ModelCallError`. That is the exception the test catches. Probe A
confirms the consequence: with a 30 s timeout — an effective removal of the
timeout — the test scenario still raises `ModelCallError`, just after 5 s
instead of 0.3 s. `test_timeout_raises` (`tests/test_models.py:124-128`)
asserts only `pytest.raises(ModelCallError)` with no message or request-count
check, so it passes with or without `httpx.Client(timeout=...)`. The pinned
timeout test pins nothing, and no test asserts that a timeout is retried.
Correction: the finding cites `tests/test_models.py:372-376`; the committed
file is 168 lines and the test is at 124-128. The named test and its content
are exactly as described.

#### Finding 2 — the server-reported model name is dropped — CONFIRMED (blocking stands)

- `grep -n "model" src/pager_duel/models.py` shows no read of `body["model"]`
  anywhere; `_parse_completion` (lines 174-199) reads only `choices`,
  `message` and `usage`.
- `StepResult` (lines 47-54) fields, confirmed by probe:
  `['text', 'tool_calls', 'usage', 'latency_s']` — nowhere to put a name, and
  the `httpx.Response` is gone after `complete()` returns.
- Probe with `"model": "some-other-model-that-is-not-qwen"` in the body:
  parsed result carries only text/calls/usage; the name is unrecoverable by
  any caller.
- The design requirement is real: `docs/design.md:358` — "Every recording
  holds the model name the server answered with." — and `AGENTS.md` carries
  the matching warning about a run "played by the local model and recorded as
  Claude". The adapter is the only place the server's answer exists, so
  dropping it here makes the design requirement unimplementable downstream
  without re-opening this module and the protocol. The reviewer's consequence
  is accurate. (Whether it blocks this PR is the reviewer's severity call;
  the facts stand.)

#### Finding 3 — `Retry-After` honored without any cap — CONFIRMED (non-blocking stands)

Probe against the committed `_retry_delay` with a real
`httpx.Response(429, headers=...)`:

```text
Retry-After='86400'      -> attempt 0 delay = 86400.0
Retry-After='inf'        -> attempt 0 delay = inf
Retry-After='-5'         -> attempt 0 delay = 0.0
Retry-After='nan'        -> attempt 0 delay = 0.0
```

Matches the finding exactly, including the negative/NaN collapse to `0.0`.
`_post_with_retries` passes this straight to `self._sleep` (production
`time.sleep`), so `inf` is a sleep that never returns and `86400` parks the
match thread for a day. The wall-clock claim checks out: `docs/design.md:315-316`
gives the agents "20 minutes wall clock", enforced between steps, which cannot
interrupt an in-flight `complete()`.

#### Finding 4 — HTTP-date `Retry-After` becomes exponential backoff — CONFIRMED (non-blocking stands)

Same probe:

```text
Retry-After='Wed, 21 Oct 2026 07:28:00 GMT' -> attempt 0 delay = 1.0
Retry-After=None                            -> attempt 0 delay = 1.0
```

The date raises `ValueError` in `float()` and falls into the
`BACKOFF_BASE_S * 2**attempt` branch, indistinguishable from a missing header.
Correctly scoped as a robustness note: the local servers send integer seconds
and the integer path is pinned by `test_retry_on_429_honoring_retry_after`.

#### Finding 5 — timeout is per socket operation, not per call — CONFIRMED (non-blocking stands)

Checked against the httpx 0.29 source and docs via Context7 (`/encode/httpx`,
`httpx/_config.py`, `docs/advanced/timeouts.md`): a scalar `Timeout(300.0)`
assigns 300 s to each of connect, read, write and pool independently — four
separate values, "not one shared budget". The read timeout is "the maximum
duration to wait for a chunk of data", so a server trickling a byte every
299 s never trips it, and httpx has no total/whole-call timeout knob.
`models.py:153` passes the scalar, so the finding is accurate, including the
note that honoring a literal per-call deadline needs a wrapper.

#### Finding 6 — unreachable code after the retry loop — CONFIRMED with one correction (non-blocking stands)

For every `max_retries >= 0`, the claim holds: on the last iteration each of
the four paths returns or raises (timeout branch raises, 429/5xx branch
raises, other `>= 400` raises, else returns), so `models.py:171` is dead and
the initial `last_error` string at line 150 is never observable. North star
section 7 (`docs/north-star.md:186`) does list "padding, unused code" as a
failure signal. Correction: "unreachable" is not strictly true for all inputs.
Probe with `max_retries=-1` (`range(0)`, loop body never runs):

```text
max_retries=-1 raises ModelCallError: the model server never answered
```

So line 171 is reachable exactly when `max_retries < 0`. This also corrects
the fix direction: deleting both lines changes that case from `ModelCallError`
to a `None` response reaching `_parse_completion` and an `AttributeError`. The
fix should guard `max_retries` (or restructure), not just delete.

#### Finding 7 — malformed bodies leak non-`ModelCallError` exceptions — CONFIRMED (non-blocking stands)

Probe against the committed `_parse_tool_call` and `_parse_completion`:

```text
1. TypeError: the JSON object must be str, bytes or bytearray, not dict
2. TypeError: int() argument must be a string, a bytes-like object or a real number, not 'NoneType'
3. ModelCallError: the model server answered with a body that is not JSON
```

Case 1: tool-call `arguments` present but a dict — `or "{}"` does not fire on
a truthy dict, `json.loads` raises `TypeError` (`models.py:94`). Case 2:
`usage.prompt_tokens` present but `null` — `int(None)` raises `TypeError`
(`models.py:195`). Case 3 confirms the docstring promise holds for the shapes
that are guarded, which is what makes these two escapes contract violations.
`docs/design.md` section 18 and `docs/north-star.md:285` both treat model
output as untrusted, so a caller catching only the documented `ModelCallError`
can be taken down by server output.

#### Finding 8 — empty tool list is always sent — CONFIRMED (non-blocking stands)

`models.py:133-139` builds the `"tools"` key unconditionally; the test file
passes `tools=[]` in five of seven tests, so `"tools": []` goes on the wire in
those paths (the fake server accepts it — all seven tests pass). The
behavioral claim is verified. The consequence claim ("some OpenAI-compatible
servers reject or misbehave on an empty `tools` array") was not testable in
this environment — no second server exists yet — but it is stated as a
forward-looking risk with "nothing breaks today", which is honest.
Non-blocking is right.

#### Finding 9 — backoff schedule not pinned — CONFIRMED (non-blocking stands)

`grep -n "slept" tests/test_models.py`: `slept` is asserted exactly once, at
line 103 (`assert slept == [2.0]`, the `Retry-After` path);
`test_retry_gives_up_after_max_retries` builds `slept` (line 109) and never
asserts it; its four scripted 429s carry no header, so the fallback branch
runs three times unasserted. Probe confirmed the fallback values (`no header
-> 1.0` at attempt 0, i.e. `1, 2, 4`). Replacing the fallback backoff with a
constant or `sleep(0)` would keep the whole suite green. Correction: the
finding cites `tests/test_models.py:354-361`; the test is at 106-113 in the
committed 168-line file. Content accurate.

#### Finding 10 — no static protocol-conformance check — CONFIRMED (non-blocking stands)

`grep -rn "ModelAdapter" src/ tests/` returns only its definition
(`models.py:66`) and one docstring mention. No annotation, assignment or test
ties `LocalOpenAIAdapter` to the protocol, so pyright has nothing to check —
the class could drift with green types and green tests. The fix direction was
verified to work: a throwaway scratch file containing
`_check: ModelAdapter = LocalOpenAIAdapter("http://x", "m")` ran under
`uv run pyright` → `0 errors, 0 warnings, 0 informations`, so the current
class satisfies the protocol and such a line would hold pyright to it forever.
(The probe file was deleted.)

#### Finding 11 — bare `object()` where 3.15 has `sentinel()` — CONFIRMED (cosmetic stands)

`uv run python -c "print(sentinel('MISSING'))"` on the project's interpreter
(Python 3.15.0) prints `MISSING` — the built-in exists.
`tests/test_models.py:20` uses `HANG = object()`. Cosmetic, as stated; the
house Python rule does prefer `sentinel()`.

### Spot-checks of what the reviewer approved

**4xx never retried, bound at 3 retries — SOUND.** Probe against the committed
adapter with a loopback fake server, one status at a time:

```text
400/401/403/404/409/422/499: 1 exception, requests=1  (each)
503 always: requests=4 (1 + 3 retries)
429 always: requests=4 (1 + 3 retries)
```

No non-429 4xx is retried; retriable statuses stop at 4 total attempts. The
429-retry is required by the brief ("backoff retry on 429/5xx"), and
`test_no_retry_on_400` pins the single-request case. Note the
timeout/`ConnectError` branch shares the same `attempt` budget, so it is
bounded identically.

**No SDK type past `models.py`, no test touches the network — SOUND.**
`grep -rn "httpx" src/ tests/`: hits only in `src/pager_duel/models.py`; no
test imports httpx. `tests/test_models.py` imports only `LocalOpenAIAdapter,
ModelCallError, ToolSpec, Usage` from `pager_duel.models`, and its only URL is
`http://127.0.0.1:{port}` from the fixture's
`ThreadingHTTPServer(("127.0.0.1", 0), _Handler)` — loopback, ephemeral port,
no hosted model reachable. `pyproject.toml` adds `httpx` as the sole new
dependency.

### Corrections and notes

- Findings 1 and 9 cite line numbers (`tests/test_models.py:372-376`,
  `:354-361`) that do not exist in the committed 168-line test file; the
  actual locations are 124-128 and 106-113. The described tests and their
  content are accurate — this looks like stale line numbers, not a wrong
  finding.
- Finding 6's "unreachable" is false only for `max_retries < 0` (probe above),
  so the stated fix of deleting both lines would introduce an `AttributeError`
  path for that input; the fix needs a guard.
- Noted, out of scope: HTTP 408 falls into the never-retried 4xx branch even
  though the design says retry on "timeouts" — a server answering 408 is not
  retried.

## Response

All 11 findings were confirmed and 0 rejected. Nine are fixed; two and the
checker's out-of-scope note are written down with reasons below.

Pre-fix evidence: the seven new or strengthened behaviour tests were run
against the committed code before the fix — `7 failed, 7 passed in 8.12s`,
the failures being exactly the pinned ones (missing `model` attribute,
`[86400.0] == [60.0]`, `0 == 1` requests, leaked `TypeError`s, `"tools"`
present). After the fix: `uv run pytest tests/test_models.py -q` →
`14 passed in 8.12s`; full fast suite `199 passed in 34.36s`; `uv run pyright`
→ `0 errors, 0 warnings, 0 informations`; `uv run python gates/run.py` → exit 0.

### Fixed

- **Finding 1 (blocking).** `test_timeout_raises` rewritten: every attempt
  hangs, and the test asserts `ModelCallError`, `len(REQUESTS) == 4` (timeouts
  are retried) and elapsed time under 5 s — four timed attempts at 0.3 s each
  finish near 1.2 s, while a removed timeout would make each attempt take the
  server's 5 s hang. Proven able to fail: with the `timeout=` argument
  temporarily removed from the client, the test failed with
  `AssertionError: assert 1 == 4` in 5.56 s; the argument was restored.
- **Finding 2 (blocking).** `StepResult` carries `model: str`;
  `_parse_completion` returns the name the server answered with, and
  `complete()` falls back to the requested name when the server names none.
  Pinned by `test_result_holds_the_model_name_the_server_answered_with` and
  `test_result_falls_back_to_the_requested_model_when_the_server_names_none`.
  The fallback decision is recorded: a recording always holds a name, and when
  the server does not state one the only honest candidate is the one that was
  requested; every in-scope local server does answer with a name.
- **Finding 3.** `Retry-After` is capped at `RETRY_AFTER_MAX_S = 60.0`;
  `inf` and absurd values collapse to the cap, negatives and `nan` to 0.
  Pinned by `test_retry_after_is_capped` (`slept == [60.0]` for a server that
  asks for 86400).
- **Finding 6.** `max_retries` is clamped at 0 in the constructor, and the
  retry loop was restructured to `while True` so every path returns or raises:
  the dead `last_error` seed and the unreachable trailing `raise` are gone,
  and the `max_retries < 0` case the checker found now behaves like 0. Pinned
  by `test_max_retries_is_clamped_at_zero`.
- **Finding 7.** Tool-call `arguments` that are not a string, and usage token
  counts that are not numbers, now raise `ModelCallError` as the docstrings
  promise (`_token_count` guard; `isinstance` guard on `arguments`). Pinned by
  `test_tool_call_arguments_that_are_not_a_string_are_a_model_call_error` and
  `test_usage_that_is_not_a_number_is_a_model_call_error`.
- **Finding 8.** The request omits `tools` entirely when the list is empty.
  Pinned by `test_empty_tool_list_is_omitted_from_the_request`.
- **Finding 9.** `test_retry_gives_up_after_max_retries` now asserts
  `slept == [1.0, 2.0, 4.0]`, pinning the no-header backoff schedule. This is
  a pinning addition, not a behaviour change: it passed before the fix too.
- **Finding 10.** `tests/test_models.py` pins
  `_ADAPTER_SATISFIES_THE_PROTOCOL: ModelAdapter = LocalOpenAIAdapter(...)`,
  so pyright enforces protocol conformance forever. The checker had verified
  the assignment type-checks.
- **Finding 11.** `HANG` is now `sentinel("HANG")`, the Python 3.15 built-in;
  pyright knows it (0 errors).

### Not fixed, with reasons

- **Finding 4 (HTTP-date `Retry-After`).** Every server in scope — the local
  llama-server now and the OpenAI-style endpoints behind it — sends
  delta-seconds, and the integer path is pinned. Date parsing is code for a
  case that cannot occur here; if a server that uses dates ever appears, this
  gets fixed with that evidence.
- **Finding 5 (per-socket vs per-call timeout).** httpx has no whole-call
  timeout knob; honoring a literal per-call deadline needs a deadline wrapper
  around every attempt. Against the trusted local server the stall case — what
  the 300 s rule targets — is covered, timeouts are now pinned as retriable,
  and the wall-clock limit the design actually enforces is the agents'
  20 minutes between steps. A wrapper is disproportionate until a slow-drip
  server is real.
- **The checker's 408 note.** A server-sent 408 stays in the never-retried 4xx
  class: no server in scope sends it, and the design's retry-on-timeouts rule
  is honored by the client-side timeout branch, which is now pinned. If a 408
  ever shows up in a recording, this gets revisited with that evidence.