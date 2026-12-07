import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import { ACTIVE_STATES, ALL_STATES, type Batch, type Challenge, type Run } from "../api/types";
import { Select } from "../components/Select";
import { Icon, Spinner, Status } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { elapsed, fmtCost, fmtDate, fmtDuration, outcomeOf, type OutcomeKind } from "../lib/format";
import { splitVars } from "../lib/motion";

const OUTCOME_OPTIONS: { value: OutcomeKind | ""; label: string }[] = [
  { value: "", label: "Outcome: All" },
  { value: "matched", label: "MATCHED (Solved)" },
  { value: "wrong_flag", label: "WRONG_FLAG (Solving fail)" },
  { value: "no_flag", label: "NO_FLAG (Solving fail)" },
  { value: "checker_error", label: "CHECKER_ERROR (Op. error)" },
  { value: "timeout", label: "TIMEOUT (Op. error)" },
  { value: "crash", label: "CRASH (Op. error)" },
  { value: "cancelled", label: "CANCELLED" },
  { value: "running", label: "RUNNING / ACTIVE" },
];

export function History({
  challenges,
  onBatch,
  inspect,
  openDashboardBatch,
  refreshKey,
}: {
  challenges: Challenge[];
  onBatch: () => void;
  inspect: (run: Run) => void;
  openDashboardBatch: (batchId: number) => void;
  refreshKey: number;
}) {
  const [challengeFilter, setChallengeFilter] = useState("");
  const [stateFilter, setStateFilter] = useState("");
  const [outcomeFilter, setOutcomeFilter] = useState<OutcomeKind | "">("");
  const [batchFilter, setBatchFilter] = useState("");
  const [limit, setLimit] = useState(20);
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    setOffset(0);
  }, [challengeFilter, stateFilter, outcomeFilter, batchFilter, limit]);

  // Discover all batch IDs from recent runs
  const allMeta = useApi(() => api.listRuns({ limit: 500, offset: 0 }), [refreshKey]);
  const batchIds = useMemo(() => {
    const set = new Set<number>();
    for (const r of allMeta.data?.items ?? []) {
      if (r.batch_id != null) set.add(r.batch_id);
    }
    return Array.from(set).sort((a, b) => b - a);
  }, [allMeta.data]);

  // Load metadata for up to the 6 latest batches (GET /batches/{id})
  const [batches, setBatches] = useState<Batch[]>([]);
  useEffect(() => {
    let cancelled = false;
    const targetIds = batchIds.slice(0, 6);
    if (targetIds.length === 0) {
      setBatches([]);
      return;
    }
    Promise.all(targetIds.map((id) => api.getBatch(id).catch(() => null))).then((list) => {
      if (!cancelled) setBatches(list.filter((b): b is Batch => b !== null));
    });
    return () => {
      cancelled = true;
    };
  }, [batchIds, refreshKey]);

  const runsQuery = useApi(
    () =>
      api.listRuns({
        challenge_id: challengeFilter || undefined,
        state: stateFilter || undefined,
        batch_id: batchFilter ? Number(batchFilter) : undefined,
        limit: outcomeFilter ? 500 : limit,
        offset: outcomeFilter ? 0 : offset,
      }),
    [challengeFilter, stateFilter, batchFilter, outcomeFilter, limit, offset, refreshKey],
  );

  // Auto-poll while any run is active
  const hasActive = useMemo(
    () => (runsQuery.data?.items ?? []).some((r) => ACTIVE_STATES.includes(r.state)),
    [runsQuery.data],
  );
  useEffect(() => {
    if (!hasActive) return;
    const t = setInterval(() => {
      runsQuery.reload();
      allMeta.reload();
    }, 3500);
    return () => clearInterval(t);
  }, [hasActive, runsQuery.reload, allMeta.reload]);

  const refreshAll = () => {
    runsQuery.reload();
    allMeta.reload();
  };

  const filteredItems = useMemo(() => {
    const items = runsQuery.data?.items ?? [];
    if (!outcomeFilter) return items;
    return items.filter((r) => outcomeOf(r).kind === outcomeFilter);
  }, [runsQuery.data, outcomeFilter]);

  const totalRuns = outcomeFilter ? filteredItems.length : (runsQuery.data?.total ?? 0);
  const visibleRows = outcomeFilter ? filteredItems.slice(offset, offset + limit) : filteredItems;
  const startIdx = totalRuns === 0 ? 0 : offset + 1;
  const endIdx = Math.min(totalRuns, offset + visibleRows.length);

  return (
    <main className="dash">
      <header className="dash__head">
        <div>
          <h1 className="stagger-l" style={splitVars(-28, 0, 360)}>
            History &amp; Batches
          </h1>
          <p className="stagger-r" style={splitVars(24, 40, 400)}>
            Manage single runs, launch multi-challenge batches, and inspect historical replays.
          </p>
        </div>
        <div className="dash__actions stagger-r" style={splitVars(24, 45, 390)}>
          <button className="pill pill--small" onClick={onBatch}>
            + New Batch
          </button>
        </div>
      </header>

      {/* Batch Experiment Plans — medium pace below header */}
      {batches.length > 0 && (
        <section className="batches-sec">
          <div className="between">
            <h2 className="stagger-l" style={splitVars(-24, 105, 560)}>
              Recent Batches
            </h2>
            {batchFilter && (
              <button
                className="link stagger-r"
                style={splitVars(20, 140, 560)}
                onClick={() => setBatchFilter("")}
              >
                Clear batch filter
              </button>
            )}
          </div>
          <div className="batch-grid">
            {batches.map((b, idx) => {
              const total = b.runs.length;
              const matched = b.runs.filter((r) => r.verification === "matched").length;
              const activeCount = ACTIVE_STATES.reduce((s, k) => s + (b.by_state[k] ?? 0), 0);
              const selected = batchFilter === String(b.id);
              const frameLeft = idx % 2 === 0;
              const base = 145 + idx * 65;
              return (
                <div
                  key={b.id}
                  className={`batch-tile ${frameLeft ? "stagger-l" : "stagger-r"} ${selected ? "is-selected" : ""}`}
                  style={splitVars(frameLeft ? -22 : 22, base, 600)}
                >
                  <div
                    className={`between ${frameLeft ? "stagger-r" : "stagger-l"}`}
                    style={splitVars(frameLeft ? 18 : -18, base + 55, 620)}
                  >
                    <strong className="mono">Batch #{b.id}</strong>
                    <span className="muted small-caption">{fmtDate(b.created_at)}</span>
                  </div>
                  <p
                    className={`batch-tile__note ${frameLeft ? "stagger-l" : "stagger-r"}`}
                    style={splitVars(frameLeft ? -18 : 18, base + 105, 650)}
                  >
                    {b.note || "Experiment plan"}
                  </p>
                  <p
                    className={`batch-tile__meta ${frameLeft ? "stagger-r" : "stagger-l"}`}
                    style={splitVars(frameLeft ? 16 : -16, base + 155, 680)}
                  >
                    {total} runs · {matched} matched
                    {activeCount > 0 ? ` · ${activeCount} active` : ""}
                  </p>
                  <div
                    className={`batch-tile__actions ${frameLeft ? "stagger-l" : "stagger-r"}`}
                    style={splitVars(frameLeft ? -16 : 16, base + 205, 710)}
                  >
                    <button
                      className="link"
                      onClick={() => setBatchFilter(selected ? "" : String(b.id))}
                    >
                      {selected ? "Showing runs" : "Filter runs"}
                    </button>
                    <button className="link" onClick={() => openDashboardBatch(b.id)}>
                      View stats ›
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* Single & Batch Runs Table — progressively slower down the rows */}
      <section className="history">
        <div className="between history__head">
          <h2 className="stagger-l" style={splitVars(-26, 200, 740)}>
            Run History
          </h2>
          <div className="filters">
            <div className="stagger-r" style={splitVars(18, 215, 740)}>
              <Select
                ariaLabel="Filter by challenge"
                variant="filter"
                value={challengeFilter}
                onChange={setChallengeFilter}
                options={[
                  { value: "", label: "Challenge: All" },
                  ...challenges.map((c) => ({ value: c.id, label: c.name, meta: c.category })),
                ]}
              />
            </div>
            <div className="stagger-l" style={splitVars(-18, 255, 750)}>
              <Select
                ariaLabel="Filter by outcome"
                variant="filter"
                value={outcomeFilter}
                onChange={(v) => setOutcomeFilter(v as OutcomeKind | "")}
                options={OUTCOME_OPTIONS}
              />
            </div>
            <div className="stagger-r" style={splitVars(18, 295, 760)}>
              <Select
                ariaLabel="Filter by status"
                variant="filter"
                value={stateFilter}
                onChange={setStateFilter}
                options={[
                  { value: "", label: "Status: All" },
                  ...ALL_STATES.map((s) => ({ value: s, label: s })),
                ]}
              />
            </div>
            <div className="stagger-l" style={splitVars(-18, 335, 770)}>
              <Select
                ariaLabel="Filter by batch"
                variant="filter"
                value={batchFilter}
                onChange={setBatchFilter}
                options={[
                  { value: "", label: "Batch: All" },
                  ...batchIds.map((id) => ({ value: String(id), label: `Batch #${id}` })),
                ]}
              />
            </div>
            <button
              className="icon-btn stagger-r"
              style={splitVars(16, 375, 780)}
              aria-label="Refresh"
              title="Refresh"
              onClick={refreshAll}
            >
              <Icon name="refresh" />
            </button>
          </div>
        </div>

        {runsQuery.error && <p className="form-error">Could not load runs: {runsQuery.error.message}</p>}

        <div className="table-wrap stagger-fade" style={splitVars(0, 240, 760)}>
          <table>
            <thead>
              <tr className="stagger-l" style={splitVars(-22, 280, 780)}>
                <th>Run ID</th>
                <th>Challenge</th>
                <th>Model</th>
                <th>Status</th>
                <th>Outcome</th>
                <th>Rounds</th>
                <th>Cost</th>
                <th>Duration</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {runsQuery.loading && visibleRows.length === 0 && (
                <tr>
                  <td colSpan={9} className="empty">
                    <Spinner />
                  </td>
                </tr>
              )}
              {visibleRows.map((r, idx) => {
                const c = challenges.find((x) => x.id === r.challenge_id);
                const out = outcomeOf(r);
                const dur = r.record?.duration_seconds ?? elapsed(r);
                // Progressively slower down each row (810ms -> 1125ms)
                const animateRow = idx < 8;
                const fromRight = idx % 2 === 0;
                const rowCls = animateRow ? (fromRight ? "stagger-r" : "stagger-l") : undefined;
                const rowStyle = animateRow
                  ? splitVars(fromRight ? 24 : -24, 325 + idx * 55, 810 + idx * 45)
                  : undefined;
                return (
                  <tr key={r.id} className={rowCls} style={rowStyle} onClick={() => inspect(r)}>
                    <td className="mono">
                      #{r.id}
                      {r.batch_id != null && <span className="muted"> B{r.batch_id}</span>}
                    </td>
                    <td>
                      <span className="cell-title">{c?.name ?? r.challenge_id}</span>
                      <span className="cell-sub">
                        {r.category ?? c?.category ?? "—"} · Attempt #{r.attempt}
                      </span>
                    </td>
                    <td className="mono">{r.model}</td>
                    <td>
                      <Status value={r.state} />
                    </td>
                    <td>
                      <span className={`outcome-pill outcome-pill--${out.tone}`}>{out.code}</span>
                    </td>
                    <td>
                      {r.record?.rounds ?? "—"}
                      <span className="muted">/{r.max_rounds}</span>
                    </td>
                    <td>{fmtCost(r.record?.estimated_cost)}</td>
                    <td>{fmtDuration(dur)}</td>
                    <td className="right">
                      <button
                        className="link"
                        onClick={(e) => {
                          e.stopPropagation();
                          inspect(r);
                        }}
                      >
                        Replay ›
                      </button>
                    </td>
                  </tr>
                );
              })}
              {!runsQuery.loading && visibleRows.length === 0 && (
                <tr>
                  <td colSpan={9} className="empty">
                    No runs match these filters.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        <div className="pager">
          <span className="stagger-l" style={splitVars(-20, 480, 1020)}>
            Showing {startIdx}–{endIdx} of {totalRuns}
          </span>
          <div className="stagger-r" style={splitVars(20, 530, 1020)}>
            <span>
              Rows per page{" "}
              <Select
                ariaLabel="Rows per page"
                variant="filter"
                value={String(limit)}
                onChange={(v) => setLimit(Number(v))}
                options={[
                  { value: "20", label: "20" },
                  { value: "50", label: "50" },
                  { value: "100", label: "100" },
                ]}
              />
            </span>
            <button
              className="link"
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - limit))}
            >
              Previous
            </button>
            <button
              className="link"
              disabled={offset + limit >= totalRuns}
              onClick={() => setOffset(offset + limit)}
            >
              Next
            </button>
          </div>
        </div>
      </section>
    </main>
  );
}
