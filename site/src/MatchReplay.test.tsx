import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { MatchReplay } from "./MatchReplay";
import type { BreakEvent, MatchEvent, MatchFile, StepsEvent, VerdictEvent } from "./types";

// The same fixture shapes timeline.test.ts builds; small literal events, never
// imports from recordings/. The component reads them through loadMatch, so the
// fetch is stubbed and the data layer runs for real.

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

function breakEvent(validationPassed: boolean): BreakEvent {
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
    validation: { passed: validationPassed, rules: { valid: validationPassed } },
    repeats: false,
  };
}

function stepsEvent(side: "breaker" | "oncall"): StepsEvent {
  return {
    type: "steps",
    ts: "2026-12-17T11:22:00Z",
    side,
    stopped_by: "done",
    steps: [
      {
        index: 0,
        model: side === "breaker" ? "scripted" : "claude-sonnet-5-5",
        latency_s: 0.5,
        prompt_sha256: "0".repeat(64),
        text: `step zero of ${side}`,
        tokens: { input: 10, output: 5 },
        tools: [],
      },
    ],
  };
}

function verdictEvent(): VerdictEvent {
  return {
    type: "verdict",
    ts: "2026-12-17T11:30:00Z",
    won: true,
    why: "the shop stayed up",
    inputs: { hold: false, repeat: false, restart_ok: true, regressions: [] },
  };
}

const won: MatchFile = {
  id: "won-one",
  events: [
    matchEvent(),
    breakEvent(true),
    stepsEvent("breaker"),
    stepsEvent("oncall"),
    verdictEvent(),
  ],
};

const refused: MatchFile = {
  id: "refused-one",
  events: [matchEvent(), breakEvent(false)],
};

/** One fetch stub that answers every call with `body` and `status`, as in data.test.ts. */
function stubFetch(body: unknown, status: number): ReturnType<typeof vi.fn> {
  return vi.fn(async () => ({ ok: status >= 200 && status < 300, status, json: async () => body }));
}

function renderReplay(): ReturnType<typeof render> {
  return render(
    <MemoryRouter initialEntries={["/match/any"]}>
      <Routes>
        <Route path="/match/:id" element={<MatchReplay />} />
        <Route path="/" element={<p>the match list home</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

// No `globals: true` in the Vitest config, so Testing Library's automatic cleanup does not
// register itself.
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("MatchReplay", () => {
  it("renders the won banner and both columns for a won match", async () => {
    vi.stubGlobal("fetch", stubFetch(won, 200));

    renderReplay();

    expect(await screen.findByText("won")).toBeTruthy();
    expect(screen.getByText(/the shop stayed up/)).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Breaker" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "On-call" })).toBeTruthy();
    // Each side's step renders as its own collapsible entry.
    expect(screen.getByText(/step zero of breaker/)).toBeTruthy();
    expect(screen.getByText(/step zero of oncall/)).toBeTruthy();
  });

  it("renders the refused state with no on-call column error", async () => {
    vi.stubGlobal("fetch", stubFetch(refused, 200));

    renderReplay();

    expect(await screen.findByText(/Break refused before the page/)).toBeTruthy();
    // The on-call column still renders, heading intact, with no error where steps would be.
    expect(screen.getByRole("heading", { name: "On-call" })).toBeTruthy();
    expect(screen.queryByText(/error/i)).toBeNull();
  });

  it("renders the abandoned state for an interrupted match", async () => {
    const interrupted: MatchFile = {
      id: "abandoned-one",
      events: [matchEvent(), breakEvent(true), stepsEvent("breaker")],
    };
    vi.stubGlobal("fetch", stubFetch(interrupted, 200));

    renderReplay();

    expect(await screen.findByText(/abandoned/i)).toBeTruthy();
  });

  it("renders No such match with a link back when the export holds no such file", async () => {
    vi.stubGlobal("fetch", stubFetch({ detail: "Not Found" }, 404));

    renderReplay();

    expect(await screen.findByText("No such match")).toBeTruthy();
    const link = screen.getByRole("link", { name: "back to the matches" });
    expect(link.getAttribute("href")).toBe("/");
  });

  it("does not claim the missing state while the match is still loading", () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Promise<Response>(() => {})));

    renderReplay();

    expect(screen.queryByText("No such match")).toBeNull();
    expect(screen.queryByText("won")).toBeNull();
  });
});
