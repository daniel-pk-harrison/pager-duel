"""The site export: the committed recordings, turned into the static JSON the website reads."""

import json
from pathlib import Path

from pager_duel import site


def test_export_writes_index_results_and_match_files(tmp_path: Path) -> None:
    written = site.export(Path("recordings"), tmp_path / "data")
    names = [p.relative_to(tmp_path / "data").as_posix() for p in written]
    assert "index.json" in names
    assert "results.json" in names
    assert "matches/20261217T112039Z-real-proxy-wrong-port.json" in names
    # eleven match files as of 2026-12-17; the probe recording has no match event
    # and must not produce one:
    assert len(list((tmp_path / "data" / "matches").glob("*.json"))) == 11


def test_the_index_carries_every_match_newest_first(tmp_path: Path) -> None:
    site.export(Path("recordings"), tmp_path / "data")
    index = json.loads((tmp_path / "data" / "index.json").read_text())
    ids = [m["id"] for m in index["matches"]]
    # eleven matches as of 2026-12-17; the probe has no match event and is skipped.
    # Outcome counts are deliberately not asserted: they change as matches are
    # added. Task 1's synthetic tests pin the exact classification counts.
    assert len(ids) == 11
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


def test_a_match_file_round_trips_its_events(tmp_path: Path) -> None:
    site.export(Path("recordings"), tmp_path / "data")
    match_file = json.loads((tmp_path / "data" / "matches" / "20261217T112039Z-real-proxy-wrong-port.json").read_text())
    types = [e["type"] for e in match_file["events"]]
    assert types[0] == "schema"
    assert "verdict" in types


def test_export_is_deterministic(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    site.export(Path("recordings"), a)
    site.export(Path("recordings"), b)
    for rel in ("index.json", "results.json"):
        assert (a / rel).read_bytes() == (b / rel).read_bytes()
