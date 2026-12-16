"""The match recording: an append-only JSONL event log, one typed event per line."""

import json
from pathlib import Path
from typing import Any

type Event = dict[str, Any]

SCHEMA_VERSION = 1
WRITER_VERSION = "0.1.0"


def _schema_event() -> Event:
    """The first line of every recording: the schema version and the writer's version."""
    return {"type": "schema", "version": SCHEMA_VERSION, "writer_version": WRITER_VERSION}


def append_event(path: Path, event: Event) -> None:
    """Append one event as a single JSON line, creating the file with its schema line when new."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        if handle.tell() == 0:
            handle.write(json.dumps(_schema_event(), sort_keys=True) + "\n")
        handle.write(json.dumps(event, sort_keys=True) + "\n")
        handle.flush()


def read_events(path: Path) -> list[Event]:
    """Read every event in order; lines that fail to parse are skipped, so a truncated last line is ignored."""
    events: list[Event] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return events
