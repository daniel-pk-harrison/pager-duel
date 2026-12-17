import type { ResultsRow } from "./types";

function percent(value: number): string {
  return `${Math.round(value * 100)}%`;
}

/** The Wilson interval as a label, e.g. "22%–89%", joined with an en dash. */
export function formatBounds(low: number, high: number): string {
  return `${percent(low)}–${percent(high)}`;
}

/** "60% (22%–89%)"; an em dash when nothing was decided, so no rate exists. Percent
 * labels round to whole percents — the counts beside them stay exact. */
export function formatRate(
  row: Pick<ResultsRow, "win_rate" | "win_rate_low" | "win_rate_high">,
): string {
  const { win_rate, win_rate_low, win_rate_high } = row;
  if (win_rate === null || win_rate_low === null || win_rate_high === null) {
    return "—";
  }
  return `${percent(win_rate)} (${formatBounds(win_rate_low, win_rate_high)})`;
}
