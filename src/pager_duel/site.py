"""The website's static data: the committed recordings exported as JSON files.

The site is static files only — no server, no model, no graphics card — so everything
it shows must exist here as JSON before it builds. `recordings/` is only ever read;
the export writes solely under its output directory, and the same recordings always
produce the same bytes.
"""

import json
from pathlib import Path
from typing import Any

from pager_duel import results
from pager_duel.recording import read_events


def _write_json(path: Path, payload: object) -> None:
    """One JSON file: indented, with a trailing newline, so exports diff cleanly."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def export(recordings_dir: Path, out_dir: Path) -> list[Path]:
    """Every committed recording, as the static JSON the site reads: `index.json` (the match
    list, newest first), `results.json` (version 2: the grid rows with their group, the on-call
    win rate and its 95% Wilson bounds), and one `matches/<id>.json` per recording with its events
    in file order.
    Returns every written path, sorted."""
    summaries = results.summarize_recordings(recordings_dir)
    # Two recordings sharing a file stem would hand one matches/<id>.json two owners;
    # fail loudly instead of silently picking one.
    paths: dict[str, Path] = {}
    for path in sorted(recordings_dir.rglob("*.jsonl")):
        if path.stem in paths:
            raise ValueError(
                f"Two recordings share the file stem {path.stem!r} ({paths[path.stem]} and {path}); "
                "they would hand one match file two owners. Rename one."
            )
        paths[path.stem] = path
    written: list[Path] = []

    index = {
        "version": 1,
        "matches": [
            {
                "id": summary.id,
                "ts": summary.ts,
                "break": summary.break_name,
                "breaker_model": summary.breaker_model,
                "oncall_model": summary.oncall_model,
                "outcome": summary.outcome,
                "steps": summary.steps,
            }
            for summary in summaries
        ],
    }
    index_path = out_dir / "index.json"
    _write_json(index_path, index)
    written.append(index_path)

    rows: list[dict[str, Any]] = []
    for (group, breaker, oncall), counts in sorted(results.grid(summaries).items()):
        decided = counts["won"] + counts["lost"]
        if decided:
            low, high = results.wilson(counts["won"], decided)
            rows.append(
                {
                    "group": group,
                    "breaker": breaker,
                    "oncall": oncall,
                    **counts,
                    "win_rate": round(counts["won"] / decided, 4),
                    "win_rate_low": round(low, 4),
                    "win_rate_high": round(high, 4),
                }
            )
        else:
            rows.append(
                {
                    "group": group,
                    "breaker": breaker,
                    "oncall": oncall,
                    **counts,
                    "win_rate": None,
                    "win_rate_low": None,
                    "win_rate_high": None,
                }
            )
    # Version 2 carries the group on every row; the site refuses to render a file that
    # is not version 2 rather than guessing at groups.
    results_path = out_dir / "results.json"
    _write_json(results_path, {"version": 2, "rows": rows})
    written.append(results_path)

    for summary in summaries:
        match_path = out_dir / "matches" / f"{summary.id}.json"
        _write_json(match_path, {"id": summary.id, "events": read_events(paths[summary.id])})
        written.append(match_path)

    return sorted(written)
