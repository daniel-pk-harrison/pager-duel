import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { loadIndex } from "./data";
import type { IndexFile, Outcome } from "./types";

const OUTCOME_LABELS: Record<Outcome, string> = {
  won: "Won",
  lost: "Lost",
  refused: "Refused",
  abandoned: "Abandoned",
};

export function formatOutcome(outcome: Outcome): string {
  return OUTCOME_LABELS[outcome];
}

export function MatchList() {
  // undefined: the fetch has not answered yet — render nothing rather than claim the
  // empty state before we know it. null: answered, and the export is missing or empty.
  const [index, setIndex] = useState<IndexFile | null | undefined>(undefined);

  // The export is static files fetched once per visit; there is no server to subscribe to.
  useEffect(() => {
    let current = true;
    loadIndex().then((loaded) => {
      if (current) setIndex(loaded);
    });
    return () => {
      current = false;
    };
  }, []);

  if (index === undefined) {
    return null;
  }

  if (index === null || index.matches.length === 0) {
    return (
      <p className="empty">No matches exported yet — run pager-duel site export</p>
    );
  }

  return (
    <table className="match-list">
      <thead>
        <tr>
          <th>Date</th>
          <th>Break</th>
          <th>Breaker</th>
          <th>On-call</th>
          <th>Outcome</th>
          <th>Steps</th>
        </tr>
      </thead>
      <tbody>
        {index.matches.map((match) => (
          <tr key={match.id}>
            <td>
              <Link to={`/match/${match.id}`}>{match.ts}</Link>
            </td>
            <td>{match.break}</td>
            <td>{match.breaker_model}</td>
            <td>{match.oncall_model}</td>
            <td>
              <span className={`outcome ${match.outcome}`}>{formatOutcome(match.outcome)}</span>
            </td>
            <td>{match.steps}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
