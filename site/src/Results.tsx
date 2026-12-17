import { useEffect, useState } from "react";
import { loadResults } from "./data";
import { formatRate } from "./format";
import type { ResultsFile, ResultsRow } from "./types";

export function Results() {
  // undefined: the fetch has not answered yet — render nothing rather than claim the
  // empty state before we know it. null: answered, and the export is missing or empty.
  const [results, setResults] = useState<ResultsFile | null | undefined>(undefined);

  // The export is static files fetched once per visit; there is no server to subscribe to.
  useEffect(() => {
    let current = true;
    loadResults().then((loaded) => {
      if (current) setResults(loaded);
    });
    return () => {
      current = false;
    };
  }, []);

  if (results === undefined) {
    return null;
  }

  if (results === null || results.rows.length === 0) {
    return (
      <p className="empty">No matches exported yet — run pager-duel site export</p>
    );
  }

  // A version-1 file has no group on its rows: rendering them as one table would merge
  // pilot and final counts. Refuse instead, and name the command that fixes it.
  if (results.version !== 2) {
    return (
      <p className="empty">
        The results export is out of date — run pager-duel site export
      </p>
    );
  }

  const byGroup = new Map<string, ResultsRow[]>();
  for (const row of results.rows) {
    const rows = byGroup.get(row.group);
    if (rows) {
      rows.push(row);
    } else {
      byGroup.set(row.group, [row]);
    }
  }
  const groups = [...byGroup.keys()].sort();

  return (
    <div className="results">
      {groups.map((group) => (
        <section key={group}>
          <h2>{group}</h2>
          <table className="results-table">
            <thead>
              <tr>
                <th>Breaker</th>
                <th>On-call</th>
                <th>Attempts</th>
                <th>Valid breaks</th>
                <th>Won</th>
                <th>Lost</th>
                <th>Refused</th>
                <th>Abandoned</th>
                {/* The verdict's `won` is the on-call's result, so the rate column says so. */}
                <th>On-call win rate (95% CI)</th>
              </tr>
            </thead>
            <tbody>
              {byGroup.get(group)!.map((row) => (
                <tr key={`${row.breaker}/${row.oncall}`}>
                  <td>{row.breaker}</td>
                  <td>{row.oncall}</td>
                  <td>{row.attempts}</td>
                  <td>{row.valid_breaks}</td>
                  <td>{row.won}</td>
                  <td>{row.lost}</td>
                  <td>{row.refused}</td>
                  <td>{row.abandoned}</td>
                  <td>{formatRate(row)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}
      <p className="footnote">
        Losses, refusals and abandoned matches are shown, not hidden. Win rates use 95%
        Wilson intervals over decided matches only.
      </p>
    </div>
  );
}
