import type { AgentEvent } from "../api/types";
import type { StreamEntry } from "../hooks/useRunStream";

export type TraceItem =
  | { type: "banner"; key: string; data: AgentEvent }
  | { type: "round"; key: string; round: number; ts?: number }
  | {
      type: "tool";
      key: string;
      round: number;
      tool: string;
      args: unknown;
      result?: unknown;
      error?: string | null;
      done: boolean;
      ts?: number;
    }
  | { type: "flag"; key: string; matched: boolean | null; flag: string; ts?: number }
  | { type: "round_end"; key: string; round: number; cost: number | null }
  | { type: "error"; key: string; event: string; message: string; ts?: number }
  | { type: "finished"; key: string; data: AgentEvent }
  | { type: "other"; key: string; data: AgentEvent };

export type Telemetry = {
  round: number;
  toolCalls: number;
  cost: number | null;
  submissions: number;
  anyMatched: boolean;
  lastSubmission: boolean | null;
  finished: AgentEvent | null;
  started: AgentEvent | null;
};

const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** Turn the SSE `agent` events into a chat-like trace + live telemetry. */
export function buildTrace(entries: StreamEntry[]): { items: TraceItem[]; telemetry: Telemetry } {
  const items: TraceItem[] = [];
  const t: Telemetry = {
    round: 0,
    toolCalls: 0,
    cost: null,
    submissions: 0,
    anyMatched: false,
    lastSubmission: null,
    finished: null,
    started: null,
  };
  const pending: Extract<TraceItem, { type: "tool" }>[] = [];

  entries.forEach((entry, i) => {
    if (entry.kind !== "agent") return;
    const e = entry.data;
    const key = `${entry.id}-${i}`;
    const ts = num(e.ts) ?? undefined;
    switch (e.event) {
      case "run_started":
        t.started = e;
        items.push({ type: "banner", key, data: e });
        break;
      case "round_started": {
        const round = num(e.round) ?? t.round + 1;
        t.round = Math.max(t.round, round);
        items.push({ type: "round", key, round, ts });
        break;
      }
      case "tool_started": {
        t.toolCalls += 1;
        const item: Extract<TraceItem, { type: "tool" }> = {
          type: "tool",
          key,
          round: num(e.round) ?? t.round,
          tool: String(e.tool ?? "tool"),
          args: e.arguments,
          done: false,
          ts,
        };
        pending.push(item);
        items.push(item);
        break;
      }
      case "tool_finished": {
        const name = String(e.tool ?? "");
        let idx = -1;
        for (let k = pending.length - 1; k >= 0; k--) {
          if (pending[k].tool === name) {
            idx = k;
            break;
          }
        }
        const target = idx >= 0 ? pending.splice(idx, 1)[0] : null;
        if (target) {
          target.result = e.result;
          target.error = (e.error as string | null) ?? null;
          target.done = true;
        } else {
          items.push({
            type: "tool",
            key,
            round: num(e.round) ?? t.round,
            tool: name || "tool",
            args: undefined,
            result: e.result,
            error: (e.error as string | null) ?? null,
            done: true,
            ts,
          });
        }
        break;
      }
      case "round_finished": {
        const cost = num(e.cost);
        if (cost != null) t.cost = cost;
        items.push({ type: "round_end", key, round: num(e.round) ?? t.round, cost });
        break;
      }
      case "flag_submitted": {
        const matched = typeof e.matched === "boolean" ? e.matched : null;
        t.submissions += 1;
        t.lastSubmission = matched;
        if (matched) t.anyMatched = true;
        closePending(pending, "check_flag", matched ? "Matched" : "Not matched");
        items.push({ type: "flag", key, matched, flag: String(e.flag ?? "[REDACTED_FLAG]"), ts });
        break;
      }
      case "verification_error":
      case "run_error":
        if (e.event === "verification_error") closePending(pending, "check_flag", null, String(e.message ?? ""));
        items.push({ type: "error", key, event: e.event, message: String(e.message ?? ""), ts });
        break;
      case "run_finished": {
        t.finished = e;
        const cost = num(e.cost);
        if (cost != null) t.cost = cost;
        const tc = num(e.tool_calls);
        if (tc != null) t.toolCalls = tc;
        const r = num(e.rounds);
        if (r != null) t.round = r;
        pending.forEach((p) => (p.done = true));
        items.push({ type: "finished", key, data: e });
        break;
      }
      default:
        items.push({ type: "other", key, data: e });
    }
  });
  return { items, telemetry: t };
}

function closePending(
  pending: Extract<TraceItem, { type: "tool" }>[],
  tool: string,
  result: unknown,
  error?: string,
) {
  for (let k = pending.length - 1; k >= 0; k--) {
    if (pending[k].tool === tool) {
      const p = pending.splice(k, 1)[0];
      p.done = true;
      if (result != null) p.result = result;
      if (error) p.error = error;
      return;
    }
  }
}

/** returncode of a run_command-like result, if present. */
export function exitCode(result: unknown): number | null {
  if (result && typeof result === "object" && "returncode" in result) {
    const rc = (result as { returncode: unknown }).returncode;
    return typeof rc === "number" ? rc : null;
  }
  return null;
}

/** Text of a tool result: prefer stdout/stderr of command results. */
export function resultText(result: unknown): string {
  if (result == null) return "";
  if (typeof result === "string") return result;
  if (typeof result === "object") {
    const r = result as Record<string, unknown>;
    const parts: string[] = [];
    if (typeof r.stdout === "string" && r.stdout) parts.push(r.stdout.replace(/\n$/, ""));
    if (typeof r.stderr === "string" && r.stderr) parts.push(r.stderr.replace(/\n$/, ""));
    if (parts.length) return parts.join("\n");
    return JSON.stringify(result, null, 2);
  }
  return String(result);
}

/** Single-line command preview from tool arguments. */
export function argsText(args: unknown): string {
  if (args == null) return "";
  let v: unknown = args;
  if (typeof args === "string") {
    try {
      v = JSON.parse(args);
    } catch {
      return args;
    }
  }
  if (v && typeof v === "object") {
    const o = v as Record<string, unknown>;
    if (typeof o.command === "string") return o.command;
    return JSON.stringify(v, null, 2);
  }
  return String(v);
}

// ---- conversation replay: GET /runs/{id}/log ------------------------------
export type TranscriptMessage = { role: string; text: string; ts?: string };

function blockText(block: unknown): string {
  if (typeof block === "string") return block;
  if (!block || typeof block !== "object") return "";
  const b = block as Record<string, unknown>;
  if (b.type === "text" && typeof b.text === "string") return b.text;
  if (b.type === "tool_use") return `→ ${String(b.name ?? "tool")} ${JSON.stringify(b.input ?? {})}`;
  if (b.type === "tool_result") {
    const c = b.content;
    return `← ${Array.isArray(c) ? c.map(blockText).join("\n") : typeof c === "string" ? c : JSON.stringify(c)}`;
  }
  if (typeof b.content === "string") return b.content;
  if (typeof b.text === "string") return b.text;
  return "";
}

/** Normalize the baseline log `messages` (string or content-block lists). */
export function transcriptOf(log: Record<string, unknown> | null): TranscriptMessage[] {
  const msgs = log?.messages;
  if (!Array.isArray(msgs)) return [];
  return msgs
    .map((m) => {
      const o = (m ?? {}) as Record<string, unknown>;
      const c = o.content;
      const text = Array.isArray(c) ? c.map(blockText).filter(Boolean).join("\n\n") : blockText(c);
      const ts = typeof o.timestamp === "string" ? o.timestamp : typeof o.ts === "string" ? o.ts : undefined;
      return { role: String(o.role ?? "message"), text, ts };
    })
    .filter((m) => m.text.trim());
}
