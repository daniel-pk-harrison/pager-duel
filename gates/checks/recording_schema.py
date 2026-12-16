"""Gate: every file under recordings/ is a recording, and every milestone's Recording: line resolves.

A recording is a `.jsonl` whose first line is a valid schema event, or a `.json`
holding a JSON array of events that starts with the schema event; every line
parses, every event carries a type from ALLOWED_EVENT_TYPES, every `break`
event's diff holds well-formed Changes, and every `verdict` event recomputes to
the decision recorded beside it. A `docs/milestones/*.md` file's `Recording:`
line must resolve to a non-empty recording that holds a verdict event.

The allowed type list lives here because this gate is the repo's single source
of truth for it: the writer (recording.py, match.py) emits exactly these seven
types, and no other type may appear in a recording without this list growing.
"""

import json
import re
import sys
from pathlib import Path
from typing import Any, cast

from pager_duel.recording import SCHEMA_VERSION, Event, read_events
from pager_duel.referee import recompute_verdict

REPO_ROOT = Path(__file__).resolve().parents[2]

ALLOWED_EVENT_TYPES = frozenset({"schema", "match", "health", "checks", "break", "steps", "verdict"})

# The milestone line AGENTS.md's milestone rules require, e.g. `Recording: recordings/m1/m1-first-match.jsonl`.
RECORDING_LINE = re.compile(r"^Recording:\s+(\S+)\s*$", re.MULTILINE)


def _is_schema_event(event: object) -> bool:
    """Whether an event is the schema event every recording starts with."""
    if not isinstance(event, dict):
        return False
    typed = cast("dict[str, Any]", event)
    return (
        typed.get("type") == "schema"
        and typed.get("version") == SCHEMA_VERSION
        and isinstance(typed.get("writer_version"), str)
        and bool(typed["writer_version"])
    )


def _parse(line: str) -> object:
    """One line's JSON, or None when it does not parse."""
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return None


def _events_of(path: Path) -> list[object]:
    """A recording's events: the parsed array for a .json file, read_events for a .jsonl one."""
    if path.suffix == ".json":
        return list(_json_array(path))
    return list(read_events(path))


def _dicts(events: list[object]) -> list[dict[str, Any]]:
    """The events that are JSON objects, retyped for the checks that read their keys."""
    return [cast("dict[str, Any]", event) for event in events if isinstance(event, dict)]


def _jsonl_problems(path: Path) -> list[str]:
    """The problems in a .jsonl recording: an empty file, lines that do not parse, a bad first line."""
    problems: list[str] = []
    first: object = None
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        if _parse(line) is None:
            problems.append(f"{path}: line {number} does not parse")
        if first is None:
            first = _parse(line)
    if not problems:
        if first is None:
            return [f"{path}: is empty"]
        if not _is_schema_event(first):
            problems.append(f"{path}: the first line is not a schema event")
    return problems


def _json_array_problems(path: Path) -> list[str]:
    """The problems in a .json recording: it does not parse, is not an array, or lacks the schema event."""
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as err:
        return [f"{path}: does not parse: {err.msg}"]
    if not isinstance(parsed, list):
        return [f"{path}: a .json recording must be a JSON array of events"]
    events = cast("list[Any]", parsed)
    if not events:
        return [f"{path}: is empty"]
    if not _is_schema_event(events[0]):
        return [f"{path}: the first event is not a schema event"]
    return []


def _json_array(path: Path) -> list[Any]:
    """A .json recording's parsed array, or an empty list when the file does not hold one."""
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    except OSError:
        return []
    return cast("list[Any]", parsed) if isinstance(parsed, list) else []


def _change_problems(path: Path, event_number: int, position: int, change: object) -> list[str]:
    """The problems in one break-diff entry: a Change needs op, kind, name and fields, each the right shape.

    This is the located replacement for a bare KeyError: a diff entry missing
    one of its keys names the file, the event and the entry, and says which key.
    """
    where = f"{path}: event {event_number} diff entry {position}"
    if not isinstance(change, dict):
        return [f"{where} is not an object"]
    entry = cast("dict[str, Any]", change)
    problems: list[str] = []
    for key in ("op", "kind", "name"):
        value = entry.get(key)
        if not isinstance(value, str) or not value:
            problems.append(f"{where}: {key!r} is missing or not a string")
    if not isinstance(entry.get("fields"), dict):
        problems.append(f"{where}: 'fields' is missing or not an object")
    return problems


def _verdict_problems(path: Path, events: list[object]) -> list[str]:
    """The problems where a recording's verdict events do not recompute to what was recorded."""
    verdicts = [event for event in _dicts(events) if event.get("type") == "verdict"]
    if not verdicts:
        return []
    try:
        verdict = recompute_verdict(cast("list[Event]", events))
    except (AttributeError, ValueError, KeyError, TypeError) as err:
        return [f"{path}: the verdict does not recompute: {err}"]
    recorded = verdicts[-1]
    if recorded.get("won") != verdict.won or recorded.get("why") != verdict.why:
        return [
            (
                f"{path}: the recorded verdict (won={recorded.get('won')!r}, why={recorded.get('why')!r})"
                f" is not the one its inputs recompute to (won={verdict.won!r}, why={verdict.why!r})"
            )
        ]
    return []


def check_recording(path: Path) -> list[str]:
    """Every problem in one recording file: its schema shape, its event types, its diffs and its verdicts.

    A file that cannot be read is itself one located problem, never a traceback.
    """
    try:
        problems = _json_array_problems(path) if path.suffix == ".json" else _jsonl_problems(path)
        events = _events_of(path)
    except OSError as err:
        return [f"{path}: cannot be read: {err}"]
    for number, event in enumerate(events, start=1):
        if not isinstance(event, dict):
            problems.append(f"{path}: event {number} is not an object")
            continue
        typed = cast("dict[str, Any]", event)
        kind = typed.get("type")
        if kind not in ALLOWED_EVENT_TYPES:
            allowed = ", ".join(sorted(ALLOWED_EVENT_TYPES))
            problems.append(f"{path}: event {number} has type {kind!r}: not one of {allowed}")
        if kind == "break":
            diff = typed.get("diff")
            if not isinstance(diff, list):
                problems.append(f"{path}: event {number}: a break event needs a diff list")
            else:
                for position, change in enumerate(cast("list[Any]", diff)):
                    problems.extend(_change_problems(path, number, position, change))
    problems.extend(_verdict_problems(path, events))
    return problems


def check_milestones(root: Path) -> list[str]:
    """Every problem in the milestone docs: each Recording: line resolves to a verdict-bearing recording."""
    problems: list[str] = []
    for doc in sorted((root / "docs/milestones").glob("*.md")):
        for reference in RECORDING_LINE.findall(doc.read_text(encoding="utf-8")):
            recording = root / reference
            if not recording.is_file():
                problems.append(f"{doc}: Recording: {reference} does not exist")
                continue
            events = _events_of(recording)
            if not events:
                problems.append(f"{doc}: Recording: {reference} is empty")
            elif not any(event.get("type") == "verdict" for event in _dicts(events)):
                problems.append(f"{doc}: Recording: {reference} holds no verdict event")
    return problems


def main(root: Path = REPO_ROOT) -> int:
    """Check every recording and milestone under root."""
    problems: list[str] = []
    recordings = root / "recordings"
    if recordings.is_dir():
        for path in sorted(recordings.rglob("*")):
            if path.is_file() and path.suffix in (".jsonl", ".json"):
                problems.extend(check_recording(path))
    problems.extend(check_milestones(root))
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
