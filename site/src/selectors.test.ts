import { describe, expect, it } from "vitest";
import { healthSummary, latestChecks, serviceStates } from "./selectors";
import type { ChecksEvent, HealthEvent, RecordingEvent } from "./types";

// Small literal fixtures — never imports from recordings/.

function checksEvent(ts: string, phase: string, round: number, result: ChecksEvent["result"]): ChecksEvent {
  return { type: "checks", ts, phase, round, result };
}

function healthEvent(ts: string, passed: boolean): HealthEvent {
  return {
    type: "health",
    ts,
    passed,
    result: { passed: ["home"], failed: [], observed: {} },
  };
}

const warmup: ChecksEvent = checksEvent("2026-12-17T11:20:40Z", "warmup", 1, {
  passed: ["home", "health"],
  failed: ["checkout"],
  observed: { checkout: "status 500, expected 200" },
});

const warmupTwo: ChecksEvent = checksEvent("2026-12-17T11:20:46Z", "warmup", 2, {
  passed: ["home"],
  failed: ["checkout", "health"],
  observed: { checkout: "status 500, expected 200" },
});

const hold: ChecksEvent = checksEvent("2026-12-17T11:20:52Z", "hold", 1, {
  passed: ["home", "checkout", "health"],
  failed: [],
  observed: {},
});

const rounds: RecordingEvent[] = [warmup, warmupTwo, hold];

describe("latestChecks", () => {
  it("picks the last checks event at or before the cutoff", () => {
    // A hold round after a reset warm-up: a cutoff between the two warm-up rounds must
    // land on the second warm-up round, not the hold.
    expect(latestChecks(rounds, "2026-12-17T11:20:47Z")).toEqual(warmupTwo.result);
    expect(latestChecks(rounds, "2026-12-17T11:20:46Z")).toEqual(warmupTwo.result);
  });

  it("picks the final round with no cutoff", () => {
    expect(latestChecks(rounds)).toEqual(hold.result);
  });

  it("returns null before the first round or with no checks events", () => {
    expect(latestChecks(rounds, "2026-12-17T11:20:39Z")).toBeNull();
    expect(latestChecks([])).toBeNull();
  });
});

describe("serviceStates", () => {
  const inventory = ["home", "checkout", "health", "Service/prometheus"];

  it("maps passed and failed names, observed for the rest, unknown for never-checked", () => {
    const states = serviceStates(rounds, inventory, "2026-12-17T11:20:47Z");

    expect(states).toEqual([
      { name: "home", state: "passed" },
      { name: "checkout", state: "failed" },
      { name: "health", state: "failed" },
      // In the inventory but no customer check covers it.
      { name: "Service/prometheus", state: "unknown" },
    ]);
  });

  it("marks a check that was observed but not judged as observed", () => {
    const partial: ChecksEvent = checksEvent("2026-12-17T11:20:40Z", "warmup", 1, {
      passed: ["home"],
      failed: [],
      observed: { checkout: "status 500, expected 200" },
    });
    const states = serviceStates([partial], ["home", "checkout"], undefined);

    expect(states).toEqual([
      { name: "home", state: "passed" },
      { name: "checkout", state: "observed" },
    ]);
  });

  it("appends check names the inventory does not carry", () => {
    // Inventory first, then the check names it lacks, in passed then failed order.
    const states = serviceStates([warmup], ["home"], undefined);

    expect(states.map((tile) => tile.name)).toEqual(["home", "health", "checkout"]);
    expect(states[1]).toEqual({ name: "health", state: "passed" });
    expect(states[2]).toEqual({ name: "checkout", state: "failed" });
  });

  it("marks everything unknown when no checks events exist", () => {
    const states = serviceStates([], ["home", "checkout"], undefined);

    expect(states).toEqual([
      { name: "home", state: "unknown" },
      { name: "checkout", state: "unknown" },
    ]);
    expect(serviceStates([], [], undefined)).toEqual([]);
  });
});

describe("healthSummary", () => {
  it("reads the last health event at or before the cutoff", () => {
    const events: RecordingEvent[] = [
      healthEvent("2026-12-17T11:20:41Z", true),
      healthEvent("2026-12-17T11:25:00Z", false),
    ];

    expect(healthSummary(events, "2026-12-17T11:24:59Z")).toEqual({
      passed: true,
      ts: "2026-12-17T11:20:41Z",
    });
    expect(healthSummary(events)).toEqual({ passed: false, ts: "2026-12-17T11:25:00Z" });
  });

  it("returns null when there is no health event", () => {
    expect(healthSummary(rounds)).toBeNull();
    expect(healthSummary([])).toBeNull();
  });
});
