import { describe, expect, it } from "vitest";
import { formatBounds, formatRate } from "./format";
import type { ResultsRow } from "./types";

function row(
  win_rate: number | null,
  win_rate_low: number | null,
  win_rate_high: number | null,
): ResultsRow {
  return {
    group: "final",
    breaker: "scripted",
    oncall: "claude-sonnet-5-5",
    attempts: 10,
    valid_breaks: 5,
    won: 3,
    lost: 2,
    refused: 1,
    abandoned: 4,
    win_rate,
    win_rate_low,
    win_rate_high,
  };
}

describe("formatRate", () => {
  it("formats the rate with its Wilson interval in whole percents", () => {
    expect(formatRate(row(0.6, 0.22, 0.89))).toBe("60% (22%–89%)");
  });

  it("shows an em dash when nothing was decided", () => {
    expect(formatRate(row(null, null, null))).toBe("—");
  });
});

describe("formatBounds", () => {
  it("formats whole-number bounds as 0% and 100%", () => {
    expect(formatBounds(0, 1)).toBe("0%–100%");
  });

  it("joins the bounds with an en dash", () => {
    expect(formatBounds(0.22, 0.89)).toBe("22%–89%");
  });
});
