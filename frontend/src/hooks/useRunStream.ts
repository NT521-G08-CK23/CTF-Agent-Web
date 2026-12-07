import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { AgentEvent, Run } from "../api/types";

export type StreamEntry =
  | { kind: "agent"; id: number; data: AgentEvent; receivedAt: number }
  | { kind: "log"; id: number; line: string; receivedAt: number };

export type StreamStatus = "idle" | "connecting" | "live" | "done" | "error";

/**
 * Subscribes to GET /runs/{id}/stream (SSE).
 * - Live runs: events arrive as the agent prints them.
 * - Finished runs: the backend replays the stored stream.ndjson, so the same hook
 *   doubles as a historical replay.
 * The stream ends with an `status` event (final run row); we close the EventSource
 * there so the browser does not auto-reconnect. Reconnects mid-run send
 * Last-Event-ID automatically and the backend skips duplicates.
 */
export function useRunStream(runId: number | null, onStatus?: (run: Run) => void) {
  const [entries, setEntries] = useState<StreamEntry[]>([]);
  const [status, setStatus] = useState<StreamStatus>("idle");
  const statusCb = useRef(onStatus);
  statusCb.current = onStatus;

  useEffect(() => {
    setEntries([]);
    if (runId == null) {
      setStatus("idle");
      return;
    }
    setStatus("connecting");
    const es = new EventSource(api.streamUrl(runId));
    const seen = new Set<number>();
    let buffer: StreamEntry[] = [];
    let frame = 0;

    // batch updates per animation frame: replays can deliver hundreds of events at once
    const flush = () => {
      frame = 0;
      const chunk = buffer;
      buffer = [];
      setEntries((prev) => prev.concat(chunk));
    };
    const push = (entry: StreamEntry) => {
      buffer.push(entry);
      if (!frame) frame = requestAnimationFrame(flush);
    };
    const eventId = (e: MessageEvent) => {
      const n = Number(e.lastEventId);
      return Number.isFinite(n) && e.lastEventId !== "" ? n : -1;
    };
    const fresh = (id: number) => {
      if (id < 0) return true;
      if (seen.has(id)) return false;
      seen.add(id);
      return true;
    };

    es.onopen = () => setStatus("live");
    es.addEventListener("agent", (e) => {
      const me = e as MessageEvent;
      const id = eventId(me);
      if (!fresh(id)) return;
      try {
        push({ kind: "agent", id, data: JSON.parse(me.data), receivedAt: Date.now() });
      } catch {
        /* ignore malformed */
      }
    });
    es.addEventListener("log", (e) => {
      const me = e as MessageEvent;
      const id = eventId(me);
      if (!fresh(id)) return;
      try {
        push({ kind: "log", id, line: JSON.parse(me.data).line ?? "", receivedAt: Date.now() });
      } catch {
        /* ignore malformed */
      }
    });
    es.addEventListener("status", (e) => {
      es.close();
      if (frame) cancelAnimationFrame(frame);
      flush();
      setStatus("done");
      try {
        statusCb.current?.(JSON.parse((e as MessageEvent).data));
      } catch {
        /* ignore */
      }
    });
    es.onerror = () => {
      // EventSource retries by itself while CONNECTING; CLOSED means it gave up
      if (es.readyState === EventSource.CLOSED) setStatus("error");
      else setStatus("connecting");
    };

    return () => {
      es.close();
      if (frame) cancelAnimationFrame(frame);
    };
  }, [runId]);

  return { entries, status };
}
