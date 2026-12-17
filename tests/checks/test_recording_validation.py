"""The gate refuses a break event that carries no validation verdict (issue #49)."""

import json
import runpy
from pathlib import Path
from typing import Any

import pytest

GATE = runpy.run_path(str(Path(__file__).resolve().parents[2] / "gates/checks/recording_validation.py"))

SCHEMA: dict[str, Any] = {"type": "schema", "version": 1, "writer_version": "0.0.0-test"}
BREAK: dict[str, Any] = {
    "type": "break",
    "break": "standin-netpol-deny",
    "diff": [{"op": "create", "kind": "NetworkPolicy", "name": "deny-all", "fields": {}}],
    "validation": {"passed": True, "rules": {"checks_fail": True, "no_self_heal": True}},
}


def _write(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _jsonl(*events: dict[str, Any]) -> str:
    return "".join(json.dumps(event, sort_keys=True) + "\n" for event in events)


def test_an_empty_tree_passes(tmp_path: Path) -> None:
    """No recordings yet is not a failure."""
    assert GATE["main"](tmp_path) == 0


def test_a_break_with_a_validation_verdict_passes(tmp_path: Path) -> None:
    _write(tmp_path, "recordings/broke.jsonl", _jsonl(SCHEMA, BREAK))
    assert GATE["main"](tmp_path) == 0


def test_a_recording_without_break_events_passes(tmp_path: Path) -> None:
    _write(tmp_path, "recordings/calm.jsonl", _jsonl(SCHEMA, {"type": "steps", "side": "breaker"}))
    assert GATE["main"](tmp_path) == 0


def test_a_break_without_a_validation_verdict_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The gap this gate guards: seen_fingerprints skips a verdict-less break silently, so it
    would never count toward the repeat rule."""
    broke = {key: value for key, value in BREAK.items() if key != "validation"}
    _write(tmp_path, "recordings/broke.jsonl", _jsonl(SCHEMA, broke))
    assert GATE["main"](tmp_path) == 1
    err = capsys.readouterr().err
    assert "recordings/broke.jsonl" in err
    assert "validation" in err
    assert "Traceback" not in err


def test_a_break_with_a_non_boolean_passed_fails(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "recordings/broke.jsonl",
        _jsonl(SCHEMA, {**BREAK, "validation": {"passed": "yes", "rules": {"checks_fail": True}}}),
    )
    assert GATE["main"](tmp_path) == 1


def test_a_break_with_malformed_rules_fails(tmp_path: Path) -> None:
    """The rules verdict must be an object of booleans: missing, not an object, or holding a
    non-boolean value all fail."""
    for validation in (
        {"passed": True},
        {"passed": True, "rules": "checks_fail"},
        {"passed": True, "rules": {"checks_fail": "yes"}},
    ):
        _write(tmp_path, "recordings/broke.jsonl", _jsonl(SCHEMA, {**BREAK, "validation": validation}))
        assert GATE["main"](tmp_path) == 1


def test_a_json_array_recording_is_scanned_too(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    broke = {key: value for key, value in BREAK.items() if key != "validation"}
    _write(tmp_path, "recordings/broke.json", json.dumps([SCHEMA, broke]))
    assert GATE["main"](tmp_path) == 1
    assert "recordings/broke.json" in capsys.readouterr().err


def test_a_file_this_gate_cannot_parse_is_left_to_the_schema_gate(tmp_path: Path) -> None:
    """A recording that does not parse is the recording_schema gate's problem; this gate stays
    on the break events it can see and does not crash on the rest."""
    _write(tmp_path, "recordings/bad.json", '[{"type": "schema", ')
    _write(tmp_path, "recordings/bad2.jsonl", _jsonl(SCHEMA) + '{"type": "break", \n')
    assert GATE["main"](tmp_path) == 0
