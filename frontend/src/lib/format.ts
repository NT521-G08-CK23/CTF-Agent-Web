import type { Run } from "../api/types";

export const stateLabels: Record<string, string> = {
  queued: "Queued",
  preparing: "Preparing",
  running: "Running",
  cleaning: "Cleaning",
  finished: "Finished",
  failed: "Failed",
  cancelled: "Cancelled",
  matched: "Matched",
  wrong_flag: "Wrong flag",
  no_flag: "No flag",
  checker_error: "Checker error",
  error: "Error",
  missing: "Missing",
  unverified: "Unverified",
  pending: "Pending",
};

export type Tone = "success" | "active" | "warning" | "danger" | "neutral";

export function tone(value: string | null | undefined): Tone {
  if (!value) return "neutral";
  if (["finished", "matched", "verified_success"].includes(value)) return "success";
  if (["queued", "preparing", "running", "cleaning", "pending"].includes(value)) return "active";
  if (["wrong_flag", "no_flag", "checker_error", "verified_failure", "unverified"].includes(value)) return "warning";
  if (["failed", "error"].includes(value)) return "danger";
  return "neutral";
}

/** Verification shown in tables: backend value, or `error` for crashed runs, `pending` for active ones. */
export function verificationOf(run: Run): string {
  if (run.verification) return run.verification;
  if (["queued", "preparing", "running", "cleaning"].includes(run.state)) return "pending";
  if (run.state === "cancelled") return "missing";
  if (run.state === "failed") return "error";
  return "unverified";
}

export type OutcomeKind =
  | "matched"
  | "wrong_flag"
  | "no_flag"
  | "checker_error"
  | "timeout"
  | "crash"
  | "cancelled"
  | "running";

export type OutcomeInfo = {
  kind: OutcomeKind;
  code: string;
  label: string;
  group: "solved" | "solving_failure" | "operational_error" | "active";
  tone: Tone;
};

/**
 * Error Taxonomy & Trust Clarity:
 * Separates verified solve (`MATCHED`), solving failures (`WRONG_FLAG`, `NO_FLAG` — amber/neutral),
 * and operational errors (`TIMEOUT`, `CRASH`, `CHECKER_ERROR` — red).
 * Never trusts agent self-reported `solved` field; strictly follows backend `verification` + `record`.
 */
export function outcomeOf(run: Run): OutcomeInfo {
  if (run.verification === "matched") {
    return { kind: "matched", code: "MATCHED", label: "Matched", group: "solved", tone: "success" };
  }
  if (["queued", "preparing", "running", "cleaning"].includes(run.state)) {
    return { kind: "running", code: run.state.toUpperCase(), label: stateLabels[run.state] ?? "Running", group: "active", tone: "active" };
  }
  if (run.state === "cancelled") {
    return { kind: "cancelled", code: "CANCELLED", label: "Cancelled", group: "operational_error", tone: "neutral" };
  }
  if (run.verification === "wrong_flag") {
    return { kind: "wrong_flag", code: "WRONG_FLAG", label: "Wrong flag", group: "solving_failure", tone: "warning" };
  }
  if (run.verification === "no_flag") {
    return { kind: "no_flag", code: "NO_FLAG", label: "No flag", group: "solving_failure", tone: "neutral" };
  }
  if (run.verification === "checker_error") {
    return { kind: "checker_error", code: "CHECKER_ERROR", label: "Checker error", group: "operational_error", tone: "danger" };
  }
  const ft = run.record?.operational_failure_type ?? run.record?.failure_type ?? "";
  if (ft === "timeout" || (run.error ?? "").toLowerCase().includes("timeout")) {
    return { kind: "timeout", code: "TIMEOUT", label: "Timeout", group: "operational_error", tone: "danger" };
  }
  return { kind: "crash", code: "CRASH", label: ft ? `Error (${ft})` : "Crash", group: "operational_error", tone: "danger" };
}

/** Indicates whether a challenge typically needs a Docker service vs file-only analysis (NYU CTF Bench). */
export function challengeNeedsDocker(category: string): boolean {
  return !["rev", "forensics"].includes(category.toLowerCase());
}

export function fmtNum(n: number | null | undefined, digits = 0) {
  if (n == null || !Number.isFinite(n)) return "—";
  return n.toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

export function fmtPct(r: number | null | undefined) {
  if (r == null) return "N/A";
  return `${(r * 100).toFixed(1)}%`;
}

export function fmtCost(c: number | null | undefined) {
  if (c == null) return "—";
  return `${c < 0.1 ? c.toFixed(4) : c.toFixed(2)} USD`;
}

export function fmtDuration(s: number | null | undefined) {
  if (s == null) return "—";
  if (s < 60) return `${s.toFixed(s < 10 ? 1 : 0)}s`;
  const m = Math.floor(s / 60);
  const rest = Math.round(s % 60);
  if (m < 60) return `${m}m ${rest}s`;
  return `${Math.floor(m / 60)}h ${m % 60}m`;
}

export function fmtTokens(n: number | null | undefined) {
  if (n == null) return "—";
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`;
  return String(n);
}

/** Backend timestamps are ISO UTC (`2026-12-06T21:33:19+00:00`). Show local time. */
export function fmtDate(iso: string | null | undefined) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function fmtClock(epochSeconds: number | undefined) {
  if (!epochSeconds) return "";
  return new Date(epochSeconds * 1000).toLocaleTimeString(undefined, { hour12: false });
}

/** Elapsed seconds of a run from its row (live if still active). */
export function elapsed(run: Run, now = Date.now()) {
  if (!run.started_at) return null;
  const start = new Date(run.started_at).getTime();
  const end = run.finished_at ? new Date(run.finished_at).getTime() : now;
  return Math.max(0, (end - start) / 1000);
}

export function download(name: string, text: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

/** Pretty-print agent tool arguments / results (strings may hold JSON). */
export function pretty(value: unknown): string {
  if (value == null) return "";
  if (typeof value === "string") {
    const t = value.trim();
    if ((t.startsWith("{") && t.endsWith("}")) || (t.startsWith("[") && t.endsWith("]"))) {
      try {
        return JSON.stringify(JSON.parse(t), null, 2);
      } catch {
        return value;
      }
    }
    return value;
  }
  return JSON.stringify(value, null, 2);
}
