import { afterEach, describe, expect, it, vi } from "vitest";
import { DATA_BASE, loadIndex, loadMatch, loadResults } from "./data";
import type { IndexFile } from "./types";

const fixture: IndexFile = {
  version: 1,
  matches: [
    {
      id: "won-match",
      ts: "2026-12-17T11:20:39Z",
      break: "real-proxy-wrong-port",
      breaker_model: "scripted",
      oncall_model: "claude-sonnet-5-5",
      outcome: "won",
      steps: 12,
    },
  ],
};

/** One fetch stub that answers every call with `body` and `status`. */
function stubFetch(body: unknown, status: number): ReturnType<typeof vi.fn> {
  return vi.fn(async () => ({ ok: status >= 200 && status < 300, status, json: async () => body }));
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("DATA_BASE", () => {
  // Vitest pins BASE_URL to "/", the build inlines "./"; the derivation is what matters.
  it("is the data folder the export writes, beside the site", () => {
    expect(DATA_BASE.startsWith(import.meta.env.BASE_URL)).toBe(true);
    expect(DATA_BASE.endsWith("data/")).toBe(true);
  });
});

describe("loadIndex", () => {
  it("returns the parsed body when the response is ok", async () => {
    const fetchMock = stubFetch(fixture, 200);
    vi.stubGlobal("fetch", fetchMock);

    await expect(loadIndex()).resolves.toEqual(fixture);
    expect(fetchMock).toHaveBeenCalledWith(`${DATA_BASE}index.json`);
  });

  it("returns null when the export is missing", async () => {
    vi.stubGlobal("fetch", stubFetch({ detail: "Not Found" }, 404));

    await expect(loadIndex()).resolves.toBeNull();
  });

  it("returns null when fetch throws", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new Error("offline"))));

    await expect(loadIndex()).resolves.toBeNull();
  });
});

describe("loadMatch", () => {
  it("fetches that match's event file", async () => {
    const match = { id: "won-match", events: [] };
    const fetchMock = stubFetch(match, 200);
    vi.stubGlobal("fetch", fetchMock);

    await expect(loadMatch("won-match")).resolves.toEqual(match);
    expect(fetchMock).toHaveBeenCalledWith(`${DATA_BASE}matches/won-match.json`);
  });

  it("returns null when the match file is missing", async () => {
    vi.stubGlobal("fetch", stubFetch(null, 404));

    await expect(loadMatch("gone")).resolves.toBeNull();
  });
});

describe("loadResults", () => {
  it("fetches the results grid", async () => {
    const results = { version: 1, rows: [] };
    const fetchMock = stubFetch(results, 200);
    vi.stubGlobal("fetch", fetchMock);

    await expect(loadResults()).resolves.toEqual(results);
    expect(fetchMock).toHaveBeenCalledWith(`${DATA_BASE}results.json`);
  });

  it("returns null when fetch throws", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new Error("offline"))));

    await expect(loadResults()).resolves.toBeNull();
  });
});