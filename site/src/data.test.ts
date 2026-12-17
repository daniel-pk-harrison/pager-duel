import { afterEach, describe, expect, it, vi } from "vitest";
import { DATA_BASE, loadIndex, loadMatch, loadResults } from "./data";
import type { IndexFile, Step } from "./types";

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

// The shape the recordings really hold: every tool entry carries `tool`, `arguments`,
// `result` and `is_error`, and `result` is the tool's parsed output — an object, an array
// or a string. The typecheck is half the assertion: this fixture only compiles when
// `Step.tools` matches the writers.
const stepFixture: Step = {
  index: 0,
  model: "scripted",
  latency_s: 0.1,
  prompt_sha256: "0".repeat(64),
  text: "kubectl get pods",
  tokens: { input: 10, output: 5, cache_read: 2, cache_creation: 3 },
  tools: [
    { tool: "kubectl", arguments: { command: ["get", "pods"] }, result: { items: [] }, is_error: false },
    { tool: "read", arguments: { path: "/notes" }, result: "file contents", is_error: false },
    { tool: "list", arguments: {}, result: ["a", "b"], is_error: true },
  ],
};

describe("the step fixture", () => {
  it("carries every key the recordings write", () => {
    expect(stepFixture.tools.map((tool) => tool.tool)).toEqual(["kubectl", "read", "list"]);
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
