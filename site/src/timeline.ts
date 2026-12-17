// Pure functions over a recording's event array, in file order. The replay page reads
// these; task 6 extends this module for the scrubbed service map.

import type { BreakEvent, MatchEvent, Outcome, RecordingEvent, Step, VerdictEvent } from "./types";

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
