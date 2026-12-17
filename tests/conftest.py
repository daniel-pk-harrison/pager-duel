"""Keeps the tests away from the repo they run in.

In a hook, git can set GIT_DIR, which sends every git command to the real repo, whatever its folder.
Dropped here, before any test file loads, so that nothing in the tests can inherit it.
"""

import os

for name in [name for name in os.environ if name.startswith("GIT_")]:
    del os.environ[name]
