import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { Run } from "../api/types";
import { fmtClock, fmtCost, fmtDuration, fmtNum, outcomeOf, pretty } from "../lib/format";
import { argsText, exitCode, resultText, type TraceItem, type TranscriptMessage } from "../lib/trace";
import { Dot, Icon } from "./ui";

export type TraceMode = "Chat View" | "Redacted Raw Log";
export type ChatFilter = "All" | "Tools" | "Flags";

/**
 * Progressive Disclosure: tool observations start collapsed by default showing
 * 1 scannable summary line; clicking expands full arguments + observation.
 */
function ToolStep({ item }: { item: Extract<TraceItem, { type: "tool" }> }) {
  const [open, setOpen] = useState(false);
  const rc = exitCode(item.result);
  const isFlag = item.tool === "check_flag";
  const failed = !!item.error || (rc != null && rc !== 0);
  const statusLabel = !item.done
    ? "Running…"
    : item.error
      ? "Error"
      : rc != null
        ? rc === 0
          ? "Exit 0"
          : `Error · Exit ${rc}`
        : typeof item.result === "string" && item.result.length < 24
          ? item.result
          : "OK";
  const statusTone = !item.done ? "active" : failed ? "danger" : "success";
  const cmd = argsText(item.args);
  const out = item.error ? item.error : resultText(item.result);

  return (
    <div className={`step ${open ? "is-open" : ""}`}>
      <button className="step__row" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="step__icon">
          <Icon name={isFlag ? "flag" : "terminal"} size={15} />
        </span>
        <code>{item.tool}</code>
        {cmd && <span className="step__peek mono">{cmd.split("\n")[0]}</span>}
        <span className={`step__status-text step__status-text--${statusTone} mono`}>
          <Dot tone={statusTone} pulse={!item.done} />
          {statusLabel}
        </span>
        <span className={`chev ${open ? "is-open" : ""}`}>
          <Icon name="chevron" size={14} />
        </span>
      </button>
      {open && (
        <pre className="code">
          {cmd && <span className="code__cmd">$ {cmd.includes("\n") ? pretty(item.args) : cmd}</span>}
          {cmd && out ? "\n\n" : ""}
          {out ? (
            <span className={failed ? "code__err" : ""}>{out}</span>
          ) : !item.done ? (
            <span className="muted">{cmd ? "\n\n" : ""}waiting for observation…</span>
          ) : (
            <span className="muted">(empty output)</span>
          )}
        </pre>
      )}
    </div>
  );
}

/** Final verdict card — strictly reflects Backend Trusted Verifier, never agent's `solved` claim. */
function VerdictCard({ run }: { run: Run }) {
  const [copied, setCopied] = useState(false);
  const [revealed, setRevealed] = useState(false);
  const [loadingFlag, setLoadingFlag] = useState(false);
  const [matchedFlag, setMatchedFlag] = useState<string | null>(null);
  const outcome = outcomeOf(run);

  useEffect(() => {
    setRevealed(false);
    setLoadingFlag(false);
    setMatchedFlag(null);
  }, [run.id, run.verification]);

  async function toggleFlag() {
    if (revealed) {
      setRevealed(false);
      return;
    }
    if (matchedFlag) {
      setRevealed(true);
      return;
    }
    setLoadingFlag(true);
    try {
      const res = await api.getRunFlag(run.id);
      setMatchedFlag(res.flag);
      setRevealed(true);
    } catch {
      /* keep [REDACTED_FLAG] when unavailable */
    } finally {
      setLoadingFlag(false);
    }
  }
  const rec = run.record;
  const tokens = rec?.token_usage?.total_tokens;
  const groupText =
    outcome.group === "solved"
      ? "Verified by Backend Trusted Verifier"
      : outcome.group === "solving_failure"
        ? "Solving failure (Agent finished without matching flag)"
        : "Operational / Runtime outcome";

  return (
    <div className={`verdict verdict--${outcome.tone}`}>
      <div className="verdict__top">
        <span className="verdict__icon">
          <Icon
            name={
              outcome.group === "solved"
                ? "shield"
                : outcome.group === "operational_error"
                  ? "alert"
                  : "flag"
            }
            size={17}
          />
        </span>
        <div className="verdict__head">
          <div className="verdict__title-row">
            <strong>Trusted Verifier Verdict</strong>
            <span className={`outcome-pill outcome-pill--${outcome.tone}`}>{outcome.code}</span>
          </div>
          <p>{groupText}</p>
        </div>
      </div>

      {run.verification === "matched" && (
        <div className="verdict__flag">
          <code>{revealed && matchedFlag ? matchedFlag : "[REDACTED_FLAG]"}</code>
          <div className="verdict__flag-actions">
            <span>
              {revealed && matchedFlag ? "Exact match verified" : "Raw flag redacted by backend"} ·{" "}
              {run.submissions} submission{run.submissions === 1 ? "" : "s"}
            </span>
            {revealed && matchedFlag && (
              <button
                type="button"
                className="verdict__copy"
                onClick={() => {
                  navigator.clipboard?.writeText(matchedFlag);
                  setCopied(true);
                  setTimeout(() => setCopied(false), 1500);
                }}
              >
                {copied ? "Copied" : "Copy"}
              </button>
            )}
            <button type="button" className="verdict__copy" disabled={loadingFlag} onClick={toggleFlag}>
              {loadingFlag ? "Loading…" : revealed && matchedFlag ? "Hide" : "Show flag"}
            </button>
          </div>
        </div>
      )}

      {run.error && <p className="verdict__err mono">{run.error.split("\n")[0]}</p>}

      <div className="verdict__meta">
        <span>{fmtNum(rec?.rounds)} rounds</span>
        <span>{fmtNum(rec?.tool_calls)} tool calls</span>
        {tokens != null && <span>{fmtNum(tokens)} tokens</span>}
        <span>{fmtCost(rec?.estimated_cost)}</span>
        <span>{fmtDuration(rec?.duration_seconds)}</span>
      </div>
    </div>
  );
}

export function Trace({
  run,
  items,
  mode,
  filter,
  setFilter,
  live,
  rawLog,
  transcript,
  rawState,
}: {
  run: Run;
  items: TraceItem[];
  mode: TraceMode;
  filter: ChatFilter;
  setFilter: (f: ChatFilter) => void;
  live: boolean;
  rawLog: Record<string, unknown> | null;
  transcript: TranscriptMessage[];
  rawState: "idle" | "loading" | "missing" | "ready";
}) {
  const ref = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const [rawTab, setRawTab] = useState<"messages" | "json">("messages");

  useEffect(() => {
    const el = ref.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [items.length, mode, filter, transcript.length]);

  const onScroll = () => {
    const el = ref.current;
    if (el) stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  };

  const visible = items.filter((it) => {
    if (filter === "Tools") return it.type === "tool" || it.type === "round";
    if (filter === "Flags")
      return it.type === "flag" || (it.type === "tool" && it.tool === "check_flag") || it.type === "error";
    return true;
  });

  return (
    <div className="trace" ref={ref} onScroll={onScroll}>
      <div className="trace__column">
        {mode === "Redacted Raw Log" ? (
          <div className="raw-log run-fade">
            <div className="between raw-log__head">
              <span className="muted">
                Source: <code className="mono">GET /runs/{run.id}/log</code> (flags &amp; API keys redacted)
              </span>
              <div className="raw-log__tabs">
                <button
                  className={rawTab === "messages" ? "is-active" : ""}
                  onClick={() => setRawTab("messages")}
                >
                  Messages ({transcript.length})
                </button>
                <button className={rawTab === "json" ? "is-active" : ""} onClick={() => setRawTab("json")}>
                  Raw JSON
                </button>
              </div>
            </div>

            {rawState === "loading" ? (
              <p className="trace__empty">Loading redacted log…</p>
            ) : rawState === "missing" ? (
              <p className="trace__empty">
                No JSON log is available for this run yet (generated after the agent finishes).
              </p>
            ) : rawTab === "json" ? (
              <pre className="code">{rawLog ? JSON.stringify(rawLog, null, 2) : "{}"}</pre>
            ) : transcript.length === 0 ? (
              <p className="trace__empty">The redacted log contains no conversation messages.</p>
            ) : (
              transcript.map((m, i) => (
                <div key={i} className={`msg msg--${m.role}`}>
                  <span className="msg__role">{m.role}</span>
                  <pre>{m.text}</pre>
                </div>
              ))
            )}
          </div>
        ) : (
          <div className="run-fade">
            <div className="trace__subbar">
              <div className="bubble bubble--user">
                <p>
                  Solve <code>{run.challenge_id}</code> with <code>{run.model}</code>
                </p>
                <small>
                  max {run.max_rounds} rounds · max {fmtNum(run.max_cost, 2)} USD · verify: remote
                  {run.label ? ` · ${run.label}` : ""}
                </small>
              </div>
              <div className="trace__filters" role="group" aria-label="Filter stream">
                {(["All", "Tools", "Flags"] as ChatFilter[]).map((f) => (
                  <button
                    key={f}
                    className={filter === f ? "is-active" : ""}
                    onClick={() => setFilter(f)}
                  >
                    {f}
                  </button>
                ))}
              </div>
            </div>

            {items.length === 0 && (
              <p className="trace__empty">
                {live ? (
                  <>
                    <Dot tone="active" pulse /> Waiting for agent events… ({run.state})
                  </>
                ) : (
                  "No agent events were recorded for this run."
                )}
              </p>
            )}

            {visible.map((it) => {
              switch (it.type) {
                case "banner":
                  return (
                    <p key={it.key} className="banner mono">
                      run_started · {String(it.data.challenge ?? run.challenge_id)} · verify_mode:{" "}
                      {String(it.data.verify_mode ?? "remote")}
                      {it.data.external_challenge ? " · challenge container managed by backend" : ""}
                    </p>
                  );
                case "round":
                  return (
                    <div key={it.key} className="round">
                      <span>
                        Round {it.round}
                        {it.ts ? ` · ${fmtClock(it.ts)}` : ""}
                      </span>
                    </div>
                  );
                case "tool":
                  return <ToolStep key={it.key} item={it} />;
                case "flag":
                  return (
                    <div
                      key={it.key}
                      className={`flag-card ${it.matched ? "flag-card--ok" : "flag-card--warn"}`}
                    >
                      <span className={`flag-row__icon flag-row__icon--${it.matched ? "success" : "warning"}`}>
                        <Icon name="shield" size={16} />
                      </span>
                      <div className="flag-card__body">
                        <strong>Flag candidate submitted to Backend Trusted Verifier</strong>
                        <span>
                          <code>{it.flag}</code> ·{" "}
                          {it.matched
                            ? "Exact match confirmed"
                            : it.matched === false
                              ? "Did not match expected flag"
                              : "Pending verification"}
                        </span>
                      </div>
                      <span
                        className={`outcome-pill outcome-pill--${it.matched ? "success" : "warning"}`}
                      >
                        {it.matched ? "MATCHED" : "WRONG_FLAG"}
                      </span>
                    </div>
                  );
                case "round_end":
                  return filter === "All" ? (
                    <p key={it.key} className="round-note">
                      Round {it.round} completed
                      {it.cost != null ? ` · Cumulative cost: ${fmtCost(it.cost)}` : ""}
                    </p>
                  ) : null;
                case "error":
                  return (
                    <div key={it.key} className="error-row">
                      <span className="error-row__icon">
                        <Icon name="alert" size={14} />
                      </span>
                      <strong className="error-row__label">
                        {it.event === "run_error" ? "Agent error" : "Verification error"}
                      </strong>
                      <code className="error-row__msg">{it.message}</code>
                    </div>
                  );
                case "finished":
                  return null;
                default:
                  return filter === "All" ? (
                    <p key={it.key} className="banner mono">
                      {it.data.event}
                    </p>
                  ) : null;
              }
            })}

            {live && items.length > 0 && (
              <p className="summary summary--live">
                <Dot tone="active" pulse />
                {run.state === "preparing"
                  ? "Preparing challenge environment (Docker)…"
                  : run.state === "cleaning"
                    ? "Cleaning up challenge container…"
                    : "Agent is reasoning and executing next step…"}
              </p>
            )}

            {!live && <VerdictCard run={run} />}
          </div>
        )}
      </div>
    </div>
  );
}
