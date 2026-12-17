import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { Results } from "./Results";
import { loadResults } from "./data";
import { formatRate } from "./format";
import type { ResultsFile, ResultsRow } from "./types";

vi.mock("./data", () => ({ loadResults: vi.fn() }));

const loadResultsMock = vi.mocked(loadResults);

const decided: ResultsRow = {
  breaker: "scripted",
  oncall: "claude-sonnet-5-5",
  attempts: 10,
  valid_breaks: 5,
  won: 3,
  lost: 2,
  refused: 1,
  abandoned: 4,
  win_rate: 0.6,
  win_rate_low: 0.22,
  win_rate_high: 0.89,
};

const undecided: ResultsRow = {
  breaker: "scripted",
  oncall: "qwen4-35b",
  attempts: 4,
  valid_breaks: 4,
  won: 0,
  lost: 0,
  refused: 2,
  abandoned: 2,
  win_rate: null,
  win_rate_low: null,
  win_rate_high: null,
};

const grid: ResultsFile = { version: 1, rows: [decided, undecided] };

// No `globals: true` in the Vitest config, so Testing Library's automatic cleanup does not
// register itself; without this the mounted trees pile up and the row count sees them all.
afterEach(cleanup);

beforeEach(() => {
  loadResultsMock.mockReset();
});

describe("Results", () => {
  it("renders one row per grid cell with every count and the rate", async () => {
    loadResultsMock.mockResolvedValue(grid);

    render(<Results />);

    const table = await screen.findByRole("table");
    const headers = Array.from(table.querySelectorAll("thead th"), (th) => th?.textContent);
    expect(headers).toEqual([
      "Breaker",
      "On-call",
      "Attempts",
      "Valid breaks",
      "Won",
      "Lost",
      "Refused",
      "Abandoned",
      "On-call win rate (95% CI)",
    ]);

    const bodyRows = Array.from(
      table.querySelectorAll("tbody tr"),
      (row) => row as HTMLTableRowElement,
    );
    expect(bodyRows).toHaveLength(grid.rows.length);
    grid.rows.forEach((row, index) => {
      const cells = bodyRows[index]!.cells;
      expect(cells[0]!.textContent).toBe(row.breaker);
      expect(cells[1]!.textContent).toBe(row.oncall);
      expect(cells[2]!.textContent).toBe(String(row.attempts));
      expect(cells[3]!.textContent).toBe(String(row.valid_breaks));
      expect(cells[4]!.textContent).toBe(String(row.won));
      expect(cells[5]!.textContent).toBe(String(row.lost));
      expect(cells[6]!.textContent).toBe(String(row.refused));
      expect(cells[7]!.textContent).toBe(String(row.abandoned));
      expect(cells[8]!.textContent).toBe(formatRate(row));
    });
    expect(bodyRows[1]!.cells[8]!.textContent).toBe("—");
  });

  it("shows the empty state when no results have been exported", async () => {
    loadResultsMock.mockResolvedValue(null);

    render(<Results />);

    expect(
      await screen.findByText("No matches exported yet — run pager-duel site export"),
    ).toBeTruthy();
  });

  it("shows the empty state when the export holds no rows", async () => {
    loadResultsMock.mockResolvedValue({ version: 1, rows: [] });

    render(<Results />);

    expect(
      await screen.findByText("No matches exported yet — run pager-duel site export"),
    ).toBeTruthy();
  });

  it("does not claim the empty state while the results are still loading", () => {
    loadResultsMock.mockReturnValue(new Promise<ResultsFile | null>(() => {}));

    render(<Results />);

    expect(
      screen.queryByText("No matches exported yet — run pager-duel site export"),
    ).toBeNull();
  });

  it("names the Wilson interval in the footnote", async () => {
    loadResultsMock.mockResolvedValue(grid);

    render(<Results />);

    expect(
      await screen.findByText(
        "Losses, refusals and abandoned matches are shown, not hidden. Win rates use 95% Wilson intervals over decided matches only.",
      ),
    ).toBeTruthy();
  });
});
