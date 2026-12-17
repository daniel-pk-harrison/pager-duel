"""Keeps every test away from the repo it runs in."""

import os

import pytest


@pytest.fixture(autouse=True)
def forget_the_git_hook(monkeypatch: pytest.MonkeyPatch) -> None:
    """Drop git's own variables: in a hook, GIT_DIR sends every git command to the real repo, whatever its folder."""
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
