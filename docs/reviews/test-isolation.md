# The tests leave the real repo alone

Claude wrote the change, reviewed it and checked the review, each in a fresh session.
The reports are shortened here.

## Review

Nothing blocks.
Only two test files start git, and the fix covers both.
The reviewer pushed from a linked checkout to a local remote with the hooks on.
With the fix, the repo stayed as it was. Without it, the main checkout was marked as bare and the linked one lost its index, which is what had happened.
Nothing in the tests, the source, the gates or CI reads or sets a `GIT_` variable.

1. `tests/test_isolation.py`: the files that start git are named by hand, so a new one is protected but not exercised here.
2. `tests/conftest.py`: the variables go before each test, so git started while a file loads, or from a session fixture, would still see them. Nothing does that today.
3. `tests/conftest.py`: dropping every `GIT_` variable also drops ones that keep a personal git config out of the tests. Nobody sets those today.

## Check

- 1: confirmed, does not block. The list is complete today.
- 2: confirmed, does not block. A file that ran git while loading, and a session fixture that did, both changed the throwaway repo. With the variables dropped when `tests/conftest.py` loads, neither did. That file loads before every other test file.
- 3: confirmed, does not block. With such variables set, the test's commit used the personal config again.

## Response

1. A comment says to add such files to the list.
2. The variables are now dropped once, when `tests/conftest.py` loads.
3. Left alone: nobody sets them, and dropping everything is the simplest rule.

Without the fix, the new test failed:

```text
E       AssertionError: assert 'true' == 'false'
FAILED tests/test_isolation.py::test_a_push_from_a_linked_checkout_leaves_the_repo_alone
```
