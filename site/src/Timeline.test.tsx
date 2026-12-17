import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { MatchReplay } from "./MatchReplay";
import { Timeline } from "./Timeline";
import { markersOf } from "./timeline";
import type {
  BreakEvent,
  ChecksEvent,
  HealthEvent,
  MatchEvent,
  MatchFile,
  StepsEvent,
  VerdictEvent,
} from "./types";

// Small literal fixtures — never imports from recordings/. The replay integration renders
// through the real MatchReplay with a stubbed fetch, as MatchReplay.test.tsx does.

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

function breakEvent(): BreakEvent {
  return {
    type: "break",
    ts: "2026-12-17T11:21:00Z",
    break: "real-proxy-wrong-port",
    inventory: ["real-proxy"],
    diff: [],
    checks_after: { passed: [], failed: [], observed: {} },
    repair_check: { passed: [], failed: [], observed: {} },
    no_action_run: { passed: [], failed: [], observed: {} },
    replay: { passed: [], failed: [], observed: {} },
    validation: { passed: true, rules: { valid: true } },
    repeats: false,
  };
}

function checksEvent(ts: string, phase: string, round: number, passed: string[]): ChecksEvent {
  return { type: "checks", ts, phase, round, result: { passed, failed: [], observed: {} } };
}

function healthEvent(ts: string, passed: boolean): HealthEvent {
  return {
    type: "health",
    ts,
    passed,
    result: { passed: passed ? ["home"] : [], failed: [], observed: {} },
  };
}

function stepsEvent(side: "breaker" | "oncall", ts: string): StepsEvent {
  return {
    type: "steps",
    ts,
    side,
    stopped_by: "done",
    steps: [
      {
        index: 0,
        model: side,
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

// The scrubbed match: one checks round before the breaker acts (checkout failing), one
// after the on-call acts (all passing), a breaker batch before an on-call batch.
const replayed: MatchFile = {
  id: "scrub-one",
  events: [
    matchEvent(),
    breakEvent(),
    checksEvent("2026-12-17T11:21:30Z", "warmup", 1, ["home"]),
    healthEvent("2026-12-17T11:21:35Z", false),
    stepsEvent("breaker", "2026-12-17T11:22:00Z"),
    stepsEvent("oncall", "2026-12-17T11:24:00Z"),
    checksEvent("2026-12-17T11:26:00Z", "hold", 1, ["home", "checkout"]),
    healthEvent("2026-12-17T11:26:30Z", true),
    verdictEvent(),
  ],
};

// The same match through the fetch stub MatchReplay reads with.
const failingChecks: MatchFile = {
  ...replayed,
  events: replayed.events.map((event) =>
    event.type === "checks" && event.ts === "2026-12-17T11:21:30Z"
      ? { ...event, result: { passed: ["home"], failed: ["checkout"], observed: { checkout: "status 500" } } }
      : event,
  ),
};

/** One fetch stub that answers every call with `body` and `status`, as in MatchReplay.test.tsx. */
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

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Timeline", () => {
  it("renders one marker per break, checks round, steps batch and verdict, in ts order", () => {
    const markers = markersOf(failingChecks.events);

    const { container } = render(
      <Timeline markers={markers} value={null} onChange={() => {}} />,
    );

    const titles = Array.from(container.querySelectorAll(".tick")).map(
      (tick) => tick.getAttribute("title"),
    );
    expect(titles).toEqual([
      "2026-12-17T11:21:00Z break",
      "2026-12-17T11:21:30Z warmup r1",
      "2026-12-17T11:22:00Z breaker steps",
      "2026-12-17T11:24:00Z oncall steps",
      "2026-12-17T11:26:00Z hold r1",
      "2026-12-17T11:30:00Z verdict",
    ]);
    // The schema and match events carry a ts too but are not markers.
    expect(titles.some((title) => title?.includes("match"))).toBe(false);
  });

  it("calls onChange with the new marker index when the range input moves", () => {
    const onChange = vi.fn();
    const markers = markersOf(failingChecks.events);

    render(<Timeline markers={markers} value={null} onChange={onChange} />);

    fireEvent.change(screen.getByRole("slider"), { target: { value: "2" } });
    expect(onChange).toHaveBeenCalledWith(2);
  });

  it("shows the final marker as current when nothing is scrubbed", () => {
    const markers = markersOf(failingChecks.events);

    render(<Timeline markers={markers} value={null} onChange={() => {}} />);

    expect(screen.getByText(/2026-12-17T11:30:00Z · verdict/)).toBeTruthy();
  });
});

describe("MatchReplay scrubbing", () => {
  it("highlights steps up to the scrubbed marker and repaints the tiles at that point", async () => {
    vi.stubGlobal("fetch", stubFetch(failingChecks, 200));

    const { container } = renderReplay();
    expect(await screen.findByText("won")).toBeTruthy();

    // Scrub to the breaker's steps batch (11:22): the breaker step is selected, the
    // on-call step (11:24) is not, the tile grid still shows checkout failing, and the
    // health line reads the checks state at the scrub, not the final state.
    fireEvent.change(screen.getByRole("slider"), { target: { value: "2" } });

    expect(container.querySelector(".breaker-column .step.selected")).toBeTruthy();
    expect(container.querySelector(".oncall-column .step.selected")).toBeNull();
    expect(screen.getByText("checkout").className).toContain("failed");
    expect(screen.getByText(/Customers failing/)).toBeTruthy();

    // Scrub to the post-fix checks round (11:26): both step batches are selected and
    // checkout now reads passed.
    fireEvent.change(screen.getByRole("slider"), { target: { value: "4" } });

    expect(container.querySelectorAll(".step.selected").length).toBe(2);
    expect(screen.getByText("checkout").className).toContain("passed");
    // The 11:26:30 health event lands after this marker's ts, so health still reads the
    // failing round — the scrub shows the state at the marker, never past it.
    expect(screen.getByText(/Customers failing/)).toBeTruthy();
  });

  it("shows the final state before any scrub", async () => {
    vi.stubGlobal("fetch", stubFetch(failingChecks, 200));

    const { container } = renderReplay();
    expect(await screen.findByText("won")).toBeTruthy();

    expect(container.querySelector(".step.selected")).toBeNull();
    expect(screen.getByText("checkout").className).toContain("passed");
    expect(screen.getByText(/Customers healthy/)).toBeTruthy();
  });
});
