// The shapes `pager-duel site export` writes. Field names mirror the JSON byte for byte:
// snake_case here because the recordings and the export are snake_case, and the site reads
// them without a translation layer.

export type Outcome = "won" | "lost" | "refused" | "abandoned";

/** One row of `index.json`: a recorded match, newest first. */
export type MatchRow = {
  id: string;
  ts: string;
  break: string;
  breaker_model: string;
  oncall_model: string;
  outcome: Outcome;
  /** Steps taken by both sides across every `steps` event. */
  steps: number;
};

export type IndexFile = {
  version: number;
  matches: MatchRow[];
};

/** One cell of `results.json`: a breaker against an on-call, within one group. The rate is
 * over decided matches only; a cell with nothing decided carries nulls, never zeroes. */
export type ResultsRow = {
  /** The group: the recording's immediate parent directory under `recordings/`, or `root`. */
  group: string;
  breaker: string;
  oncall: string;
  attempts: number;
  valid_breaks: number;
  won: number;
  lost: number;
  refused: number;
  abandoned: number;
  win_rate: number | null;
  /** 95% Wilson lower bound, null with the rate. */
  win_rate_low: number | null;
  /** 95% Wilson upper bound, null with the rate. */
  win_rate_high: number | null;
};

/** `results.json`. The export writes version 2, whose rows carry `group`; the results page
 * refuses any other version rather than guessing at groups. */
export type ResultsFile = {
  version: number;
  rows: ResultsRow[];
};

/** One tool call a model made. Every recording's entries carry these four keys; `result`
 * holds the tool's parsed output — an object, an array or a string. */
export type ToolCall = {
  tool: string;
  arguments: Record<string, unknown>;
  result: Record<string, unknown> | unknown[] | string;
  is_error: boolean;
};

/** One model call. The cache keys appear only in the hosted models' recordings. */
export type Step = {
  index: number;
  model: string;
  latency_s: number;
  prompt_sha256: string;
  text: string | null;
  tokens: { input: number; output: number; cache_read?: number; cache_creation?: number };
  /** Present only when the model spent money. */
  cost_usd?: number;
  tools: ToolCall[];
};

/** The customer checks and what each surface was observed to do. */
export type ChecksResult = {
  passed: string[];
  failed: string[];
  observed: Record<string, string>;
};

/** One field-level change to the shop, as a dotted path mapped to its (old, new) pair. */
export type ResourceChange = {
  kind: string;
  name: string;
  op: "create" | "update" | "delete";
  fields: Record<string, unknown[]>;
};

export type MatchEvent = {
  type: "match";
  ts: string;
  break: string;
  namespace: string;
  checks: string;
  inventory: string[];
  requested_breaker_model: string;
  requested_oncall_model: string;
  limits: {
    breaker_max_steps: number;
    oncall_max_steps: number;
    hold_rounds: number;
    warmup_s: number;
    warmup_gap_s: number;
    heal_s: number;
    heal_gap_s: number;
    hold_gap_s: number;
    no_action_s: number;
    wall_clock_s: number;
  };
};

/** The first line of every recording. */
export type SchemaEvent = {
  type: "schema";
  version: number;
  writer_version: string;
};

export type ChecksEvent = {
  type: "checks";
  ts: string;
  /** warmup, after-break, repair, no-action, hold, post-restart, replay, reset */
  phase: string;
  round: number;
  result: ChecksResult;
};

export type HealthEvent = {
  type: "health";
  ts: string;
  passed: boolean;
  result: ChecksResult;
};

export type StepsEvent = {
  type: "steps";
  ts: string;
  side: "breaker" | "oncall";
  /** The alert the side was working from; absent before the first break. */
  alert?: string;
  stopped_by: "done" | "step-limit" | "time-limit" | "refusal" | "budget";
  steps: Step[];
};

export type BreakEvent = {
  type: "break";
  ts: string;
  break: string;
  /** What the breaker was told; absent when the break script carries no alert. */
  alert?: string;
  inventory: string[];
  diff: ResourceChange[];
  checks_after: ChecksResult;
  repair_check: ChecksResult;
  no_action_run: ChecksResult;
  replay: ChecksResult;
  validation: { passed: boolean; rules: Record<string, boolean> };
  repeats: boolean;
};

export type VerdictEvent = {
  type: "verdict";
  ts: string;
  won: boolean;
  why: string;
  inputs: {
    hold: boolean;
    repeat: boolean;
    restart_ok: boolean;
    regressions: string[];
    regressions_baseline?: string[];
  };
};

/** Every event a recording can hold, in the order the file wrote them. */
export type RecordingEvent =
  | SchemaEvent
  | MatchEvent
  | ChecksEvent
  | HealthEvent
  | StepsEvent
  | BreakEvent
  | VerdictEvent;

/** One `matches/<id>.json`: the recording's events, verbatim and in file order. */
export type MatchFile = {
  id: string;
  events: RecordingEvent[];
};
