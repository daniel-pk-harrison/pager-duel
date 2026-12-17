"""Stop hook: asks the builder why it stops while a milestone is neither finished nor parked.

Finished means docs/milestones/<n>.md is on main. Parked means an open issue labelled
`parked` whose title starts with `M<n>:`. A turn may also end while a subagent runs, because
Claude Code wakes the session when it ends.
The builder is asked once and its answer is accepted: CLAUDE_CODE_STOP_HOOK_BLOCK_CAP is 1 in
settings.json, and Claude Code starts counting again after each tool call. That limit holds for
every session in this repo.
The question itself is only for the builder: a session whose model runs on this machine.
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
WAKES = {"subagent", "workflow"}  # background jobs that are sure to end and wake the session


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


def decide(stop: dict[str, Any], finished: set[int], parked: set[int]) -> str | None:
    """Return what to ask the builder, or None if it may stop."""
    open_ones = [n for n in MILESTONES if n not in finished | parked]
    jobs = stop.get("background_tasks") or []
    if not open_ones or any(job.get("type") in WAKES for job in jobs):
        return None
    if jobs:
        may_stop = (
            "If the owner asked you to pause, or you are waiting for a background job that ends by itself, say which in "
            "one line without calling a tool, and the turn ends. A server does not end by itself."
        )
    else:
        may_stop = (
            "If the owner asked you to pause, say so in one line without calling a tool, and the turn ends. "
            "Nothing is running that would wake you, and CI or a merge does not: to wait for one, run "
            "`timeout <seconds> gh pr checks <number> --watch` in the background."
        )
    return (
        f"Automatic check, not the owner. Milestones still open: {', '.join(f'M{n}' for n in open_ones)}. {may_stop} "
        "Otherwise carry on by calling a tool now: check `git status`, open pull requests, the plan and its ledger, then "
        "do the next task. If a milestone cannot proceed without the owner, open an issue labelled `parked`, titled "
        "`M<n>: <what is needed>`, saying what was tried and what is needed, then do work that does not depend on it."
    )


def main() -> None:
    """Read the stop event from stdin and print the question if there is work left."""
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
