# Review record: the hosted adapter (milestone 3, task 1)

Range 76e5494..a5a206d, one implementer commit; this record adds no code.
The Review and Check sections are the two subagents' reports copied
word-for-word. The Response is the controller's: finding 3 is fixed in the
pull request body; findings 1, 2 and 4 are documented there with their
reasons. No behavior changed after the review, so no test-first fix
requirement applies.

## Review

Reviewer: fresh review subagent, 2026-12-16.
Inputs: `docs/north-star.md`, `.superpowers/sdd/m3/task-1-brief.md`, `docs/plans/m3.md` (Global Constraints),
the review diff, and the touched files in the repo.
Nothing was edited, committed or pushed; only the permitted read-only commands were run.

## What was checked and passed

Every brief-pinned value and behaviour was verified in the diff and against the code:

- Constants: `ANTHROPIC_API_URL = "https://api.anthropic.com"`, `ANTHROPIC_VERSION = "2026-10-21"`,
  `HOSTED_MAX_TOKENS = 16000` (src/pager_duel/models.py:28-35). The adapter reads no environment variable
  for its address; the URL is built only from the constant (models.py:511).
- `ModelPrice` frozen slots dataclass with the four pinned fields; `HOSTED_PRICES` has exactly the two
  registry names at the pinned rates, cache write = 1.25x input (models.py:46-64).
- `Usage` grows `cost_usd`/`cache_read_input_tokens`/`cache_creation_input_tokens` with the pinned
  defaults; the local adapter's `_parse_completion` still builds `Usage` from two fields, so all three
  stay at defaults for local calls (models.py:264-267).
- `StepResult.stop_reason: str | None = None` trailing defaulted field; the local `complete` never sets
  it, so local calls leave it `None` (models.py:198-204).
- `HostedKeyError(ModelCallError)` (models.py:42).
- `HostedAnthropicAdapter` constructor signature matches the brief verbatim, including
  `sleep=time.sleep` and `transport` (models.py:454-470); unpriced model raises `ModelCallError` at
  construction (models.py:464), tested by `test_an_unpriced_model_is_refused_at_construction`.
- Request build: requested registry name verbatim, `max_tokens: 16000`, `stream: false`, no
  `temperature`/`top_p`/`top_k`, no `thinking`; the conversion test asserts the whole body with `==`,
  so no extra key can slip in (models.py:479-491, tests/test_models.py:595-626).
- Conversion: system joined with `\n\n` as one cached block; tools as `{name, description, input_schema}`;
  assistant turn as text block then one `tool_use` per call; consecutive tool runs merged into ONE user
  message; history breakpoint on the final message's last block, exactly two breakpoints
  (models.py:313-361, tests/test_models.py:565-644).
- Pricing from the requested entry, answered name only rides `StepResult.model`
  (models.py:419-501, tests/test_models.py:647-738); cost formula matches the brief's pinned expression.
- Retry loop mirrors the local `_post_with_retries`: 429/5xx/timeouts/connection errors retried per the
  existing rule with `_retry_delay`; 401/403 and 400 `credit_exhausted` raise `HostedKeyError` without
  retrying, classified before the generic 4xx branch (models.py:504-532).
- Key handling: sent only as `x-api-key` (models.py:506); no exception, message or returned value
  formats the key; tests assert the synthetic key never appears in exception text.
- The loop's only call site is `agents.py:235` without a `model=` override, so the wire model is always
  the priced constructor name.

Commands run, with output:

```text
uv run pytest tests/test_models.py -q
  22 passed in 8.12s

uv run pytest --ignore=tests/cluster -q
  339 passed, 8 skipped in 41.33s
  (the 8 skips are the pre-existing tests/real gate, unchanged by this diff)

uv run ruff check            -> All checks passed!
uv run ruff format --check   -> 102 files already formatted
uv run pyright               -> 0 errors, 0 warnings, 0 informations
uv run python gates/run.py   -> gate: no_home_paths / recording_schema / strict_types, exit 0
```

Pinned constants verified against the current bundled claude-api reference (cached 2026-11-03, no
network): `claude-opus-5-5` at $4/$20 with cache reads $0.20, `claude-sonnet-5-5` at $2/$10 with cache
reads $0.10, cache writes ~1.25x the input rate (5.0 and 2.50), exact IDs with no date suffix, and
`2026-10-21` as the current API version — that version 400s on `temperature`/`top_p`/`top_k`, which the
adapter correctly omits. No disagreement with the plan's pins.

## Findings

### 1. Pull request is 568 changed lines, over the 400-line guideline

- Place: the whole PR (`git diff --stat 76e5494..a5a206d`: 3 files, 556 insertions, 12 deletions).
- Problem: the north star (section 9) says one pull request is "normally under 400 changed lines".
- Consequence: a heavier review; still far under the CI's 800-line refusal, and the bulk is the 243
  lines of tests the brief itself mandates, so there is no smaller honest split.
- Blocking: no.
- Evidence: `git diff --stat 76e5494..a5a206d` -> `3 files changed, 556 insertions(+), 12 deletions(-)`.

### 2. httpx's `trust_env` still lets proxy environment variables steer hosted traffic

- Place: src/pager_duel/models.py:510 (`httpx.Client(timeout=self.timeout_s, transport=self._transport)`).
- Problem: `httpx.Client` defaults to `trust_env=True`, so `HTTPS_PROXY`/`ALL_PROXY` and `~/.netrc` in
  the environment still affect the call even though the address itself is the pinned constant.
- Consequence: the brief's constraint ("never reads an environment variable for its address") is met —
  the URL is always `https://api.anthropic.com/v1/messages`, and the base-url test passes with the
  variable set — but with a proxy variable set, the request's network path goes through that proxy and
  the `x-api-key` header travels with it. `LocalOpenAIAdapter` (models.py:211) behaves the same way, so
  this mirrors the existing house pattern rather than introducing a new one.
- Blocking: no. A future task could pass `trust_env=False` for the hosted client; it changes no pinned
  requirement today.
- Evidence: `uv run python -c "import httpx, inspect; print(httpx.__version__, inspect.signature(httpx.Client.__init__).parameters['trust_env'].default)"`
  -> `httpx version: 0.29.0`, `trust_env default: True`.

### 3. The live-documentation check of the pinned constants cannot be verified from the diff

- Place: step 3 of the brief; src/pager_duel/models.py:31-32 (the `anthropic-version` docstring claims
  "verified against the current API versioning docs").
- Problem: no pull request exists yet, so the PR has no record of the implementer's live check, and a
  reviewer without network access cannot reproduce "checked against current docs".
- Consequence: the claim rests on the implementer's word. Mitigated here: every pinned constant matches
  the current bundled claude-api reference (see "What was checked" above), so if the implementer's live
  check agreed with the plan, nothing needs correcting; the PR body should still state the check per the
  brief's rule.
- Blocking: no.
- Evidence: comparison against the claude-api skill reference (cached 2026-11-03); `gh pr list` shows
  no open PR for `feat/hosted-adapter` yet.

### 4. An assistant history message with neither text nor tool calls converts to an empty content list

- Place: src/pager_duel/models.py:329-330 with `_tool_use_blocks` (models.py:282-310).
- Problem: `_tool_use_blocks` returns `[]` for an assistant message whose content is empty or not a
  string and that has no `tool_calls`, and `_to_anthropic` sends it as
  `{"role": "assistant", "content": []}`; the Messages API rejects a message with empty content.
- Consequence: such a call would fail with a clean 400 -> `ModelCallError`, never corrupt data or spend
  silently. The agent loop's only call site (agents.py:235) builds history where every assistant message
  carries text or tool calls, so the case cannot arise from the product's own loop; only a hand-built
  history could reach it.
- Blocking: no.
- Evidence: read of models.py:282-361; `grep -n "complete(" src/pager_duel/agents.py` shows the single
  call site passes loop-built history only.

## Verdict

Verdict: 4 findings, 0 blocking — the change implements every brief-pinned value and behaviour, all
permitted checks pass (22 model tests, 339 fast-suite tests, ruff, pyright, gates), and the non-blocking
findings need no change before merge; approve.

## Check

Checker: fresh check subagent, 2026-12-16.
Inputs: `task-1-review.md`, the review diff, `task-1-brief.md`, the touched files, the installed httpx
0.29.0 source, and the bundled claude-api skill reference (cache 2026-11-03).
Nothing in the repo was edited, committed or pushed. No cluster, Docker, port 9932 or hosted-network
calls were made. Scratch lived in `/tmp/pager-duel/check-task-1-20261216/` and was deleted afterwards.

## Finding 1: the pull request is 568 changed lines, over the 400-line guideline

Restated: the whole diff exceeds the north star's "normally under 400 changed lines" guideline.

Verdict: CONFIRMED (non-blocking).

Commands and key output:

```text
git diff --stat 76e5494..a5a206d
  docs/plans/m3.md         |  10 +-
  src/pager_duel/models.py | 315 ++++++++++++++++++++++++++++++++++++++++++++++-
  tests/test_models.py     | 243 +++++++++++++++++++++++++++++++++++-
  3 files changed, 556 insertions(+), 12 deletions(-)

rg -n "400" docs/north-star.md
  265:- One purpose per pull request, normally under 400 changed lines and never over 800, not counting lockfiles, recordings and review records.
```

Reasoning: 556 + 12 = 568 changed lines, over the 400-line guideline and under the 800-line hard refusal.
The north star's exclusions (lockfiles, recordings, review records) do not cover tests or the plan file, so
the full 568 counts. The reviewer's own mitigation stands: 243 of the lines are the tests the brief mandates,
and the plan-file change is the brief's Step 5 tick-off. Nothing to fix before merge.

## Finding 2: httpx's `trust_env` still lets proxy environment variables steer hosted traffic

Restated: `httpx.Client` at models.py:510 is built without `trust_env=False`, so a set `HTTPS_PROXY`/`ALL_PROXY`
still routes the hosted call through that proxy even though the address is the pinned constant.

Verdict: CONFIRMED (non-blocking), with one clause of the finding not reproduced (the `~/.netrc` part).

Commands and key output:

```text
uv run python -c "import httpx, inspect; print(httpx.__version__, inspect.signature(httpx.Client.__init__).parameters['trust_env'].default)"
  httpx version: 0.29.0
  trust_env default: True

rg -n "trust_env|httpx.Client" src/pager_duel/models.py
  211:                with httpx.Client(timeout=self.timeout_s) as client:
  510:                with httpx.Client(timeout=self.timeout_s, transport=self._transport) as client:
```

Neither construction passes `trust_env`, so the default `True` applies. Reproduced the routing effect without
any network call, building the client exactly as the adapter does when `transport` is None (the production
path; the tests pass a `MockTransport`, and httpx only reads env proxies when the transport is None —
`_client.py:685` `allow_env_proxies = trust_env and transport is None`):

```text
HTTPS_PROXY=http://proxy.invalid:8080 uv run python -c "
import httpx
c = httpx.Client(timeout=300.0, transport=None)
for k, v in c._mounts.items():
    print('mount pattern:', k.pattern)
    print('pool type:', type(v._pool).__name__, 'proxy_url:', getattr(v._pool, '_proxy_url', None))
c2 = httpx.Client(timeout=300.0, transport=None, trust_env=False)
print('trust_env=False mounts:', [str(k.pattern) for k in c2._mounts])
"
  mount pattern: https://
  pool type: HTTPProxy proxy_url: URL(scheme=b'http', host=b'proxy.invalid', port=8080, target=b'/')
  trust_env=False mounts: []
```

With the variable set, the client mounts an `HTTPProxy` transport for every `https://` URL pointing at the
env proxy, so a hosted call's connection — and the `x-api-key` header it carries — goes through that proxy.
With `trust_env=False` there are no mounts. The httpx source confirms the mechanism: `_get_proxy_map`
(`_client.py:239-251`) feeds `get_environment_proxies()` into the mounts when `trust_env` is set and no
transport is given.

Not reproduced: the finding's `~/.netrc` clause. `rg -rn "netrc"` over the installed `httpx` and `httpcore`
packages returns nothing — httpx 0.29.0 has no netrc handling to steer. This does not change the verdict: the
proxy clause, which is the substance of the finding, reproduces exactly, and the reviewer's own note stands
that `LocalOpenAIAdapter` (models.py:211) behaves the same way, so this mirrors the house pattern.

## Finding 3: the live-documentation check of the pinned constants cannot be verified from the diff

Restated: the docstring at models.py:31-32 claims `ANTHROPIC_VERSION` was "verified against the current API
versioning docs", but the diff carries no record of that check and no PR exists to carry one.

Verdict: CONFIRMED (non-blocking).

Commands and key output:

```text
git rev-parse --abbrev-ref feat/hosted-adapter@{upstream}
  fatal: no upstream configured for branch 'feat/hosted-adapter'
```

The branch was never pushed, so no PR exists and the diff cannot hold a PR-body record — the finding's
premise reproduces. The docstring claim is in the diff (`ANTHROPIC_VERSION = "2026-10-21"` with
"""The `anthropic-version` header, verified against the current API versioning docs.""", models.py:31-32,
read directly). The live check itself cannot be reproduced here: this session forbids hosted-network calls.

Two things the finding does not mention, both in its favour as written:

- The check IS recorded, outside the diff: `.superpowers/sdd/m3/task-1-report.md` Step 3 names the fetched
  URLs (platform.claude.com versioning and pricing pages, fetched 2026-12-16) and states every pin matched.
  It is untracked, so it is not yet part of any PR; the brief's Step 3 rule ("if a live source disagrees,
  correct the constant and say so in the PR") still wants the check stated in the PR body.
- The constants are consistent with the bundled claude-api skill reference (cache 2026-11-03), which I
  checked offline: `claude-opus-5-5` at $4/$20 with cache reads $0.20, `claude-sonnet-5-5` at $2/$10 with
  cache reads $0.10, the exact IDs with "never append date suffixes", and `2026-10-21` as the current API
  version (the reference states a Messages request sending `temperature`/`top_p`/`top_k` 400s on it). So if
  the implementer's live check agreed with the plan, nothing needs correcting.

Reasoning: the finding is a process/record gap, not a code defect, and its stated facts all reproduce. The
fix is the one the reviewer already names: state the check in the PR body when the PR is opened.

## Finding 4: an assistant history message with neither text nor tool calls converts to an empty content list

Restated: `_tool_use_blocks` returns `[]` for such a message and `_to_anthropic` emits
`{"role": "assistant", "content": []}`, which the Messages API rejects.

Verdict: CONFIRMED (non-blocking), with the API-rejection clause not independently verifiable offline.

Commands and key output (scratch script calling the real `_to_anthropic`):

```text
uv run python /tmp/pager-duel/check-task-1-20261216/scratch.py
  empty-string assistant -> [{"role": "user", "content": "hi"}, {"role": "assistant", "content": []}, ...]
  missing-content assistant -> [{"role": "user", "content": "hi"}, {"role": "assistant", "content": []}, ...]
  None content + empty tool_calls -> [{"role": "user", "content": "hi"}, {"role": "assistant", "content": []}, ...]
```

All three shapes — `content: ""`, no `content` key, and `content: None` with `tool_calls: []` — convert to
an assistant message with an empty content list, exactly as the finding states.

The unreachable-from-the-product claim also checks out:

```text
rg -n "complete\(" src/pager_duel/agents.py
  235:            result = adapter.complete(state["messages"], specs)
```

The single call site passes loop-built history. The loop seeds history with a system and a user message
(agents.py:206-209) and appends assistant messages only via `_assistant_message` (agents.py:140-152), which
is called only on the `result.tool_calls` branch (agents.py:246-248), so every assistant message in the
history always carries `tool_calls` and `_tool_use_blocks` returns a non-empty list. Only a hand-built
history can reach the empty case.

Not verified: the claim that the Messages API rejects `content: []` with a 400. Live calls are forbidden
here, and the bundled claude-api reference does not document that rejection verbatim (its `shared/error-codes.md`
requires only that the `messages` array is non-empty and alternates correctly). The claim is plausible and
the consequence chain is benign either way — an empty-content message would fail loudly at the request
boundary, never corrupt data or spend silently. The reproducible core of the finding (the conversion emits
`content: []`) is proven.

## Context run

```text
uv run pytest tests/test_models.py -q
  22 passed in 8.12s
```

Matches the reviewer's and implementer's reported result.

## Summary

4 findings: 4 confirmed, 0 rejected. No confirmed finding is blocking.

## Response

No code changed after the review. Finding 3 is fixed in the pull request
body, which now states the live-documentation check of the pinned
constants. Findings 1, 2 and 4 are not fixed; the reason for each is
below. None is blocking, and with no behavior change there is no
test-first requirement.

### Finding 1: 568 changed lines, over the 400-line guideline

Not fixed. The task cannot be split smaller without dropping the 243
lines of tests the brief itself mandates: adapter, its tests and the plan
tick-off are the smallest unit with its own test cycle, and the plan's
task structure is merged and reviewed. 568 is well under the north star's
hard 800-line refusal; the 400-line figure is "normally". The pull
request body says the count is deliberate.

### Finding 2: proxy environment variables steer hosted traffic

Not fixed. Checked the environment the program runs in: no HTTP_PROXY,
HTTPS_PROXY, ALL_PROXY or NO_PROXY is set (`env | grep -i -E
'^(http_proxy|https_proxy|all_proxy|no_proxy)='` exits 1, no matches), so
the proxy mount the checker reproduced is inert here. The request address
is still the pinned constant built from it alone; the milestone 1 local
adapter behaves the same way; and changing only the hosted client would
make the two adapters diverge for a risk this environment does not
carry. Recorded as a possible hardening if the program ever runs where
proxy variables are set.

### Finding 3: the live-documentation check is not on the record

Fixed in the pull request body: it now states that the pinned constants
(API version `2026-10-21`, both model IDs, both price entries) were
verified against Anthropic's current versioning and pricing pages on
2026-12-16 and none needed correction. Both subagents independently
confirmed every pin against the bundled claude-api reference offline, and
the implementer's full account (fetched URLs, per-constant results) is in
the untracked task report.

### Finding 4: an empty assistant history message converts to empty content

Not fixed. The checker confirmed the conversion output but also that the
product's only call site (`src/pager_duel/agents.py:235`) passes
loop-built history in which every assistant message carries `tool_calls`,
so the empty case is reachable only from a hand-built history. The
consequence is benign — a loud failure at the request boundary, no
corrupted data, no silent spend. A conversion branch for it would be code
the product never exercises.
