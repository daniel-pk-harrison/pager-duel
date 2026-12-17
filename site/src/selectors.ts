// Pure functions over a recording's event array that answer "what did the shop look like
// at a point in time". The replay page reads them with the scrubbed marker's ts; with no
// cutoff they answer for the final state, so the un-scrubbed view keeps working.
//
// Timestamps are ISO-8601 UTC (`2026-12-17T11:20:40Z`), so `<=` on the strings is the
// time comparison; events arrive in file order, which is chronological.

import type { ChecksEvent, ChecksResult, HealthEvent, RecordingEvent } from "./types";

/** The last `checks` event at or before `uptoTs`, as its result. Null before the first
 * round or when the recording holds no checks events. */
export function latestChecks(events: RecordingEvent[], uptoTs?: string): ChecksResult | null {
  let last: ChecksEvent | null = null;
  for (const event of events) {
    if (event.type !== "checks") continue;
    if (uptoTs !== undefined && event.ts > uptoTs) continue;
    last = event;
  }
  return last === null ? null : last.result;
}

export type ServiceState = "passed" | "failed" | "observed" | "unknown";

/** One service-map tile: a name from the inventory or a customer check, and the state its
 * most recent checks round left it in. `unknown` means no checks round at or before the
 * cutoff ever named it — the inventory usually carries more names than the ten checks do. */
export type ServiceTile = { name: string; state: ServiceState };

/** One tile per service: the inventory names first, then any check name the inventory
 * lacks. A name in the latest round's `passed` is passed, in `failed` is failed, in
 * `observed` only is observed, and anything else is unknown. */
export function serviceStates(
  events: RecordingEvent[],
  inventory: string[],
  uptoTs?: string,
): ServiceTile[] {
  const checks = latestChecks(events, uptoTs);
  const names = [...inventory];
  if (checks !== null) {
    for (const name of [...checks.passed, ...checks.failed, ...Object.keys(checks.observed)]) {
      if (!names.includes(name)) names.push(name);
    }
  }
  return names.map((name) => ({
    name,
    state:
      checks === null
        ? "unknown"
        : checks.passed.includes(name)
          ? "passed"
          : checks.failed.includes(name)
            ? "failed"
            : name in checks.observed
              ? "observed"
              : "unknown",
  }));
}

/** The last `health` event at or before `uptoTs`: whether the monitoring tools saw the
 * shop healthy, and when. Null when no health event qualifies. */
export function healthSummary(
  events: RecordingEvent[],
  uptoTs?: string,
): { passed: boolean; ts: string } | null {
  let last: HealthEvent | null = null;
  for (const event of events) {
    if (event.type !== "health") continue;
    if (uptoTs !== undefined && event.ts > uptoTs) continue;
    last = event;
  }
  return last === null ? null : { passed: last.passed, ts: last.ts };
}
