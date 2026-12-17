"""Results summaries over the repo's committed recordings, read-only."""

import json
from pathlib import Path
from typing import Any

import pytest

from pager_duel import results
from pager_duel.recording import read_events

WON = "recordings/m3/20261217T112039Z-real-proxy-wrong-port.jsonl"
REFUSED = "recordings/m3/20261217T123730Z-free.jsonl"


def test_a_won_recording_summarizes_as_won() -> None:
    s = results.summarize_recording(Path(WON), Path("recordings"))
    assert s.id == "20261217T112039Z-real-proxy-wrong-port"
    assert s.group == "m3"
    assert s.outcome == "won"
    assert s.breaker_model == "scripted"
    assert s.oncall_model == "claude-sonnet-5-5"
    assert s.steps > 0


def test_a_refused_recording_summarizes_as_refused() -> None:
    s = results.summarize_recording(Path(REFUSED), Path("recordings"))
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
    assert results.summarize_recording(path, tmp_path).outcome == "abandoned"


def test_a_recording_with_no_match_event_raises_naming_its_path() -> None:
    """The probe recording has no match event: it is not a match, and the error names the file."""
    with pytest.raises(ValueError, match="probe-qwen4-breaker"):
        results.summarize_recording(Path("recordings/probe-qwen4-breaker.jsonl"), Path("recordings"))


def _write_recording(
    path: Path,
    *,
    requested_breaker: str,
    requested_oncall: str,
    breaker_steps: list[str],
    oncall_steps: list[str] | None = None,
    won: bool | None = None,
) -> None:
    """One synthetic match recording: the match event and steps events whose steps name the given models.
    With `won` set, a verdict event decides the match; without it, the match is abandoned."""
    events: list[dict[str, Any]] = [
        {"type": "schema", "version": 1, "writer_version": "0.1.0"},
        {
            "type": "match",
            "ts": "2026-01-01T00:00:00Z",
            "break": "x",
            "requested_breaker_model": requested_breaker,
            "requested_oncall_model": requested_oncall,
            "namespace": "shop",
            "checks": "checks.json",
            "inventory": [],
            "limits": {},
        },
        {
            "type": "steps",
            "ts": "2026-01-01T00:01:00Z",
            "side": "breaker",
            "steps": [{"index": index, "model": model} for index, model in enumerate(breaker_steps)],
        },
    ]
    if oncall_steps is not None:
        events.append(
            {
                "type": "steps",
                "ts": "2026-01-01T00:02:00Z",
                "side": "oncall",
                "steps": [{"index": index, "model": model} for index, model in enumerate(oncall_steps)],
            }
        )
    if won is not None:
        events.append({"type": "verdict", "ts": "2026-01-01T00:03:00Z", "won": won, "why": "test", "inputs": {}})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(e) for e in events) + "\n")


def _grouped_recordings(root: Path) -> Path:
    """A synthetic recordings tree: one match each in `pilot/` and `final/` on the same model
    pair, one match directly in the root on another pair, and one probe-shaped file in the
    root with no match event. Returns the recordings directory."""
    rec = root / "recordings"
    _write_recording(
        rec / "pilot" / "pilot-1.jsonl",
        requested_breaker="b1",
        requested_oncall="o1",
        breaker_steps=["b1"],
        oncall_steps=["o1"],
    )
    _write_recording(
        rec / "final" / "final-1.jsonl",
        requested_breaker="b1",
        requested_oncall="o1",
        breaker_steps=["b1"],
        oncall_steps=["o1"],
        won=True,
    )
    _write_recording(
        rec / "root-1.jsonl",
        requested_breaker="b2",
        requested_oncall="o2",
        breaker_steps=["b2"],
        oncall_steps=["o2"],
    )
    (rec / "probe.jsonl").write_text(json.dumps({"type": "schema", "version": 1, "writer_version": "0.1.0"}) + "\n")
    return rec


def test_a_recording_whose_steps_name_another_model_is_refused(tmp_path: Path) -> None:
    """Issue #87: a match played by a different model than the one requested must not be counted
    under the requested name; the ValueError names the recording, the side and both names."""
    path = tmp_path / "20260101T000000Z-mismatch.jsonl"
    _write_recording(path, requested_breaker="scripted", requested_oncall="qwen4-35b", breaker_steps=["qwen4-35b"])
    with pytest.raises(ValueError, match="refused") as raised:
        results.summarize_recording(path, tmp_path)
    message = str(raised.value)
    assert str(path) in message, "the error names the recording"
    assert "breaker" in message, "the error names the side"
    assert "scripted" in message, "the error names the requested model"
    assert "qwen4-35b" in message, "the error names the model that answered"


def test_the_scripted_side_answering_scripted_passes_the_check(tmp_path: Path) -> None:
    path = tmp_path / "20260101T000000Z-scripted.jsonl"
    _write_recording(
        path,
        requested_breaker="scripted",
        requested_oncall="claude-sonnet-5-5",
        breaker_steps=["scripted"],
        oncall_steps=["claude-sonnet-5-5"],
    )
    summary = results.summarize_recording(path, tmp_path)
    assert summary.breaker_model == "scripted"
    assert summary.oncall_model == "claude-sonnet-5-5"


def test_every_committed_recording_answers_the_model_it_requested() -> None:
    """The identity check over all eighteen committed recordings: the seventeen matches all answer
    with the model their match event requested — the scripted sides answer `scripted` — and the
    probe has no match event and is refused as it always was."""
    paths = sorted(Path("recordings").rglob("*.jsonl"))
    assert len(paths) == 18
    summarized = 0
    for path in paths:
        if not any(event.get("type") == "match" for event in read_events(path)):
            # the probe: not a match, refused the way it always was
            with pytest.raises(ValueError, match="no match event"):
                results.summarize_recording(path, Path("recordings"))
            continue
        results.summarize_recording(path, Path("recordings"))
        summarized += 1
    assert summarized == 17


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
            group="root",
            ts="2026-01-01T00:00:00Z",
            break_name="x",
            breaker_model="m1",
            oncall_model="m2",
            outcome=outcome,
            steps=0,
        )

    cells = results.grid([s("won"), s("lost"), s("refused"), s("abandoned")])
    assert cells[("root", "m1", "m2")] == {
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
    # eighteen committed recordings as of 2026-12-17: seventeen matches and the probe,
    # which has no match event and must be skipped, not crash the walk:
    assert len(out) == 17
    assert len(ids) == len(set(ids))
    assert "m1-first-match" in ids
    assert "probe-qwen4-breaker" not in ids
    assert out == sorted(out, key=lambda s: (s.ts, s.id), reverse=True)


def test_group_of_names_the_immediate_parent_directory(tmp_path: Path) -> None:
    rec = tmp_path / "recordings"
    (rec / "pilot").mkdir(parents=True)
    assert results.group_of(rec / "pilot" / "p1.jsonl", rec) == "pilot"
    assert results.group_of(rec / "p1.jsonl", rec) == "root"


def test_summaries_carry_their_group_and_skip_the_probe(tmp_path: Path) -> None:
    rec = _grouped_recordings(tmp_path)
    summaries = results.summarize_recordings(rec)
    by_id = {s.id: s.group for s in summaries}
    # the probe-shaped root file has no match event and is skipped, as always:
    assert "probe" not in by_id
    assert by_id == {"pilot-1": "pilot", "final-1": "final", "root-1": "root"}


def test_grid_never_puts_two_groups_in_one_cell(tmp_path: Path) -> None:
    """pilot and final play the same model pair: the grid keeps them apart, one cell
    per (group, breaker, on-call), so their counts are never added together."""
    cells = results.grid(results.summarize_recordings(_grouped_recordings(tmp_path)))
    assert all(len(key) == 3 for key in cells)
    assert cells[("pilot", "b1", "o1")]["attempts"] == 1
    assert cells[("final", "b1", "o1")]["attempts"] == 1
    assert cells[("root", "b2", "o2")]["attempts"] == 1


def test_render_tables_prints_one_header_per_group_in_alphabetical_order(tmp_path: Path) -> None:
    out = results.render_tables(results.summarize_recordings(_grouped_recordings(tmp_path)))
    headers = [line for line in out.splitlines() if line.startswith("group: ")]
    assert headers == ["group: final", "group: pilot", "group: root"]
    # the pilot group decided nothing: its rate is "—", never 0% (milestone 4's ruling)
    pilot_block = out.split("group: pilot\n", 1)[1].split("group: root\n", 1)[0]
    assert "—" in pilot_block
    assert "0%" not in pilot_block


def test_render_tables_headers_one_group_per_group_alphabetically() -> None:
    """Groups come out alphabetical whatever order the summaries arrive in, and a group
    with nothing decided never shows a rate."""

    def summary(group: str, id: str) -> results.MatchSummary:
        return results.MatchSummary(
            id=id,
            group=group,
            ts="2026-01-01T00:00:00Z",
            break_name="x",
            breaker_model="m1",
            oncall_model="m2",
            outcome="refused",
            steps=0,
        )

    out = results.render_tables([summary("root", "r"), summary("pilot", "p"), summary("final", "f")])
    headers = [line for line in out.splitlines() if line.startswith("group: ")]
    assert headers == ["group: final", "group: pilot", "group: root"]
    assert "—" in out
    assert "0%" not in out


def test_the_committed_recordings_group_by_their_directory() -> None:
    summaries = results.summarize_recordings(Path("recordings"))
    assert len(summaries) == 17
    # the probe sits directly in recordings/ (the would-be `root` group) and is skipped
    assert {s.group for s in summaries} == {"dev", "m1", "m2", "m3"}
