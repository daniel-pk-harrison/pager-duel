"""Gate: every break event in every recording carries its validation verdict.

A break event without its verdict is the gap issue #49 guards: a writer that
stopped emitting it would pass the recording_schema gate, and the repeat rule's
reader (match.seen_fingerprints) skips a verdict-less break silently, so the
break would quietly never count toward the fingerprints shown to the breaker.
The verdict must hold the shape the writer emits — a boolean `passed` and a
`rules` object of booleans — and not the rule names: recordings predating the
owner's decisions of 2026-12-16 carry the older rule names.

This is its own file because gates/checks/recording_schema.py is protected:
only the owner changes it, and a new gate goes in a new file (AGENTS.md,
Gates). A recording that does not parse at all is left to that gate; this one
stays on the break events it can see.
"""

import json
import sys
from pathlib import Path
from typing import Any, cast

from pager_duel.recording import read_events

REPO_ROOT = Path(__file__).resolve().parents[2]


def _events_of(path: Path) -> list[object]:
    """A recording's events, or an empty list when the file cannot be read as one."""
    try:
        if path.suffix == ".json":
            parsed = json.loads(path.read_text(encoding="utf-8"))
            return cast("list[Any]", parsed) if isinstance(parsed, list) else []
        return list(read_events(path))
    except OSError, ValueError:
        return []


def _validation_problems(path: Path, event_number: int, event: dict[str, Any]) -> list[str]:
    """The problems in one break event's validation verdict: a located message, never a traceback."""
    where = f"{path}: event {event_number}"
    validation = event.get("validation")
    if not isinstance(validation, dict):
        return [f"{where}: a break event needs a validation object"]
    entry = cast("dict[str, Any]", validation)
    problems: list[str] = []
    if not isinstance(entry.get("passed"), bool):
        problems.append(f"{where}: validation 'passed' is missing or not a boolean")
    rules = entry.get("rules")
    if not isinstance(rules, dict):
        problems.append(f"{where}: validation 'rules' is missing or not an object")
    else:
        for key, value in cast("dict[str, Any]", rules).items():
            if not isinstance(value, bool):
                problems.append(f"{where}: validation rule {key!r} is not a boolean")
    return problems


def check_recording(path: Path) -> list[str]:
    """Every problem in one recording: a break event without a well-shaped validation verdict."""
    problems: list[str] = []
    for number, event in enumerate(_events_of(path), start=1):
        if not isinstance(event, dict):
            continue
        typed = cast("dict[str, Any]", event)
        if typed.get("type") == "break":
            problems.extend(_validation_problems(path, number, typed))
    return problems


def main(root: Path = REPO_ROOT) -> int:
    """Check every recording under root."""
    problems: list[str] = []
    recordings = root / "recordings"
    if recordings.is_dir():
        for path in sorted(recordings.rglob("*")):
            if path.is_file() and path.suffix in (".jsonl", ".json"):
                problems.extend(check_recording(path))
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
