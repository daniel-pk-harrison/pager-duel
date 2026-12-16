# Setup: the first gates and the agent files

Claude wrote the setup, reviewed it and checked the review, each in a fresh session.
The reports are shortened here.

## Review

The reviewer ran the guard, the policy and the hooks in a clone, with commands a builder would type.

1. **Blocks.** `keep_going.py`: any background job lets the builder stop, even a server that never ends, so it can go idle for good.
2. **Blocks.** `guard.py`: shell keywords, `bash -c` and `eval` hide the real command. A delete in a loop passes the guard and then waits for a person.
3. **Blocks milestone 3.** The session points `ANTHROPIC_BASE_URL` at the local server, so a hosted match would be played by the local model and recorded as Claude. `cat` with a wildcard also reads the key file.
4. **Blocks.** Claude Code adds its own credit to commits and pull requests, which would end up on `main`.
5. A new gate counts as protected as soon as it is on disk, so the builder cannot fix its own.
6. `gh issue edit` and `gh label` can apply the owner's label.
7. A change to pytest's settings can drop the gate tests from CI.
8. Git hooks can be turned off through their own git settings, or with `export SKIP`.
9. Text in heredocs and comments is read as commands, with a misleading refusal.
10. The cluster check does not run when only files outside `src/` and `tests/cluster/` change.
11. Recordings outside `recordings/` count toward the size limit.
12. Nothing says how to rerun CI after changing only a title or description.
13. A pasted report with its own headings makes a review section look empty.
14. A comment at the top of a file turns strict type checking off.
15. Some harmless commands are refused, such as `helm repo add`.

## Check

A second session reproduced each finding in its own clone.
None was rejected outright.

- Confirmed: 1, 2, 3, 4, 6, 7, 8, 9, 10, 11, 12, 14, 15.
- Partly: 5 (tests for new gates do have a place, `tests/checks/`) and 13 (only when the pasted heading comes straight after the section's own).
- Blocking: 1, 2, 3 and 5.
- 4: emptying Claude Code's own setting is enough. Refusing every other credit line would also refuse the owner's commits.
- 8: CI repeats these checks, so close the obvious ways and leave the rest.

## Response

All fifteen are fixed.
1, 2, 5, 6, 8, 9, 11, 13 and 15 have tests in `tests/gates/`, and 14 has a gate of its own.
For 4 the setting is off, for 7 CI also runs the gate tests by name, and for 10 the check now runs for everything except text, the website and the gates.
3 and 12 are instructions in `AGENTS.md`, because the code they apply to does not exist yet. The key file part of 3 is in the guard, with a test.

Against the old code, the new tests gave 23 failures. For example:

```text
FAILED test_hooks.py::test_stopping[finished6-parked6-jobs6-False]
FAILED test_hooks.py::test_shortcuts_are_refused[! git push origin main]
FAILED test_hooks.py::test_a_new_gate_can_be_changed_until_it_is_merged
FAILED test_policy.py::test_review_record_needs_all_three_parts
23 failed, 83 passed
```
