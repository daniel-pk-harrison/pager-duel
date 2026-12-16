"""The match recording: an append-only JSONL event log, one typed event per line."""

import json
import os
from importlib.metadata import version
from pathlib import Path
from typing import Any

type Event = dict[str, Any]

SCHEMA_VERSION = 1
WRITER_VERSION = version("pager-duel")


def _schema_event() -> Event:
    """The first line of every recording: the schema version and the writer's version."""
    return {"type": "schema", "version": SCHEMA_VERSION, "writer_version": WRITER_VERSION}


def append_event(path: Path, event: Event) -> None:
    """Append one event as a single JSON line, creating the file with its schema line when new."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists() or path.stat().st_size == 0
    # A crash mid-write can leave a truncated last line; close it off so the
    # next event stays on its own line and survives to be read.
    truncated = False
    if not new_file:
        with path.open("rb") as probe:
            probe.seek(-1, os.SEEK_END)
            truncated = probe.read(1) != b"\n"
    with path.open("a", encoding="utf-8") as handle:
        if new_file:
            handle.write(json.dumps(_schema_event(), sort_keys=True) + "\n")
        if truncated:
            handle.write("\n")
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
