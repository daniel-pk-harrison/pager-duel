import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { loadMatch } from "./data";
import { matchInfo, outcomeOf, stepsForSide, verdictOf } from "./timeline";
import type { MatchFile, Outcome, Step } from "./types";

/** One model call as a collapsible entry. The cache counts appear only in the hosted
 * models' recordings; everywhere else they read as an em dash. */
function StepEntry({ step }: { step: Step }) {
  return (
    <details className="step">
      <summary>
        {`#${step.index} ${step.model} · ${step.latency_s}s · ${step.tokens.input} in / ${step.tokens.output} out`}
        {` · cache ${step.tokens.cache_read ?? "—"} / ${step.tokens.cache_creation ?? "—"} · ${step.tools.length} tools`}
      </summary>
      <p className="step-text">{step.text ?? "—"}</p>
    </details>
  );
}

/** The verdict banner across the top: won or lost with the referee's why, or the state the
 * match never reached a verdict in. */
function Banner({ outcome, why }: { outcome: Outcome; why: string | null }) {
  if (outcome === "refused") {
    return (
      <p className="banner refused">
        <strong>Break refused before the page</strong>
        {" — the on-call was never paged"}
      </p>
    );
  }
  if (outcome === "abandoned") {
    return (
      <p className="banner abandoned">
        <strong>Abandoned</strong>
        {" — the match was interrupted before a verdict"}
      </p>
    );
  }
  return (
    <p className={`banner ${outcome}`}>
      <strong>{outcome}</strong>
      {why !== null ? <span>{` — ${why}`}</span> : null}
    </p>
  );
}

export function MatchReplay() {
  const { id } = useParams();
  // Same three states as MatchList: undefined is the fetch in flight, null is answered and
  // the file is missing, and a MatchFile is the replay itself.
  const [match, setMatch] = useState<MatchFile | null | undefined>(undefined);

  useEffect(() => {
    let current = true;
    setMatch(undefined);
    loadMatch(id ?? "").then((loaded) => {
      if (current) setMatch(loaded);
    });
    return () => {
      current = false;
    };
  }, [id]);

  if (match === undefined) {
    return null;
  }

  if (match === null) {
    return (
      <div className="missing">
        <p>No such match</p>
        <Link to="/">back to the matches</Link>
      </div>
    );
  }

  const events = match.events;
  const info = matchInfo(events);
  const verdict = verdictOf(events);

  return (
    <div className="replay">
      <Banner outcome={outcomeOf(events)} why={verdict?.why ?? null} />
      {info !== null && (
        <p className="replay-meta">
          {`${info.ts} · ${info.break} · ${info.breaker_model} vs ${info.oncall_model}`}
        </p>
      )}
      <div className="replay-grid">
        <section className="column breaker-column">
          <h2>Breaker</h2>
          {stepsForSide(events, "breaker").map((step, position) => (
            <StepEntry key={position} step={step} />
          ))}
        </section>
        <section className="column map-column">
          <h2>Service map</h2>
          <p className="empty">The map arrives in the next change.</p>
        </section>
        <section className="column oncall-column">
          <h2>On-call</h2>
          {stepsForSide(events, "oncall").map((step, position) => (
            <StepEntry key={position} step={step} />
          ))}
        </section>
      </div>
    </div>
  );
}
