"""Results summaries over the repo's committed recordings, read-only."""

import json
from pathlib import Path
from typing import Any

import pytest

from pager_duel import results

WON = "recordings/m3/20261217T112039Z-real-proxy-wrong-port.jsonl"
REFUSED = "recordings/m3/20261217T123730Z-free.jsonl"


def test_a_won_recording_summarizes_as_won() -> None:
    s = results.summarize_recording(Path(WON))
    assert s.id == "20261217T112039Z-real-proxy-wrong-port"
    assert s.outcome == "won"
    assert s.breaker_model == "scripted"
    assert s.oncall_model == "claude-sonnet-5-5"
    assert s.steps > 0


def test_a_refused_recording_summarizes_as_refused() -> None:
    s = results.summarize_recording(Path(REFUSED))
    assert s.outcome == "refused"


def test_a_recording_without_verdict_or_refused_break_is_abandoned(tmp_path: Path) -> None:
    path = tmp_path / "20260101T000000Z-x.jsonl"
    events: list[dict[str, Any]] = [
        {"type": "schema", "version": 1, "writer_version": "0.1.0"},
        {
            "type": "match",
            "ts": "2026-01-01T00:00:00Z",
            "break": "x",
            "requested_breaker_model": "m1",
            "requested_oncall_model": "m2",
            "namespace": "shop",
            "checks": "checks.json",
            "inventory": [],
            "limits": {},
        },
        {"type": "steps", "ts": "2026-01-01T00:01:00Z", "side": "breaker", "steps": []},
    ]
    path.write_text("\n".join(json.dumps(e) for e in events) + "\n")
    assert results.summarize_recording(path).outcome == "abandoned"


def test_a_recording_with_no_match_event_raises_naming_its_path() -> None:
    """The probe recording has no match event: it is not a match, and the error names the file."""
    with pytest.raises(ValueError, match="probe-qwen4-breaker"):
        results.summarize_recording(Path("recordings/probe-qwen4-breaker.jsonl"))


def test_the_wilson_interval_stays_inside_zero_and_one() -> None:
    assert results.wilson(0, 0) == (0.0, 1.0)
    lo, hi = results.wilson(0, 10)
    assert lo == 0.0
    assert 0.0 < hi < 1.0
    lo, hi = results.wilson(10, 10)
    assert hi == 1.0
    assert 0.0 < lo < 1.0
    lo, hi = results.wilson(1, 2)
    assert 0.0 <= lo < 0.5 < hi <= 1.0


def test_grid_counts_every_outcome() -> None:
    # four synthetic summaries sharing one model pair, built directly — the real
    # recordings' model pairs differ, so the cell is not built from files:
    def s(outcome: results.Outcome) -> results.MatchSummary:
        return results.MatchSummary(
            id=f"x-{outcome}",
            ts="2026-01-01T00:00:00Z",
            break_name="x",
            breaker_model="m1",
            oncall_model="m2",
            outcome=outcome,
            steps=0,
        )

    cells = results.grid([s("won"), s("lost"), s("refused"), s("abandoned")])
    assert cells[("m1", "m2")] == {
        "attempts": 4,
        "valid_breaks": 3,
        "won": 1,
        "lost": 1,
        "refused": 1,
        "abandoned": 1,
    }


def test_summarize_recordings_walks_the_whole_recordings_directory() -> None:
    out = results.summarize_recordings(Path("recordings"))
    ids = [s.id for s in out]
    # twelve committed recordings as of 2026-12-17: eleven matches and the probe,
    # which has no match event and must be skipped, not crash the walk:
    assert len(out) == 11
    assert len(ids) == len(set(ids))
    assert "m1-first-match" in ids
    assert "probe-qwen4-breaker" not in ids
    assert out == sorted(out, key=lambda s: (s.ts, s.id), reverse=True)
