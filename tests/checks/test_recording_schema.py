"""The gate scans every recording in a tree and every milestone's Recording: line."""

import json
import runpy
from pathlib import Path
from typing import Any

import pytest

from pager_duel.referee import WIN_WHY

GATE = runpy.run_path(str(Path(__file__).resolve().parents[2] / "gates/checks/recording_schema.py"))

SCHEMA: dict[str, Any] = {"type": "schema", "version": 1, "writer_version": "0.0.0-test"}
STEPS: dict[str, Any] = {"type": "steps", "side": "breaker", "stopped_by": "done", "steps": []}
WON: dict[str, Any] = {
    "type": "verdict",
    "inputs": {"repeat": False, "hold": True, "restart_ok": True, "regressions": []},
    "won": True,
    "why": WIN_WHY,
}


def _write(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _jsonl(*events: dict[str, Any]) -> str:
    return "".join(json.dumps(event, sort_keys=True) + "\n" for event in events)


def test_an_empty_tree_passes(tmp_path: Path) -> None:
    """No recordings and no milestone docs yet is not a failure."""
    assert GATE["main"](tmp_path) == 0


def test_good_recordings_and_milestone_pass(tmp_path: Path) -> None:
    _write(tmp_path, "recordings/one.jsonl", _jsonl(SCHEMA, STEPS, WON))
    _write(tmp_path, "recordings/two.json", json.dumps([SCHEMA, WON]))
    _write(tmp_path, "docs/milestones/1.md", "# Milestone 1\n\nRecording: recordings/one.jsonl\n")
    assert GATE["main"](tmp_path) == 0


def test_a_bad_schema_line_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(tmp_path, "recordings/bad.jsonl", _jsonl(STEPS, WON))
    assert GATE["main"](tmp_path) == 1
    assert "recordings/bad.jsonl" in capsys.readouterr().err


def test_a_versionless_schema_event_fails(tmp_path: Path) -> None:
    _write(tmp_path, "recordings/bad.jsonl", _jsonl({"type": "schema"}, WON))
    assert GATE["main"](tmp_path) == 1


def test_an_empty_recording_fails(tmp_path: Path) -> None:
    _write(tmp_path, "recordings/empty.jsonl", "")
    assert GATE["main"](tmp_path) == 1


def test_a_json_array_recording_is_scanned_like_a_jsonl(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A .json recording must be a JSON array of events starting with the schema event."""
    _write(tmp_path, "recordings/bad.json", json.dumps([STEPS, WON]))
    assert GATE["main"](tmp_path) == 1
    assert "recordings/bad.json" in capsys.readouterr().err
    _write(tmp_path, "recordings/bad.json", json.dumps(SCHEMA))
    assert GATE["main"](tmp_path) == 1


def test_an_unparseable_line_fails(tmp_path: Path) -> None:
    """A line read_events would silently skip is still a broken recording."""
    _write(tmp_path, "recordings/bad.jsonl", _jsonl(SCHEMA, WON) + '{"type": "verdict", "inputs": \n')
    assert GATE["main"](tmp_path) == 1


def test_an_unknown_event_type_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(tmp_path, "recordings/bad.jsonl", _jsonl(SCHEMA, {"type": "exploded"}, WON))
    assert GATE["main"](tmp_path) == 1
    assert "exploded" in capsys.readouterr().err


def test_a_mismatched_verdict_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The recorded decision must be the one its own inputs recompute to."""
    lied = {**WON, "inputs": {**WON["inputs"], "hold": False}}
    _write(tmp_path, "recordings/bad.jsonl", _jsonl(SCHEMA, lied))
    assert GATE["main"](tmp_path) == 1
    assert "recordings/bad.jsonl" in capsys.readouterr().err


def test_a_verdict_that_cannot_recompute_fails_with_a_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A verdict event missing its inputs is a located message, never a traceback."""
    _write(tmp_path, "recordings/bad.jsonl", _jsonl(SCHEMA, {"type": "verdict", "won": True, "why": WIN_WHY}))
    assert GATE["main"](tmp_path) == 1
    err = capsys.readouterr().err
    assert "recordings/bad.jsonl" in err
    assert "Traceback" not in err


def test_a_malformed_diff_entry_is_a_located_message(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A break diff entry missing its name is reported with its place, never a KeyError traceback."""
    broke: dict[str, Any] = {
        "type": "break",
        "break": "standin-netpol-deny",
        "diff": [{"op": "create", "kind": "NetworkPolicy", "fields": {}}],
    }
    _write(tmp_path, "recordings/bad.jsonl", _jsonl(SCHEMA, broke, WON))
    assert GATE["main"](tmp_path) == 1
    err = capsys.readouterr().err
    assert "recordings/bad.jsonl" in err
    assert "name" in err
    assert "KeyError" not in err
    assert "Traceback" not in err


def test_a_mixed_recording_with_a_verdict_is_a_located_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A .json recording mixing a non-object event with a verdict event is a located message, never a traceback."""
    _write(tmp_path, "recordings/bad.json", json.dumps([SCHEMA, [], WON]))
    assert GATE["main"](tmp_path) == 1
    err = capsys.readouterr().err
    assert "recordings/bad.json" in err
    assert "Traceback" not in err


def test_an_unreadable_recording_is_a_located_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A recording whose file cannot be read is reported with its place, not an uncaught OSError."""
    path = _write(tmp_path, "recordings/blocked.jsonl", _jsonl(SCHEMA, WON))
    original = Path.read_text

    def fail_for_this_file(
        self: Path, encoding: str | None = None, errors: str | None = None, newline: str | None = None
    ) -> str:
        if self == path:
            raise PermissionError(13, "Permission denied")
        return original(self, encoding, errors, newline)

    monkeypatch.setattr(Path, "read_text", fail_for_this_file)
    assert GATE["main"](tmp_path) == 1
    err = capsys.readouterr().err
    assert "recordings/blocked.jsonl" in err
    assert "Traceback" not in err


def test_an_unparseable_json_recording_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A .json recording whose text does not parse is refused with a clear located message."""
    _write(tmp_path, "recordings/bad.json", '[{"type": "schema", ')
    assert GATE["main"](tmp_path) == 1
    err = capsys.readouterr().err
    assert "recordings/bad.json" in err
    assert "does not parse" in err
    assert "Traceback" not in err


def test_an_empty_json_array_recording_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """An empty .json array is refused the way an empty .jsonl is."""
    _write(tmp_path, "recordings/empty.json", "[]")
    assert GATE["main"](tmp_path) == 1
    assert "recordings/empty.json" in capsys.readouterr().err


def test_a_milestone_pointing_at_a_verdict_less_recording_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path, "recordings/probe.jsonl", _jsonl(SCHEMA, STEPS))
    _write(tmp_path, "docs/milestones/1.md", "Recording: recordings/probe.jsonl\n")
    assert GATE["main"](tmp_path) == 1
    assert "recordings/probe.jsonl" in capsys.readouterr().err


def test_a_milestone_pointing_at_nothing_fails(tmp_path: Path) -> None:
    _write(tmp_path, "docs/milestones/1.md", "Recording: recordings/gone.jsonl\n")
    assert GATE["main"](tmp_path) == 1
