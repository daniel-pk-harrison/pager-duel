import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { loadMatch } from "./data";
import { healthSummary } from "./selectors";
import { inventoryOf, markersOf, matchInfo, outcomeOf, timedStepsForSide, verdictOf } from "./timeline";
import { ServiceMap } from "./ServiceMap";
import { Timeline } from "./Timeline";
import type { MatchFile, Outcome, Step } from "./types";

/** One model call as a collapsible entry. The cache counts appear only in the hosted
 * models' recordings; everywhere else they read as an em dash. While the timeline is
 * scrubbed, a step whose batch arrived at or before the scrubbed marker's ts is marked
 * `selected`; with no scrub, no step is. */
function StepEntry({ step, selected }: { step: Step; selected: boolean }) {
  return (
    <details className={selected ? "step selected" : "step"}>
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
  // The timeline scrubber's marker index; null shows the final state.
  const [scrub, setScrub] = useState<number | null>(null);

  useEffect(() => {
    let current = true;
    setMatch(undefined);
    setScrub(null);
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
  const markers = markersOf(events);
  // While scrubbed, everything in the center column and the step highlight reads the
  // recording at the scrubbed marker's ts; with no scrub, at the end of it.
  const uptoTs = scrub !== null && markers[scrub] !== undefined ? markers[scrub].ts : undefined;
  const health = healthSummary(events, uptoTs);
  const selected = (ts: string) => uptoTs !== undefined && ts <= uptoTs;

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
          {timedStepsForSide(events, "breaker").map(({ ts, step }, position) => (
            <StepEntry key={position} step={step} selected={selected(ts)} />
          ))}
        </section>
        <section className="column map-column">
          <h2>Service map</h2>
          {health === null ? (
            <p className="empty">Customer health: unknown.</p>
          ) : (
            <p className={`health ${health.passed ? "ok" : "failing"}`}>
              {health.passed ? "Customers healthy" : "Customers failing"}
            </p>
          )}
          <ServiceMap events={events} inventory={inventoryOf(events)} uptoTs={uptoTs} />
        </section>
        <section className="column oncall-column">
          <h2>On-call</h2>
          {timedStepsForSide(events, "oncall").map(({ ts, step }, position) => (
            <StepEntry key={position} step={step} selected={selected(ts)} />
          ))}
        </section>
      </div>
      <Timeline markers={markers} value={scrub} onChange={setScrub} />
    </div>
  );
}
