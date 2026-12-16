"""The match recording: an append-only JSONL event log."""

from pathlib import Path

from pager_duel.recording import SCHEMA_VERSION, append_event, read_events

MATCH = {"type": "match", "ts": "2026-12-15T10:00:00+00:00", "plan": "one-break"}
STEPS = {"type": "steps", "ts": "2026-12-15T10:00:01+00:00", "step": 1}
VERDICT = {"type": "verdict", "ts": "2026-12-15T10:00:02+00:00", "winner": "on-call"}


def test_events_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "match.jsonl"
    for event in (MATCH, STEPS, VERDICT):
        append_event(path, event)

    lines = read_events(path)

    assert len(lines) == 4
    assert lines[0]["type"] == "schema"
    assert lines[0]["version"] == SCHEMA_VERSION
    assert lines[1:] == [MATCH, STEPS, VERDICT]


def test_schema_line_is_written_once(tmp_path: Path) -> None:
    path = tmp_path / "match.jsonl"
    append_event(path, MATCH)
    append_event(path, STEPS)

    lines = read_events(path)

    assert lines[0]["type"] == "schema"
    assert sum(1 for line in lines if line["type"] == "schema") == 1


def test_partial_last_line_is_ignored(tmp_path: Path) -> None:
    path = tmp_path / "match.jsonl"
    append_event(path, MATCH)
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"type": "steps", "ts":')

    lines = read_events(path)

    assert lines[0]["type"] == "schema"
    assert lines[1] == MATCH


def test_append_after_truncated_line_recovers(tmp_path: Path) -> None:
    path = tmp_path / "match.jsonl"
    append_event(path, MATCH)
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"type": "steps", "ts":')

    append_event(path, STEPS)

    lines = read_events(path)

    assert lines[0]["type"] == "schema"
    assert lines[1] == MATCH
    assert lines[2] == STEPS


def test_append_creates_parent(tmp_path: Path) -> None:
    path = tmp_path / "runs" / "m1" / "match.jsonl"
    append_event(path, MATCH)

    lines = read_events(path)

    assert lines[0]["type"] == "schema"
    assert lines[1] == MATCH
