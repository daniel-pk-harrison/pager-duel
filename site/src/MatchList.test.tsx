import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { HashRouter } from "react-router-dom";
import { MatchList, formatOutcome } from "./MatchList";
import { loadIndex } from "./data";
import type { IndexFile, MatchRow, Outcome } from "./types";

vi.mock("./data", () => ({ loadIndex: vi.fn() }));

const loadIndexMock = vi.mocked(loadIndex);

function row(id: string, outcome: Outcome): MatchRow {
  return {
    id,
    ts: "2026-12-17T11:20:39Z",
    break: "real-proxy-wrong-port",
    breaker_model: "scripted",
    oncall_model: "claude-sonnet-5-5",
    outcome,
    steps: 12,
  };
}

const four: IndexFile = {
  version: 1,
  matches: [
    row("won-one", "won"),
    row("won-two", "won"),
    row("refused-one", "refused"),
    row("abandoned-one", "abandoned"),
  ],
};

// No `globals: true` in the Vitest config, so Testing Library's automatic cleanup does not
// register itself; without this the mounted trees pile up and the row count sees them all.
afterEach(cleanup);

beforeEach(() => {
  loadIndexMock.mockReset();
});

describe("formatOutcome", () => {
  it("names every outcome", () => {
    expect(formatOutcome("won")).toBe("Won");
    expect(formatOutcome("lost")).toBe("Lost");
    expect(formatOutcome("refused")).toBe("Refused");
    expect(formatOutcome("abandoned")).toBe("Abandoned");
  });
});

describe("MatchList", () => {
  it("renders one row per match with its outcome and a link to the replay", async () => {
    loadIndexMock.mockResolvedValue(four);

    render(
      <HashRouter>
        <MatchList />
      </HashRouter>,
    );

    const table = await screen.findByRole("table");
    const bodyRows = Array.from(table.querySelectorAll("tbody tr"), (row) => row as HTMLTableRowElement);
    expect(bodyRows).toHaveLength(four.matches.length);
    four.matches.forEach((match, index) => {
      const cells = bodyRows[index]!.cells;
      expect(cells[0]!.textContent).toBe(match.ts);
      expect(cells[1]!.textContent).toBe(match.break);
      expect(cells[4]!.textContent).toBe(formatOutcome(match.outcome));
      expect(cells[5]!.textContent).toBe(String(match.steps));
      const link = bodyRows[index]!.querySelector("a");
      expect(link?.getAttribute("href")?.endsWith(`#/match/${match.id}`)).toBe(true);
    });
  });

  it("gives every outcome badge its own class", async () => {
    loadIndexMock.mockResolvedValue(four);

    render(
      <HashRouter>
        <MatchList />
      </HashRouter>,
    );

    const badge = await screen.findByText("Refused");
    expect(badge.className).toContain("refused");
  });

  it("shows the empty state when no data has been exported", async () => {
    loadIndexMock.mockResolvedValue(null);

    render(
      <HashRouter>
        <MatchList />
      </HashRouter>,
    );

    expect(
      await screen.findByText("No matches exported yet — run pager-duel site export"),
    ).toBeTruthy();
  });

  it("does not claim the empty state while the index is still loading", () => {
    loadIndexMock.mockReturnValue(new Promise<IndexFile | null>(() => {}));

    render(
      <HashRouter>
        <MatchList />
      </HashRouter>,
    );

    expect(screen.queryByText("No matches exported yet — run pager-duel site export")).toBeNull();
  });

  it("shows the empty state when the export holds no matches", async () => {
    loadIndexMock.mockResolvedValue({ version: 1, matches: [] });

    render(
      <HashRouter>
        <MatchList />
      </HashRouter>,
    );

    expect(
      await screen.findByText("No matches exported yet — run pager-duel site export"),
    ).toBeTruthy();
  });
});
