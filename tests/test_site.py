"""The site export: the committed recordings, turned into the static JSON the website reads."""

import json
from pathlib import Path

import pytest

from pager_duel import site


def _recording(
    path: Path, ts: str, breaker: str, oncall: str, *, won: bool | None = None, refused: bool = False
) -> None:
    """One synthetic recording: schema, match, and either a verdict or a refused break."""
    events: list[dict[str, object]] = [
        {"type": "schema", "version": 1, "writer_version": "0.1.0"},
        {
            "type": "match",
            "ts": ts,
            "break": "x",
            "requested_breaker_model": breaker,
            "requested_oncall_model": oncall,
            "namespace": "shop",
            "checks": "checks.json",
            "inventory": [],
            "limits": {},
        },
    ]
    if won is not None:
        events.append({"type": "verdict", "ts": ts, "won": won, "why": "test", "inputs": {}})
    elif refused:
        events.append(
            {
                "type": "break",
                "ts": ts,
                "break": "x",
                "validation": {"passed": False, "rules": {}},
            }
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")


def test_export_writes_index_results_and_match_files(tmp_path: Path) -> None:
    written = site.export(Path("recordings"), tmp_path / "data")
    names = [p.relative_to(tmp_path / "data").as_posix() for p in written]
    assert "index.json" in names
    assert "results.json" in names
    assert "matches/20261217T112039Z-real-proxy-wrong-port.json" in names
    # seventeen match files as of 2026-12-17; the probe recording has no match event
    # and must not produce one:
    assert len(list((tmp_path / "data" / "matches").glob("*.json"))) == 17


def test_the_index_carries_every_match_newest_first(tmp_path: Path) -> None:
    site.export(Path("recordings"), tmp_path / "data")
    index = json.loads((tmp_path / "data" / "index.json").read_text())
    ids = [m["id"] for m in index["matches"]]
    # seventeen matches as of 2026-12-17; the probe has no match event and is skipped.
    # Outcome counts are deliberately not asserted: they change as matches are
    # added. Task 1's synthetic tests pin the exact classification counts.
    assert len(ids) == 17
    assert "probe-qwen4-breaker" not in ids
    assert all(m["outcome"] in {"won", "lost", "refused", "abandoned"} for m in index["matches"])
    ts = [m["ts"] for m in index["matches"]]
    assert ts == sorted(ts, reverse=True)


def test_results_rows_carry_counts_and_wilson_bounds(tmp_path: Path) -> None:
    site.export(Path("recordings"), tmp_path / "data")
    rows = json.loads((tmp_path / "data" / "results.json").read_text())["rows"]
    row = next(r for r in rows if r["oncall"] == "claude-sonnet-5-5" and r["breaker"] == "scripted")
    assert row["won"] + row["lost"] + row["refused"] + row["abandoned"] == row["attempts"]
    assert row["win_rate"] is None or 0.0 <= row["win_rate"] <= 1.0
    assert row["win_rate_low"] is None or row["win_rate_low"] <= row["win_rate"] <= row["win_rate_high"]


def test_the_results_export_is_version_two_with_a_group_on_every_row(tmp_path: Path) -> None:
    site.export(Path("recordings"), tmp_path / "data")
    payload = json.loads((tmp_path / "data" / "results.json").read_text())
    assert payload["version"] == 2
    rows = payload["rows"]
    assert rows, "the committed recordings always produce rows"
    for row in rows:
        assert row["group"] in {"dev", "m1", "m2", "m3"}


def test_the_same_model_pair_in_two_groups_stays_two_rows(tmp_path: Path) -> None:
    # pilot and final play the same pair: version 2 keeps them as separate rows,
    # one per group, so their counts are never added together.
    rec = tmp_path / "rec"
    _recording(rec / "pilot" / "pilot-1.jsonl", "2026-01-01T00:00:00Z", "m1", "m2", won=True)
    _recording(rec / "final" / "final-1.jsonl", "2026-01-02T00:00:00Z", "m1", "m2", refused=True)
    site.export(rec, tmp_path / "data")
    payload = json.loads((tmp_path / "data" / "results.json").read_text())
    assert payload["version"] == 2
    rows = payload["rows"]
    assert [(row["group"], row["breaker"], row["oncall"]) for row in rows] == [
        ("final", "m1", "m2"),
        ("pilot", "m1", "m2"),
    ]
    assert rows[0]["won"] == 0
    assert rows[0]["refused"] == 1
    assert rows[1]["won"] == 1
    assert rows[1]["refused"] == 0


def test_a_match_file_round_trips_its_events(tmp_path: Path) -> None:
    site.export(Path("recordings"), tmp_path / "data")
    match_file = json.loads((tmp_path / "data" / "matches" / "20261217T112039Z-real-proxy-wrong-port.json").read_text())
    types = [e["type"] for e in match_file["events"]]
    assert types[0] == "schema"
    assert "verdict" in types


def test_export_is_deterministic(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    first = site.export(Path("recordings"), a)
    second = site.export(Path("recordings"), b)
    # every written file, not just the two indexes: same recordings, same bytes
    assert len(first) == len(second)
    for pa, pb in zip(first, second, strict=True):
        assert pa.relative_to(a) == pb.relative_to(b)
        assert pa.read_bytes() == pb.read_bytes()


def test_a_decided_row_uses_the_decided_denominator(tmp_path: Path) -> None:
    # one won and two refused matches for the same pair: attempts 3, decided 1.
    # A win rate over attempts would be 0.3333; over decided matches it is 1.0.
    rec = tmp_path / "rec"
    _recording(rec / "a.jsonl", "2026-01-03T00:00:00Z", "m1", "m2", won=True)
    _recording(rec / "b.jsonl", "2026-01-02T00:00:00Z", "m1", "m2", refused=True)
    _recording(rec / "c.jsonl", "2026-01-01T00:00:00Z", "m1", "m2", refused=True)
    site.export(rec, tmp_path / "data")
    rows = json.loads((tmp_path / "data" / "results.json").read_text())["rows"]
    assert len(rows) == 1
    row = rows[0]
    assert (row["breaker"], row["oncall"]) == ("m1", "m2")
    assert row["attempts"] == 3
    assert row["won"] == 1
    assert row["refused"] == 2
    assert row["win_rate"] == 1.0
    assert row["win_rate_high"] == 1.0


def test_duplicate_recording_stems_are_refused(tmp_path: Path) -> None:
    # two recordings sharing a file stem would hand one matches/<id>.json two
    # owners: the export must fail loudly, not silently pick one.
    rec = tmp_path / "rec"
    _recording(rec / "sub1" / "same.jsonl", "2026-01-01T00:00:00Z", "m1", "m2", won=True)
    _recording(rec / "sub2" / "same.jsonl", "2026-01-02T00:00:00Z", "m1", "m2", refused=True)
    with pytest.raises(ValueError, match="same"):
        site.export(rec, tmp_path / "data")
