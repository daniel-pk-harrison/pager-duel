"""Results from the committed recordings: match summaries, the model grid, and Wilson intervals.

Read-only over `recordings/`: the tables the CLI prints and the site's results page renders.
Every percentage carries its counts, and refusals and abandoned matches are shown, never hidden.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

from pager_duel.recording import Event, read_events

Outcome = Literal["won", "lost", "refused", "abandoned"]


@dataclass(frozen=True, slots=True)
class MatchSummary:
    """One match recording, summarized: what was played, how it ended, and how long it took."""

    id: str
    """The recording file's stem."""

    group: str
    """The immediate parent directory name under the recordings directory; `root` for a
    file directly inside it."""

    ts: str
    break_name: str
    breaker_model: str
    oncall_model: str
    outcome: Outcome
    steps: int
    """The total steps across all `steps` events, both sides."""


def _classify(events: Sequence[Event]) -> Outcome:
    """The match's outcome, in the plan's exact order: the verdict decides won or lost; else a
    refused break — validation failed — means the on-call was never paged; else the match was
    interrupted before any verdict, and it is abandoned."""
    verdict = next((event for event in events if event.get("type") == "verdict"), None)
    if verdict is not None:
        return "won" if verdict.get("won") else "lost"
    refused = any(
        event.get("type") == "break"
        and isinstance(event.get("validation"), dict)
        and event["validation"].get("passed") is False
        for event in events
    )
    return "refused" if refused else "abandoned"


def _refuse_mismatched_models(path: Path, match_event: Event, events: Sequence[Event]) -> None:
    """Every step must name the model its side requested (issue #87): a recording whose steps name
    a different model was played by that other model, and must not be counted under the requested
    one. The scripted side's requested name is `scripted` and its steps answer as `scripted`, so
    the plain equality covers it."""
    requested = {
        "breaker": str(match_event.get("requested_breaker_model", "")),
        "oncall": str(match_event.get("requested_oncall_model", "")),
    }
    for event in events:
        if event.get("type") != "steps":
            continue
        side = str(event.get("side", ""))
        wanted = requested.get(side, "")
        if not wanted:
            continue
        for step in cast("list[dict[str, Any]]", event.get("steps") or []):
            answered: object = step.get("model")
            if answered != wanted:
                raise ValueError(
                    f"{path}: the {side} side's steps name {answered!r}, but the match requested "
                    f"{wanted!r}: the recording holds a model that did not play the match and is refused"
                )


def group_of(recording: Path, recordings_dir: Path) -> str:
    """The recording's group: the name of its immediate parent directory under
    `recordings_dir`; a file directly inside the directory gets `root`."""
    parent = recording.parent
    return parent.name if parent != recordings_dir else "root"


def summarize_recording(path: Path, recordings_dir: Path) -> MatchSummary:
    """One recording as a MatchSummary. A file with no `match` event is not a match — the probe
    recording proves it — and raises a ValueError naming the path; `summarize_recordings` skips it.
    A recording whose steps name a model other than the one requested for that side is refused the
    same way: the error names the path, the side and both names."""
    events = read_events(path)
    match_event = next((event for event in events if event.get("type") == "match"), None)
    if match_event is None:
        raise ValueError(f"{path} has no match event; it is not a match recording")
    _refuse_mismatched_models(path, match_event, events)
    steps = sum(len(event.get("steps") or []) for event in events if event.get("type") == "steps")
    return MatchSummary(
        id=path.stem,
        group=group_of(path, recordings_dir),
        ts=str(match_event.get("ts", "")),
        break_name=str(match_event.get("break", "")),
        breaker_model=str(match_event.get("requested_breaker_model", "")),
        oncall_model=str(match_event.get("requested_oncall_model", "")),
        outcome=_classify(events),
        steps=steps,
    )


def summarize_recordings(recordings_dir: Path) -> list[MatchSummary]:
    """Every `*.jsonl` under the directory, recursive, newest first; files with no `match` event
    are skipped, so the probe never appears in a table or an export."""
    summaries: list[MatchSummary] = []
    for path in sorted(recordings_dir.rglob("*.jsonl")):
        if not any(event.get("type") == "match" for event in read_events(path)):
            continue
        summaries.append(summarize_recording(path, recordings_dir))
    return sorted(summaries, key=lambda summary: (summary.ts, summary.id), reverse=True)


def grid(summaries: Sequence[MatchSummary]) -> dict[tuple[str, str, str], dict[str, int]]:
    """The model grid: one cell per (group, breaker, on-call) pair — groups never share a cell,
    so counts from two groups are never added together. `valid_breaks` counts every
    non-refused summary — a refused break is the only way a match ends without facing the page.
    `won`/`lost` are the on-call's numbers: the referee decides the on-call's win or loss."""
    cells: dict[tuple[str, str, str], dict[str, int]] = {}
    for summary in summaries:
        counts = cells.setdefault(
            (summary.group, summary.breaker_model, summary.oncall_model),
            {"attempts": 0, "valid_breaks": 0, "won": 0, "lost": 0, "refused": 0, "abandoned": 0},
        )
        counts["attempts"] += 1
        if summary.outcome != "refused":
            counts["valid_breaks"] += 1
        counts[summary.outcome] += 1
    return cells


def wilson(wins: int, total: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """The Wilson score interval for `wins` out of `total`; (0.0, 1.0) when there is nothing."""
    if total == 0:
        return (0.0, 1.0)
    p = wins / total
    d = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / d
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / d
    # The endpoints are exact in mathematics — zero wins sit at 0.0, all wins at 1.0 — but the
    # arithmetic above lands within one ulp of them (all wins gives 0.9999999999999999 here),
    # and the endpoint tests pin the exact values, so a bound inside float error of an edge
    # snaps to it. The clamp to [0, 1] still holds for every other input.
    lo = max(0.0, centre - half)
    hi = min(1.0, centre + half)
    return (0.0 if lo < 1e-12 else lo, 1.0 if hi > 1 - 1e-12 else hi)


def _table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """A plain-text table, columns padded to their widest cell."""
    widths = [len(header) for header in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))

    def render(cells: Sequence[str]) -> str:
        return "  ".join(cell.ljust(widths[index]) for index, cell in enumerate(cells)).rstrip()

    return "\n".join([render(headers), *(render(row) for row in rows)])


def _group_tables(summaries: Sequence[MatchSummary]) -> str:
    """One group's matches table, then its grid with the on-call win rate over decided matches
    only, with its 95% Wilson bounds; a pair with nothing decided shows `—`, not 0%."""
    match_rows = [
        [s.id, s.ts, s.break_name, s.breaker_model, s.oncall_model, s.outcome, str(s.steps)] for s in summaries
    ]
    grid_rows: list[list[str]] = []
    for (_group, breaker, oncall), counts in sorted(grid(summaries).items()):
        decided = counts["won"] + counts["lost"]
        if decided:
            low, high = wilson(counts["won"], decided)
            rate = f"{counts['won']}/{decided} ({counts['won'] / decided:.0%}) [{low:.0%}, {high:.0%}]"
        else:
            rate = "—"
        grid_rows.append(
            [
                breaker,
                oncall,
                str(counts["attempts"]),
                str(counts["valid_breaks"]),
                str(counts["won"]),
                str(counts["lost"]),
                str(counts["refused"]),
                str(counts["abandoned"]),
                rate,
            ]
        )
    return (
        "matches\n\n"
        + _table(["id", "ts", "break", "breaker", "on-call", "outcome", "steps"], match_rows)
        + "\n\ngrid\n\n"
        + _table(
            [
                "breaker",
                "on-call",
                "attempts",
                "valid breaks",
                "won",
                "lost",
                "refused",
                "abandoned",
                "on-call win rate",
            ],
            grid_rows,
        )
    )


def render_tables(summaries: Sequence[MatchSummary]) -> str:
    """The CLI's stdout: one table pair per group — matches, then grid — each preceded by a
    `group: <name>` header line, groups in alphabetical order, so pilot and final never
    share a table."""
    groups: dict[str, list[MatchSummary]] = {}
    for summary in summaries:
        groups.setdefault(summary.group, []).append(summary)
    blocks = [f"group: {group}\n\n" + _group_tables(groups[group]) for group in sorted(groups)]
    return "\n\n".join(blocks) + "\n" if blocks else ""
