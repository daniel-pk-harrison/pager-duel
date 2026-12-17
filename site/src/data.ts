import type { IndexFile, MatchFile, ResultsFile } from "./types";

/** Where `pager-duel site export` writes, relative to the built site. */
export const DATA_BASE = `${import.meta.env.BASE_URL}data/`;

/** One exported JSON file, or null: no export, a missing file or a failed request all read
 * the same way to a page, which shows an empty state instead of an error. Never rejects. */
async function loadJson<T>(path: string): Promise<T | null> {
  try {
    const response = await fetch(DATA_BASE + path);
    if (!response.ok) return null;
    return (await response.json()) as T;
  } catch {
    return null;
  }
}

export function loadIndex(): Promise<IndexFile | null> {
  return loadJson<IndexFile>("index.json");
}

export function loadMatch(id: string): Promise<MatchFile | null> {
  return loadJson<MatchFile>(`matches/${encodeURIComponent(id)}.json`);
}

export function loadResults(): Promise<ResultsFile | null> {
  return loadJson<ResultsFile>("results.json");
}
