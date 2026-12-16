"""Stop hook: sends the builder back to work while a milestone is neither finished nor parked.

Finished means docs/milestones/<n>.md is on main. Parked means an open issue labelled
`parked` whose title starts with `M<n>:`. A turn may also end while a subagent or a command
with a time limit runs in the background, because Claude Code wakes the session when it ends.
A server never ends, so it does not count.
It applies only to the builder: a session whose model runs on this machine.
Standard library only.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

BUILDER_MODEL = "qwen4-35b"
LOCAL_SERVER = re.compile(r"https?://(127\.0\.0\.1|localhost)(:|/|$)")
MILESTONES = range(1, 6)
TIME_LIMIT = re.compile(r"(^|[;&|]\s*)timeout\s+(-\S+\s+)*\d")


def run(root: Path, *args: str) -> str:
    """Return what a command prints, or nothing if it fails."""
    try:
        return subprocess.run(args, cwd=root, capture_output=True, text=True, check=True, timeout=20).stdout
    except (subprocess.SubprocessError, OSError):
        return ""


def find_finished(root: Path) -> set[int]:
    """Read the milestones recorded on main, as GitHub has it."""
    run(root, "git", "fetch", "--quiet", "origin", "main")
    names = run(root, "git", "ls-tree", "--name-only", "origin/main", "docs/milestones/")
    return {int(n) for n in re.findall(r"^docs/milestones/([1-5])\.md$", names, re.MULTILINE)}


def find_parked(root: Path) -> set[int]:
    """Read the milestones that wait for the owner."""
    listed = run(
        root, "gh", "issue", "list", "--state", "open", "--label", "parked", "--limit", "100", "--json", "title"
    )
    titles = [issue["title"] for issue in json.loads(listed or "[]")]
    return {int(found[1]) for title in titles if (found := re.match(r"M([1-5]):", title))}


def will_end(job: dict[str, Any]) -> bool:
    """Say whether a background job is sure to end and wake the session."""
    return job.get("type") in {"subagent", "workflow"} or bool(TIME_LIMIT.search(job.get("command") or ""))


def decide(stop: dict[str, Any], finished: set[int], parked: set[int]) -> str | None:
    """Return why the builder has to carry on, or None if it may stop."""
    jobs = stop.get("background_tasks") or []
    open_ones = [n for n in MILESTONES if n not in finished | parked]
    if not open_ones or any(will_end(job) for job in jobs):
        return None
    left_running = (
        " Background jobs without a time limit are still running: stop the ones you are done with, and start long "
        "ones as `timeout <seconds> <command>` so that you can wait for them."
    )
    return (
        f"Not finished. Milestones still open: {', '.join(f'M{n}' for n in open_ones)}. Nobody is waiting to answer, so "
        "carry on: check `git status`, open pull requests, the plan and its ledger, then do the next task. If a milestone "
        "cannot proceed without the owner, open an issue labelled `parked`, titled `M<n>: <what is needed>`, saying what "
        "was tried and what is needed, then do work that does not depend on it." + (left_running if jobs else "")
    )


def main() -> None:
    """Read the stop event from stdin and print a block if there is work left."""
    if (
        not LOCAL_SERVER.match(os.environ.get("ANTHROPIC_BASE_URL", ""))
        or os.environ.get("ANTHROPIC_MODEL") != BUILDER_MODEL
    ):
        return
    root = Path(__file__).resolve().parents[2]
    reason = decide(json.load(sys.stdin), find_finished(root), find_parked(root))
    if reason:
        print(json.dumps({"decision": "block", "reason": reason}))


if __name__ == "__main__":
    main()
