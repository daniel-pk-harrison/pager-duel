"""The tests stay out of the repo that git is working on when it runs them from a hook."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Add a test file here when it starts git.
TESTS_THAT_RUN_GIT = ["tests/gates/test_hooks.py", "tests/checks/test_no_home_paths.py"]


def git(folder: Path, *args: str) -> str:
    """Run git in a folder and return what it prints."""
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    return subprocess.run(["git", *who, *args], cwd=folder, check=True, capture_output=True, text=True).stdout.strip()


def test_a_push_from_a_linked_checkout_leaves_the_repo_alone(tmp_path: Path) -> None:
    repo, linked = tmp_path / "repo", tmp_path / "linked"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "commit", "-q", "--allow-empty", "-m", "start")
    git(repo, "worktree", "add", "-q", str(linked))
    hook_env = os.environ | {"GIT_DIR": git(linked, "rev-parse", "--absolute-git-dir")}

    tests = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *TESTS_THAT_RUN_GIT],
        cwd=ROOT,
        env=hook_env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert git(repo, "config", "core.bare") == "false"
    assert git(linked, "ls-files") == ""
    assert tests.returncode == 0, tests.stdout
