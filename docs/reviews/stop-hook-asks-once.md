# The stop hook asks once

Claude wrote the change, reviewed it and checked the review, each in a fresh session.
The reports are shortened here.

## Review

The reviewer ran the gate tests, ran the hook on five kinds of stop, and tried the limit of one in Claude Code with a hook that always blocks.
A plain stop was asked once and then ended. After a tool call, the next stop was asked again.

1. **Blocks.** The hook's question and the matching line in `AGENTS.md` accept "waiting for a job that ends by itself", even when nothing runs in the background. A CI run or a merge ends by itself but never wakes the session, so the builder can answer "waiting for CI" and sit idle until the owner returns.
2. The question does not say that any reply without a tool call ends the turn. A model that first writes "Understood, continuing" loses the push back to work.
3. `AGENTS.md`: the north star lists the stop hook as a gate, so "comes before the stop hook, but the gates still apply" contradicts itself. "Comes before" can also be read as order in time.
4. `.claude/settings.json`: the limit holds for every session in this repo, not only the builder's.
5. `AGENTS.md`: "the session may end only when … the owner asks you to pause", but a pause ends a turn, not the session.

## Check

The checker ran the hook's decision on several lists of background jobs, and the builder's model five times with the real hook and settings.

- 1: confirmed for the hook, and it blocks. With nothing running, the question still offered the excuse. Told that its pull request was waiting for CI, the model answered "Waiting on PR #99's CI checks to finish on their own", and the turn ended with nothing to wake it. Rejected for `AGENTS.md`, which speaks only of a background `timeout` command.
- 2: partly. A reply without a tool call does end the turn, but the model went straight to work when it should.
- 3: partly. The contradiction is real. The reading as time is possible but weak.
- 4: confirmed. A note is enough.
- 5: confirmed.

## Response

All five are fixed.

1. The question offers waiting as an answer only while a background job runs. Otherwise it says that nothing will wake the builder, and how to wait for CI.
2. It now says to carry on by calling a tool.
3. The owner's word "outranks this file and the stop hook's question", and "the other gates still apply".
4. The hook's description says so.
5. The session and the turn have a sentence each.

Against the old wording, the new tests failed:

```text
FAILED tests/gates/test_hooks.py::test_the_question_says_how_to_pause_and_how_to_carry_on
FAILED tests/gates/test_hooks.py::test_waiting_is_an_answer_only_while_a_job_runs[jobs0-False]
FAILED tests/gates/test_hooks.py::test_waiting_is_an_answer_only_while_a_job_runs[jobs1-True]
3 failed, 91 passed
```

The builder's model then got the same question about a pull request waiting for CI, four times with each wording.
With the old one it stopped with nothing to wake it twice. With the new one it never did, and twice it started a background watch.
Asked to pause, or waiting for a background command, it was asked once and the turn ended. It woke when the command finished.
