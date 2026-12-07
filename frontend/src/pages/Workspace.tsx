import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import {
  ACTIVE_STATES,
  CANCELLABLE_STATES,
  type Challenge,
  type Health,
  type ModelsInfo,
  type Run,
} from "../api/types";
import { LogDrawer } from "../components/LogDrawer";
import { Select } from "../components/Select";
import { Trace, type ChatFilter, type TraceMode } from "../components/Trace";
import { Dot, Icon, Segmented, Spinner } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useRunStream } from "../hooks/useRunStream";
import {
  challengeNeedsDocker,
  download,
  elapsed,
  fmtCost,
  fmtDate,
  fmtDuration,
  fmtTokens,
  outcomeOf,
} from "../lib/format";
import { splitVars } from "../lib/motion";
import { buildTrace, transcriptOf } from "../lib/trace";

type ListFilter = "all" | "matched" | "failed" | "active";

function useNow(active: boolean) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [active]);
  return now;
}

/** 5-stage Lifecycle Stepper (Visibility of System Status). */
function LifecycleStepper({ run }: { run: Run }) {
  const terminalLabel =
    run.state === "failed" ? "Failed" : run.state === "cancelled" ? "Cancelled" : "Finished";
  const steps = [
    { key: "queued", label: "Queued" },
    { key: "preparing", label: "Preparing (Docker)" },
    { key: "running", label: "Running (Agent)" },
    { key: "cleaning", label: "Cleaning" },
    { key: "done", label: terminalLabel },
  ] as const;

  const isFinal = ["finished", "failed", "cancelled"].includes(run.state);
  const currentIdx = isFinal ? 4 : steps.findIndex((s) => s.key === run.state);

  return (
    <ol className="stepper" aria-label="Run lifecycle">
      {steps.map((s, i) => {
        const isTerminal = i === 4 && isFinal;
        const done = i < currentIdx || (isTerminal && run.state === "finished");
        const active = i === currentIdx && !isFinal;
        const failed = isTerminal && run.state === "failed";
        const cancelled = isTerminal && run.state === "cancelled";
        const cls = [
          "stepper__item",
          done ? "is-done" : "",
          active ? "is-active" : "",
          failed ? "is-failed" : "",
          cancelled ? "is-cancelled" : "",
        ]
          .filter(Boolean)
          .join(" ");
        return (
          <li key={s.key} className={cls}>
            <span className="stepper__dot">
              {active ? <Dot tone="active" pulse /> : done ? "✓" : failed ? "!" : i + 1}
            </span>
            <span className="stepper__label">{s.label}</span>
          </li>
        );
      })}
    </ol>
  );
}

export function Workspace({
  runId,
  readOnly = false,
  openRun,
  challenges,
  models,
  health,
  refreshKey,
}: {
  runId: number | null;
  readOnly?: boolean;
  openRun: (id: number | null, replay?: boolean) => void;
  challenges: Challenge[];
  models: ModelsInfo | null;
  health: Health | null;
  refreshKey: number;
}) {
  // ---- collapsible Gemini-style left sidebar (always collapses cleanly when landing on Start or selecting a Run) ----
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [listFilter, setListFilter] = useState<ListFilter>("all");
  const [filterMenuOpen, setFilterMenuOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const searchInputRef = useRef<HTMLInputElement>(null);

  // Smooth fade-out beat when switching between Runs or exiting a Run back to Start Screen
  const [shownRunId, setShownRunId] = useState<number | null>(runId);
  const [canvasFading, setCanvasFading] = useState(false);
  const runSwitchTimer = useRef<number | null>(null);

  useEffect(() => {
    if (runId === shownRunId) return;
    if (runSwitchTimer.current != null) {
      window.clearTimeout(runSwitchTimer.current);
      runSwitchTimer.current = null;
    }
    const reduced =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      setCanvasFading(false);
      setShownRunId(runId);
      return;
    }
    setCanvasFading(true);
    runSwitchTimer.current = window.setTimeout(() => {
      runSwitchTimer.current = null;
      setShownRunId(runId);
      setCanvasFading(false);
    }, 200);
  }, [runId, shownRunId]);

  useEffect(() => {
    return () => {
      if (runSwitchTimer.current != null) window.clearTimeout(runSwitchTimer.current);
    };
  }, []);

  // Auto-collapse sidebar whenever switching to Start Screen or opening/selecting a Run
  useEffect(() => {
    setSidebarOpen(false);
    setSettingsOpen(false);
  }, [runId]);

  // ---- run configuration (POST /runs body) ----
  const [challengeId, setChallengeId] = useState("");
  const [model, setModel] = useState("");
  const [rounds, setRounds] = useState("");
  const [cost, setCost] = useState("");
  const [label, setLabel] = useState("");
  const [starting, setStarting] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const [mode, setMode] = useState<TraceMode>("Chat View");
  const [filter, setFilter] = useState<ChatFilter>("All");

  useEffect(() => {
    if (!challengeId && challenges.length) setChallengeId(challenges[0].id);
  }, [challenges, challengeId]);
  useEffect(() => {
    if (models && !model) {
      setModel(models.default);
      setRounds(String(models.default_max_rounds));
      setCost(models.default_max_cost.toFixed(2));
    }
  }, [models, model]);

  useEffect(() => {
    if (searchOpen) {
      setTimeout(() => searchInputRef.current?.focus(), 40);
    }
  }, [searchOpen]);

  // ---- sidebar CTF sessions list (GET /runs) ----
  const runsListQuery = useApi(() => api.listRuns({ limit: 100, offset: 0 }), [refreshKey, runId]);

  // ---- selected run ----
  const runQuery = useApi(() => (shownRunId ? api.getRun(shownRunId) : Promise.resolve(null)), [shownRunId]);
  const run = runQuery.data && runQuery.data.id === shownRunId ? runQuery.data : null;
  const active = !!run && ACTIVE_STATES.includes(run.state);
  const cancellable = !!run && CANCELLABLE_STATES.includes(run.state);

  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => {
      runQuery.reload();
      runsListQuery.reload();
    }, 2000);
    return () => clearInterval(t);
  }, [active, runQuery.reload, runsListQuery.reload]);

  useEffect(() => {
    if (!run) return;
    setChallengeId(run.challenge_id);
    setModel(run.model);
    setRounds(String(run.max_rounds));
    setCost(run.max_cost.toFixed(2));
    setLabel(run.label ?? "");
    setMode("Chat View");
    setFilter("All");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run?.id]);

  const { entries, status: streamStatus } = useRunStream(run ? run.id : null, (final) => {
    runQuery.setData(final);
    runsListQuery.reload();
  });
  const { items, telemetry } = useMemo(() => buildTrace(entries), [entries]);
  const now = useNow(active);

  // Redacted Raw Log (GET /runs/{id}/log)
  const [rawState, setRawState] = useState<"idle" | "loading" | "missing" | "ready">("idle");
  const [rawLog, setRawLog] = useState<Record<string, unknown> | null>(null);
  const [transcript, setTranscript] = useState<ReturnType<typeof transcriptOf>>([]);

  useEffect(() => {
    setRawLog(null);
    setTranscript([]);
    setRawState("idle");
  }, [shownRunId]);

  useEffect(() => {
    if (mode !== "Redacted Raw Log" || !run || rawState === "ready" || rawState === "loading") return;
    if (!run.log_path) {
      setRawState("missing");
      return;
    }
    setRawState("loading");
    api
      .getRunLog(run.id)
      .then((log) => {
        setRawLog(log);
        setTranscript(transcriptOf(log));
        setRawState("ready");
      })
      .catch(() => setRawState("missing"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, run?.id, run?.log_path]);

  // Filtered sidebar runs
  const sidebarRuns = useMemo(() => {
    const list = runsListQuery.data?.items ?? [];
    const q = searchQuery.trim().toLowerCase();
    return list.filter((r) => {
      const out = outcomeOf(r);
      if (listFilter === "matched" && out.kind !== "matched") return false;
      if (listFilter === "active" && out.group !== "active") return false;
      if (listFilter === "failed" && out.group !== "solving_failure" && out.group !== "operational_error") {
        return false;
      }
      if (!q) return true;
      const ch = challenges.find((c) => c.id === r.challenge_id);
      const hay = `#${r.id} ${r.challenge_id} ${ch?.name ?? ""} ${r.category ?? ""} ${r.label ?? ""} ${r.model} ${out.code}`.toLowerCase();
      return hay.includes(q);
    });
  }, [runsListQuery.data, searchQuery, listFilter, challenges]);

  const challenge = challenges.find((c) => c.id === challengeId);
  const runChallenge = run ? challenges.find((c) => c.id === run.challenge_id) : undefined;
  const needsDocker = challenge ? challengeNeedsDocker(challenge.category) : false;

  const start = async () => {
    if (!challengeId) return;
    setStarting(true);
    setFormError(null);
    try {
      const created = await api.createRun({
        challenge_id: challengeId,
        model: model || undefined,
        max_rounds: Number(rounds) || undefined,
        max_cost: Number(cost) || undefined,
        label: label.trim() || undefined,
      });
      setSettingsOpen(false);
      openRun(created.id, false);
    } catch (e) {
      setFormError((e as Error).message);
    } finally {
      setStarting(false);
    }
  };

  const stop = async () => {
    if (!run) return;
    setStopping(true);
    setFormError(null);
    try {
      runQuery.setData(await api.cancelRun(run.id));
      runsListQuery.reload();
    } catch (e) {
      setFormError((e as Error).message);
    } finally {
      setStopping(false);
    }
  };

  const exportLog = () => {
    if (!run) return;
    if (run.log_path) {
      const a = document.createElement("a");
      a.href = api.logUrl(run.id);
      a.download = `run-${run.id}-log.json`;
      a.click();
      return;
    }
    download(
      `run-${run.id}-stream.json`,
      JSON.stringify({ run_id: run.id, challenge: run.challenge_id, events: entries }, null, 2),
      "application/json",
    );
  };

  const openSearchFromRail = () => {
    setSidebarOpen(true);
    setSearchOpen(true);
  };

  const toggleSettingsFromStart = () => {
    if (sidebarOpen && settingsOpen) {
      setSidebarOpen(false);
      setSettingsOpen(false);
    } else {
      setSidebarOpen(true);
      setSettingsOpen(true);
    }
  };

  const [logSettled, setLogSettled] = useState(false);

  // Gate System Log display until upper stream finishes loading & fades in
  useEffect(() => {
    setLogSettled(false);
    if (!shownRunId) return;
    const t = window.setTimeout(() => setLogSettled(true), 420);
    return () => window.clearTimeout(t);
  }, [shownRunId]);

  const upperLoading =
    !run ||
    streamStatus === "connecting" ||
    (!active && streamStatus !== "done" && streamStatus !== "error") ||
    !logSettled;

  // ---- live telemetry derived from record + SSE ----
  const rec = run?.record ?? null;
  const shownRound = rec?.rounds ?? telemetry.round;
  const shownTools = rec?.tool_calls ?? telemetry.toolCalls;
  const shownCost = rec?.estimated_cost ?? telemetry.cost;
  const shownDuration = rec?.duration_seconds ?? (run ? elapsed(run, now) : null);
  const tokens = rec?.token_usage?.total_tokens;
  const outcome = run ? outcomeOf(run) : null;
  const isReplay = !!run && !active && (readOnly || true);

  return (
    <main className={`workspace ${sidebarOpen ? "" : "workspace--collapsed"}`}>
      {/* Persistent Sidebar Shell: glides smoothly left↔right with zero border line */}
      <div
        className={`sidebar-shell stagger-l ${sidebarOpen ? "is-open" : "is-collapsed"}`}
        style={splitVars(-22, 0, 520)}
      >
        {/* Collapsed Icon Rail — seamlessly white */}
        <aside
          className="rail"
          aria-label="Collapsed sidebar"
          aria-hidden={sidebarOpen}
        >
          <button
            className="rail__btn"
            tabIndex={sidebarOpen ? -1 : 0}
            onClick={() => setSidebarOpen(true)}
            aria-label="Expand sidebar"
            title="Expand sidebar"
          >
            <Icon name="sidebar" size={17} />
          </button>
          <button
            className="rail__btn"
            tabIndex={sidebarOpen ? -1 : 0}
            onClick={() => openRun(null)}
            aria-label="New run"
            title="New run"
          >
            <Icon name="plus" size={17} />
          </button>
          <button
            className="rail__btn"
            tabIndex={sidebarOpen ? -1 : 0}
            onClick={openSearchFromRail}
            aria-label="Search runs"
            title="Search runs"
          >
            <Icon name="search" size={16} />
          </button>
          {cancellable && (
            <button
              className="rail__btn rail__btn--danger"
              tabIndex={sidebarOpen ? -1 : 0}
              onClick={stop}
              disabled={stopping}
              aria-label="Cancel active run"
              title="Cancel active run"
            >
              <Icon name="stop" size={15} />
            </button>
          )}
        </aside>

        {/* Expanded Gemini-Style Left Sidebar */}
        <aside
          className="inspector"
          aria-label="Workspace sidebar"
          aria-hidden={!sidebarOpen}
        >
          <div className="inspector__sticky">
            {/* Top pinned header: Title + Search + Collapse */}
            <div className="inspector__bar">
              <span className="inspector__title">Sessions</span>
              <div className="inspector__bar-tools">
                <button
                  className={`icon-btn ${searchOpen ? "is-active" : ""}`}
                  onClick={() => {
                    setSearchOpen((v) => !v);
                    if (searchOpen) setSearchQuery("");
                  }}
                  aria-label="Search CTF runs"
                  title="Search runs"
                >
                  <Icon name="search" size={15} />
                </button>
                <button
                  className="icon-btn"
                  onClick={() => setSidebarOpen(false)}
                  aria-label="Collapse sidebar"
                  title="Collapse sidebar"
                >
                  <Icon name="sidebar" size={15} />
                </button>
              </div>
            </div>

            {searchOpen && (
              <div className="sidebar-search">
                <Icon name="search" size={13} />
                <input
                  ref={searchInputRef}
                  type="text"
                  placeholder="Search challenge, label, #id…"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                />
                {searchQuery && (
                  <button
                    className="sidebar-search__clear"
                    onClick={() => setSearchQuery("")}
                    aria-label="Clear search"
                  >
                    <Icon name="x" size={12} />
                  </button>
                )}
              </div>
            )}

            {/* Pinned primary actions (always stay visible while scrolling below) */}
            <div className="sidebar-actions">
              <button
                className={`sidebar-nav-btn ${runId === null ? "is-current" : ""}`}
                onClick={() => openRun(null)}
              >
                <Icon name="plus" size={15} />
                <span>New Run</span>
              </button>
              <button
                className={`sidebar-nav-btn ${settingsOpen ? "is-current" : ""}`}
                onClick={() => setSettingsOpen((v) => !v)}
                aria-expanded={settingsOpen}
              >
                <Icon name="sliders" size={15} />
                <span>Run Parameters</span>
                <span className="sidebar-nav-btn__meta">
                  {rounds || "10"}r · {Number(cost || 10).toFixed(0)} USD
                </span>
              </button>
            </div>
          </div>

          {/* Independently scrollable sidebar area: Run Parameters + All Runs list */}
          <div className="inspector__scroll">
            {settingsOpen && (
              <div className="sidebar-config">
                <label className="label" htmlFor="challenge">
                  Challenge
                </label>
                <Select
                  id="challenge"
                  ariaLabel="Challenge"
                  value={challengeId}
                  disabled={cancellable}
                  onChange={setChallengeId}
                  options={challenges.map((c) => ({
                    value: c.id,
                    label: c.name,
                    meta: c.category,
                  }))}
                />
                {challenge && (
                  <p className="muted-line mono">
                    {needsDocker
                      ? health?.runtime_mode === "compose"
                        ? "Docker service"
                        : "Docker (runtime: none)"
                      : "Binary / file only"}{" "}
                    · {challenge.agent_files.join(", ")}
                  </p>
                )}

                <label className="label" htmlFor="model">
                  Model
                </label>
                <Select
                  id="model"
                  ariaLabel="Model"
                  value={model}
                  disabled={cancellable}
                  onChange={setModel}
                  options={(models?.models ?? []).map((m) => ({ value: m, label: m }))}
                />

                <div className="two">
                  <div>
                    <label className="label" htmlFor="rounds">
                      Max rounds
                    </label>
                    <input
                      id="rounds"
                      type="number"
                      min="1"
                      max="100"
                      disabled={cancellable}
                      value={rounds}
                      onChange={(e) => setRounds(e.target.value)}
                    />
                  </div>
                  <div>
                    <label className="label" htmlFor="cost">
                      Max cost (USD)
                    </label>
                    <input
                      id="cost"
                      type="number"
                      min="0.01"
                      max="100"
                      step="0.01"
                      disabled={cancellable}
                      value={cost}
                      onChange={(e) => setCost(e.target.value)}
                    />
                  </div>
                </div>

                <div className="two">
                  <div>
                    <label className="label" htmlFor="verify-mode">
                      Verify mode
                    </label>
                    <input
                      id="verify-mode"
                      value="remote"
                      readOnly
                      className="input--readonly mono"
                      title="Backend enforces verify_mode=remote via Trusted Verifier"
                    />
                  </div>
                  <div>
                    <label className="label" htmlFor="label">
                      Label
                    </label>
                    <input
                      id="label"
                      maxLength={100}
                      disabled={cancellable}
                      placeholder="Optional"
                      value={label}
                      onChange={(e) => setLabel(e.target.value)}
                    />
                  </div>
                </div>

                <div className="actions">
                  {cancellable ? (
                    <button className="pill pill--cancel" onClick={stop} disabled={stopping}>
                      <Icon name="stop" size={14} />
                      {stopping ? "Cancelling…" : "Cancel Run"}
                    </button>
                  ) : (
                    <button className="pill" onClick={start} disabled={starting || !challengeId || !models}>
                      <Icon name="play" size={14} />
                      {starting ? "Starting…" : "Start Run"}
                    </button>
                  )}
                </div>
                {formError && <p className="form-error">{formError}</p>}
              </div>
            )}

            {cancellable && !settingsOpen && (
              <div className="sidebar-active-bar">
                <button className="pill pill--cancel pill--compact" onClick={stop} disabled={stopping}>
                  <Icon name="stop" size={13} />
                  {stopping ? "Cancelling…" : `Cancel Run #${run?.id}`}
                </button>
              </div>
            )}

            <div className="sidebar-list-head">
              <span>
                {listFilter === "all"
                  ? "All Runs"
                  : listFilter === "matched"
                    ? "Solved"
                    : listFilter === "active"
                      ? "Running"
                      : "Failed / Errors"}
              </span>
              <div className="sidebar-filter-wrap">
                <button
                  className={`icon-btn ${listFilter !== "all" ? "is-active" : ""}`}
                  onClick={() => setFilterMenuOpen((v) => !v)}
                  aria-label="Filter runs"
                  title="Filter runs"
                >
                  <Icon name="filter" size={14} />
                </button>
                {filterMenuOpen && (
                  <>
                    <div className="health__backdrop" onClick={() => setFilterMenuOpen(false)} />
                    <div className="sidebar-filter-menu">
                      {(
                        [
                          ["all", "All Runs"],
                          ["matched", "Matched (Solved)"],
                          ["active", "Running"],
                          ["failed", "Failed / Errors"],
                        ] as [ListFilter, string][]
                      ).map(([k, text]) => (
                        <button
                          key={k}
                          className={listFilter === k ? "is-active" : ""}
                          onClick={() => {
                            setListFilter(k);
                            setFilterMenuOpen(false);
                          }}
                        >
                          {text}
                        </button>
                      ))}
                    </div>
                  </>
                )}
              </div>
            </div>

            <div className="sidebar-list-body">
              {runsListQuery.loading && sidebarRuns.length === 0 ? (
                <p className="sidebar-empty">Loading runs…</p>
              ) : sidebarRuns.length === 0 ? (
                <p className="sidebar-empty">
                  {searchQuery || listFilter !== "all" ? "No matching runs." : "No CTF runs yet."}
                </p>
              ) : (
                <ul className="session-list">
                  {sidebarRuns.map((r) => {
                    const ch = challenges.find((c) => c.id === r.challenge_id);
                    const out = outcomeOf(r);
                    const title = r.label
                      ? `${ch?.name ?? r.challenge_id} · ${r.label}`
                      : (ch?.name ?? r.challenge_id);
                    const isSelected = runId === r.id;
                    return (
                      <li key={r.id}>
                        <button
                          className={`session-item ${isSelected ? "is-selected" : ""}`}
                          onClick={() => {
                            setSidebarOpen(false);
                            setSettingsOpen(false);
                            openRun(r.id, !ACTIVE_STATES.includes(r.state));
                          }}
                          title={`Run #${r.id} · ${r.challenge_id} · ${r.model} · ${out.code}`}
                        >
                          <Dot tone={out.tone} pulse={out.group === "active"} />
                          <span className="session-item__title">{title}</span>
                          <span className="session-item__meta mono">#{r.id}</span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </div>
        </aside>
      </div>

      {/* Right Main Area (fades smoothly for 200ms when switching or exiting a Run) */}
      <div className={`canvas ${canvasFading ? "is-fading-out" : ""}`}>
        {!shownRunId ? (
          <StartScreen
            challenges={challenges}
            challengeId={challengeId}
            setChallengeId={setChallengeId}
            models={models?.models ?? []}
            model={model}
            setModel={setModel}
            starting={starting}
            error={formError}
            settingsActive={sidebarOpen && settingsOpen}
            onStart={start}
            onToggleSettings={toggleSettingsFromStart}
          />
        ) : !run ? (
          <div className="canvas__center">
            {runQuery.error ? (
              <>
                <p>Run #{shownRunId} could not be loaded.</p>
                <p className="muted">{runQuery.error.message}</p>
                <button className="link" onClick={() => openRun(null)}>
                  Back to start screen ›
                </button>
              </>
            ) : (
              <Spinner />
            )}
          </div>
        ) : (
          <div key={`run-view-${run.id}`} className="run-view">
            <div className="run-view__body">
              <div className="canvas__head">
                <div>
                  <div className="canvas__title-row">
                    <h1>{runChallenge?.name ?? run.challenge_id}</h1>
                    {outcome && (
                      <span className={`outcome-pill outcome-pill--${outcome.tone}`}>{outcome.code}</span>
                    )}
                    {isReplay && <span className="replay-chip">Read-only Replay</span>}
                    {active && (
                      <span className="live-chip">
                        <Dot tone="active" pulse />
                        {streamStatus === "connecting" ? "Reconnecting SSE…" : "Live SSE"}
                      </span>
                    )}
                  </div>
                  <p>
                    Run #{run.id} · {run.challenge_id} ({run.category ?? runChallenge?.category ?? "—"}) ·{" "}
                    {run.model} · Runtime: <span className="mono">{run.runtime_state ?? "—"}</span> ·{" "}
                    {fmtDate(run.created_at)}
                  </p>
                </div>
                <div className="canvas__tools">
                  {cancellable && (
                    <button className="pill pill--small pill--cancel" onClick={stop} disabled={stopping}>
                      <Icon name="stop" size={13} />
                      {stopping ? "Cancelling…" : "Cancel Run"}
                    </button>
                  )}
                  <Segmented
                    options={["Chat View", "Redacted Raw Log"]}
                    value={mode}
                    onChange={(v) => setMode(v as TraceMode)}
                  />
                  <button
                    className="icon-btn"
                    onClick={exportLog}
                    aria-label="Download redacted JSON log"
                    title="Download redacted JSON log"
                  >
                    <Icon name="download" />
                  </button>
                </div>
              </div>

              <div className="status-strip">
                <LifecycleStepper run={run} />
                <div className="telemetry" aria-label="Live telemetry">
                  <div>
                    <span>Round</span>
                    <strong>
                      {shownRound}
                      <small>/{run.max_rounds}</small>
                    </strong>
                  </div>
                  <div>
                    <span>Tool calls</span>
                    <strong>{shownTools}</strong>
                  </div>
                  <div>
                    <span>Duration</span>
                    <strong>{fmtDuration(shownDuration)}</strong>
                  </div>
                  <div>
                    <span>Tokens</span>
                    <strong>{tokens != null ? fmtTokens(tokens) : "—"}</strong>
                  </div>
                  <div>
                    <span>Est. Cost</span>
                    <strong>{fmtCost(shownCost)}</strong>
                  </div>
                </div>
              </div>

              <div className="trace-shell">
                <Trace
                  run={run}
                  items={items}
                  mode={mode}
                  filter={filter}
                  setFilter={setFilter}
                  live={active}
                  rawLog={rawLog}
                  transcript={transcript}
                  rawState={rawState}
                />
                <div className="trace-fade" aria-hidden="true" />
              </div>
            </div>
            <LogDrawer entries={entries} live={active} loading={upperLoading} sidebarOpen={sidebarOpen} />
          </div>
        )}
      </div>
    </main>
  );
}

/**
 * Serene, Gemini-inspired Start Screen.
 * Identical whether history/logs exist or not — completely free of batch or log clutter.
 */
function StartScreen({
  challenges,
  challengeId,
  setChallengeId,
  models,
  model,
  setModel,
  starting,
  error,
  settingsActive,
  onStart,
  onToggleSettings,
}: {
  challenges: Challenge[];
  challengeId: string;
  setChallengeId: (id: string) => void;
  models: string[];
  model: string;
  setModel: (m: string) => void;
  starting: boolean;
  error: string | null;
  settingsActive: boolean;
  onStart: () => void;
  onToggleSettings: () => void;
}) {
  const activeChallenge = challenges.find((c) => c.id === challengeId);

  return (
    <div className="start-screen">
      <div className="start-screen__inner">
        <h1 className="stagger-l" style={splitVars(-32, 40, 420)}>
          Where should we start?
        </h1>
        <p className="start-screen__sub stagger-r" style={splitVars(32, 110, 560)}>
          {activeChallenge
            ? `${activeChallenge.name} (${activeChallenge.category}) — ${activeChallenge.description}`
            : "Select a NYU CTF Bench challenge and launch an autonomous agent run."}
        </p>

        <div className="launcher stagger-l" style={splitVars(-28, 190, 720)}>
          <button
            className={`launcher__plus ${settingsActive ? "is-active" : ""}`}
            onClick={onToggleSettings}
            aria-expanded={settingsActive}
            aria-label={settingsActive ? "Hide run parameters" : "Show run parameters"}
            title={settingsActive ? "Hide run parameters sidebar" : "Adjust max rounds, max cost & label"}
          >
            <Icon name="sliders" size={15} />
          </button>

          <Select
            ariaLabel="Quick challenge selector"
            variant="launcher"
            value={challengeId}
            placeholder="Loading challenges…"
            onChange={setChallengeId}
            options={challenges.map((c) => ({
              value: c.id,
              label: `${c.name} · ${c.id}`,
              meta: c.category,
            }))}
          />

          <Select
            ariaLabel="Quick model selector"
            variant="launcher-model"
            value={model}
            onChange={setModel}
            options={models.map((m) => ({ value: m, label: m }))}
          />

          <button
            className="launcher__go"
            onClick={onStart}
            disabled={starting || !challengeId || models.length === 0}
            aria-label="Start Run"
            title="Start Run"
          >
            {starting ? <Spinner /> : <Icon name="arrowRight" size={16} />}
          </button>
        </div>

        <div className="start-pills stagger-r" style={splitVars(28, 280, 880)}>
          {challenges.map((c) => (
            <button
              key={c.id}
              className={`start-pill ${c.id === challengeId ? "is-active" : ""}`}
              onClick={() => setChallengeId(c.id)}
            >
              <span>{c.name}</span>
              <em className="mono">{c.category}</em>
            </button>
          ))}
        </div>

        {error && <p className="form-error">{error}</p>}
      </div>
    </div>
  );
}
