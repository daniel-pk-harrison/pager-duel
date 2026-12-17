import { describe, expect, it } from "vitest";
import {
  breakOf,
  matchInfo,
  outcomeOf,
  stepsForSide,
  verdictOf,
} from "./timeline";
import type {
  BreakEvent,
  MatchEvent,
  RecordingEvent,
  Step,
  StepsEvent,
  VerdictEvent,
} from "./types";

// Small literal fixtures — never imports from recordings/.

function matchEvent(): MatchEvent {
  return {
    type: "match",
    ts: "2026-12-17T11:20:39Z",
    break: "real-proxy-wrong-port",
    namespace: "shop",
    checks: "smoke",
    inventory: ["real-proxy"],
    requested_breaker_model: "scripted",
    requested_oncall_model: "claude-sonnet-5-5",
    limits: {
      breaker_max_steps: 8,
      oncall_max_steps: 20,
      hold_rounds: 2,
      warmup_s: 30,
      warmup_gap_s: 5,
      heal_s: 60,
      heal_gap_s: 5,
      hold_gap_s: 5,
      no_action_s: 10,
      wall_clock_s: 600,
    },
  };
}

function breakEvent(overrides: Partial<BreakEvent> = {}): BreakEvent {
  return {
    type: "break",
    ts: "2026-12-17T11:21:00Z",
    break: "real-proxy-wrong-port",
    inventory: ["real-proxy"],
    diff: [],
    checks_after: { passed: [], failed: ["real-proxy"], observed: {} },
    repair_check: { passed: [], failed: [], observed: {} },
    no_action_run: { passed: [], failed: [], observed: {} },
    replay: { passed: [], failed: [], observed: {} },
    validation: { passed: true, rules: { valid: true } },
    repeats: false,
    ...overrides,
  };
}

function step(index: number, model: string): Step {
  return {
    index,
    model,
    latency_s: 0.5,
    prompt_sha256: "0".repeat(64),
    text: `step ${index} for ${model}`,
    tokens: { input: 10, output: 5 },
    tools: [],
  };
}

function stepsEvent(side: "breaker" | "oncall", steps: Step[]): StepsEvent {
  return { type: "steps", ts: "2026-12-17T11:22:00Z", side, stopped_by: "done", steps };
}

function verdictEvent(won: boolean): VerdictEvent {
  return {
    type: "verdict",
    ts: "2026-12-17T11:30:00Z",
    won,
    why: won ? "the shop stayed up" : "the shop stayed down",
    inputs: { hold: false, repeat: false, restart_ok: true, regressions: [] },
  };
}

// A match that ran to a verdict the breaker lost is still a verdict: won and lost both
// come from the verdict event; refused and abandoned are the no-verdict cases.
const won: RecordingEvent[] = [
  matchEvent(),
  breakEvent(),
  stepsEvent("breaker", [step(0, "scripted")]),
  stepsEvent("oncall", [step(0, "claude-sonnet-5-5")]),
  verdictEvent(true),
];

const refused: RecordingEvent[] = [
  matchEvent(),
  breakEvent({ validation: { passed: false, rules: { valid: false } } }),
];

const abandoned: RecordingEvent[] = [
  matchEvent(),
  breakEvent(),
  stepsEvent("breaker", [step(0, "scripted")]),
];

describe("stepsForSide", () => {
  it("returns only that side's steps, concatenated in file order", () => {
    const events: RecordingEvent[] = [
      matchEvent(),
      stepsEvent("breaker", [step(0, "scripted"), step(1, "scripted")]),
      stepsEvent("oncall", [step(0, "claude-sonnet-5-5")]),
      stepsEvent("breaker", [step(2, "scripted")]),
    ];

    const breaker = stepsForSide(events, "breaker");
    const oncall = stepsForSide(events, "oncall");

    expect(breaker.map((s) => s.index)).toEqual([0, 1, 2]);
    expect(breaker.map((s) => s.model)).toEqual(["scripted", "scripted", "scripted"]);
    expect(oncall.map((s) => s.index)).toEqual([0]);
    expect(oncall.map((s) => s.model)).toEqual(["claude-sonnet-5-5"]);
    // Each step keeps its full shape, not just its index.
    expect(breaker[0]!.text).toBe("step 0 for scripted");
    expect(breaker[0]!.tokens).toEqual({ input: 10, output: 5 });
    expect(breaker[0]!.latency_s).toBe(0.5);
    expect(breaker[0]!.tools).toEqual([]);
  });

  it("returns an empty list when that side never acted", () => {
    expect(stepsForSide(refused, "oncall")).toEqual([]);
    expect(stepsForSide(refused, "breaker")).toEqual([]);
  });
});

describe("outcomeOf", () => {
  it("reads won from a won verdict", () => {
    expect(outcomeOf(won)).toBe("won");
  });

  it("reads lost from a lost verdict", () => {
    const lost: RecordingEvent[] = [...abandoned.slice(0, 2), verdictEvent(false)];
    expect(outcomeOf(lost)).toBe("lost");
  });

  it("reads refused from a break whose validation failed and no verdict", () => {
    expect(outcomeOf(refused)).toBe("refused");
  });

  it("reads abandoned from no verdict and no refused break", () => {
    expect(outcomeOf(abandoned)).toBe("abandoned");
  });

  it("classifies a break with no validation key as abandoned instead of crashing", () => {
    // results.py guards with isinstance(validation, dict) and calls this abandoned; the
    // mirror must not throw on data a future writer got wrong.
    const broken = { ...breakEvent(), validation: undefined } as unknown as BreakEvent;
    const events: RecordingEvent[] = [matchEvent(), broken];

    expect(outcomeOf(events)).toBe("abandoned");
  });

  it("lets a verdict outrank a refused break", () => {
    const events: RecordingEvent[] = [
      matchEvent(),
      breakEvent({ validation: { passed: false, rules: { valid: false } } }),
      verdictEvent(true),
    ];
    expect(outcomeOf(events)).toBe("won");
  });
});

describe("matchInfo", () => {
  it("reads the match header from the match event", () => {
    expect(matchInfo(won)).toEqual({
      ts: "2026-12-17T11:20:39Z",
      break: "real-proxy-wrong-port",
      breaker_model: "scripted",
      oncall_model: "claude-sonnet-5-5",
    });
  });

  it("returns null when there is no match event", () => {
    expect(matchInfo([])).toBeNull();
  });
});

describe("breakOf and verdictOf", () => {
  it("finds the first break and verdict events", () => {
    expect(breakOf(won)?.break).toBe("real-proxy-wrong-port");
    expect(breakOf(refused)?.validation.passed).toBe(false);
    expect(verdictOf(won)?.why).toBe("the shop stayed up");
  });

  it("returns null when the event is absent", () => {
    expect(breakOf(abandoned)).not.toBeNull();
    expect(breakOf(refused.slice(0, 1))).toBeNull();
    expect(verdictOf(abandoned)).toBeNull();
  });
});
