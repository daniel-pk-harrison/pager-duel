// Pure functions over a recording's event array, in file order. The replay page reads
// these; the marker model at the bottom backs the timeline scrubber.

import type {
  BreakEvent,
  MatchEvent,
  Outcome,
  RecordingEvent,
  Step,
  VerdictEvent,
} from "./types";

/** The match header, as `pager-duel results` summarizes it. Null means the events hold no
 * match event — the probe recording — and there is nothing to replay. */
export type MatchInfo = {
  ts: string;
  break: string;
  breaker_model: string;
  oncall_model: string;
};

export function matchInfo(events: RecordingEvent[]): MatchInfo | null {
  const match = events.find((event): event is MatchEvent => event.type === "match");
  if (match === undefined) return null;
  return {
    ts: match.ts,
    break: match.break,
    breaker_model: match.requested_breaker_model,
    oncall_model: match.requested_oncall_model,
  };
}

export function breakOf(events: RecordingEvent[]): BreakEvent | null {
  return events.find((event): event is BreakEvent => event.type === "break") ?? null;
}

export function verdictOf(events: RecordingEvent[]): VerdictEvent | null {
  return events.find((event): event is VerdictEvent => event.type === "verdict") ?? null;
}

/** One side's steps, concatenated across its `steps` events in file order, each step whole. */
export function stepsForSide(events: RecordingEvent[], side: "breaker" | "oncall"): Step[] {
  return events.flatMap((event) => (event.type === "steps" && event.side === side ? event.steps : []));
}

/** One side's steps with the ts of the batch each arrived in, for the scrub highlight:
 * a step is selected when its batch's ts is at or before the scrubbed marker's ts. */
export function timedStepsForSide(
  events: RecordingEvent[],
  side: "breaker" | "oncall",
): { ts: string; step: Step }[] {
  return events.flatMap((event) =>
    event.type === "steps" && event.side === side
      ? event.steps.map((step) => ({ ts: event.ts, step }))
      : [],
  );
}

/** The names the match event's inventory lists; empty when there is no match event. */
export function inventoryOf(events: RecordingEvent[]): string[] {
  const match = events.find((event): event is MatchEvent => event.type === "match");
  return match?.inventory ?? [];
}

/** One position on the timeline: an event the scrubber can stop on. `kind` classes the
 * marker for styling and tests; `label` is what the timeline reads out. */
export type Marker = {
  ts: string;
  kind: "break" | "steps" | "checks" | "verdict";
  label: string;
};

/** Every break, each steps batch, each checks round (with its phase) and the verdict,
 * in file order — which is ts order in every recording this repo writes. The schema,
 * match and health events are not positions: the scrubber moves the shop's state, and
 * health follows the checks round rather than leading a stop of its own. */
export function markersOf(events: RecordingEvent[]): Marker[] {
  const markers: Marker[] = [];
  for (const event of events) {
    switch (event.type) {
      case "break":
        markers.push({ ts: event.ts, kind: "break", label: "break" });
        break;
      case "steps":
        markers.push({ ts: event.ts, kind: "steps", label: `${event.side} steps` });
        break;
      case "checks":
        markers.push({ ts: event.ts, kind: "checks", label: `${event.phase} r${event.round}` });
        break;
      case "verdict":
        markers.push({ ts: event.ts, kind: "verdict", label: "verdict" });
        break;
      default:
        break;
    }
  }
  return markers;
}

/** The same classification `pager-duel`'s results module writes into the export, mirrored here
 * in TypeScript over the same events: the verdict decides won or lost; else a refused break —
 * validation failed — means the on-call was never paged; else the match was interrupted before
 * any verdict, and it is abandoned. */
export function outcomeOf(events: RecordingEvent[]): Outcome {
  const verdict = verdictOf(events);
  if (verdict !== null) return verdict.won ? "won" : "lost";
  // Mirrors `_classify`'s isinstance guard: a break whose `validation` is missing or not an
  // object was never a refused break — the match is abandoned, and the page must not crash.
  const refused = events.some((event) => {
    if (event.type !== "break") return false;
    const validation: unknown = event.validation;
    return (
      typeof validation === "object" &&
      validation !== null &&
      (validation as { passed?: unknown }).passed === false
    );
  });
  return refused ? "refused" : "abandoned";
}
