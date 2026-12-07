import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import { ACTIVE_STATES, type DatasetIdentity, type Summary } from "../api/types";
import { Select } from "../components/Select";
import { Icon, Segmented, Spinner } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { fmtCost, fmtDuration, fmtNum, fmtPct } from "../lib/format";
import { splitVars } from "../lib/motion";

type ChartTab = "Category" | "Model" | "Challenge";
type Slice = { name: string; count: number; color: string; group: "solving" | "operational" };

function Donut({ slices, total }: { slices: Slice[]; total: number }) {
  const sum = slices.reduce((acc, s) => acc + s.count, 0);
  const r = 52;
  const c = 2 * Math.PI * r;
  let offset = 0;
  const nonZero = slices.filter((s) => s.count > 0);

  return (
    <svg viewBox="0 0 140 140" className="donut" role="img" aria-label="Outcome distribution">
      <g transform="rotate(-90 70 70)">
        {sum === 0 ? (
          <circle cx="70" cy="70" r={r} fill="none" stroke="var(--hair)" strokeWidth="10" />
        ) : (
          nonZero.map((s) => {
            const len = (s.count / sum) * c;
            const gap = nonZero.length > 1 ? Math.min(2, len * 0.4) : 0;
            const el = (
              <circle
                key={s.name}
                cx="70"
                cy="70"
                r={r}
                fill="none"
                stroke={s.color}
                strokeWidth="10"
                strokeDasharray={`${Math.max(0, len - gap)} ${c - Math.max(0, len - gap)}`}
                strokeDashoffset={-offset}
              />
            );
            offset += len;
            return el;
          })
        )}
      </g>
      <text x="70" y="72" textAnchor="middle" className="donut__n">
        {total}
      </text>
      <text x="70" y="90" textAnchor="middle" className="donut__l">
        {total === 1 ? "run" : "runs"}
      </text>
    </svg>
  );
}

export function Dashboard({
  batchId,
  setBatchId,
  dataset,
  openHistory,
  refreshKey,
}: {
  batchId: number | null;
  setBatchId: (id: number | null) => void;
  dataset: DatasetIdentity | null;
  openHistory: () => void;
  refreshKey: number;
}) {
  const [chart, setChart] = useState<ChartTab>("Category");

  const allRunsMeta = useApi(() => api.listRuns({ limit: 500, offset: 0 }), [refreshKey]);
  const batchIds = useMemo(() => {
    const set = new Set<number>();
    if (batchId != null) set.add(batchId);
    for (const r of allRunsMeta.data?.items ?? []) {
      if (r.batch_id != null) set.add(r.batch_id);
    }
    return Array.from(set).sort((a, b) => b - a);
  }, [allRunsMeta.data, batchId]);

  const batchDetail = useApi(
    () => (batchId != null ? api.getBatch(batchId) : Promise.resolve(null)),
    [batchId, refreshKey],
  );
  const statsQuery = useApi(() => api.stats(batchId), [batchId, refreshKey]);

  const hasActive = useMemo(() => {
    const byState = statsQuery.data?.by_state ?? {};
    return ACTIVE_STATES.some((s) => (byState[s] ?? 0) > 0);
  }, [statsQuery.data]);

  useEffect(() => {
    if (!hasActive) return;
    const t = setInterval(() => {
      statsQuery.reload();
      allRunsMeta.reload();
      if (batchId != null) batchDetail.reload();
    }, 4000);
    return () => clearInterval(t);
  }, [hasActive, batchId, statsQuery.reload, allRunsMeta.reload, batchDetail.reload]);

  const stats = statsQuery.data;
  const ov = stats?.evaluation.overall;
  const scoped = batchId != null;

  const matchedCount = scoped ? (ov?.benchmark_matched_runs ?? 0) : (ov?.matched_runs ?? 0);
  const wrongCount = scoped ? (ov?.benchmark_wrong_flag_runs ?? 0) : (ov?.wrong_flag_runs ?? 0);
  const noFlagCount = scoped ? (ov?.benchmark_no_flag_runs ?? 0) : (ov?.no_flag_runs ?? 0);
  const checkerCount = scoped ? (ov?.benchmark_checker_error_runs ?? 0) : (ov?.checker_error_runs ?? 0);
  const missingCount = scoped ? (ov?.benchmark_missing_runs ?? 0) : (ov?.missing_runs ?? 0);
  const opErrorCount = scoped ? (ov?.benchmark_operational_error_runs ?? 0) : (ov?.operational_error_runs ?? 0);

  const avgCost =
    ov?.total_estimated_cost != null && ov.runs > 0 ? ov.total_estimated_cost / ov.runs : null;

  const verifiedDenom = matchedCount + wrongCount;
  // Strictly follow dataset_evaluation/metrics.py contract: both benchmark rates are None (N/A) without a batch scope
  const verifiedRate = scoped ? ov?.verified_only_success_rate : null;

  // Row 1 — 4 Flat KPI Cards (Flow C)
  const kpis = [
    {
      label: "Benchmark Success Rate",
      tooltip:
        "NYU Benchmark Rate = matched / total finalized runs in the selected batch scope (includes wrong_flag, no_flag, checker_error, crash/timeout, and missing). N/A for ad-hoc runs.",
      value: scoped ? fmtPct(ov?.benchmark_success_rate) : "N/A",
      detail: scoped
        ? `${matchedCount} / ${ov?.benchmark_runs ?? 0} benchmark runs`
        : "Select a batch to define benchmark scope",
    },
    {
      label: "Verified-only Success Rate",
      tooltip:
        "Verified-only Rate = matched / (matched + wrong_flag) within the selected batch scope. Displays N/A if no batch is selected or denominator is 0.",
      value: scoped ? fmtPct(verifiedRate) : "N/A",
      detail: !scoped
        ? "Select a batch to define benchmark scope"
        : verifiedDenom > 0
          ? `${matchedCount} matched / ${verifiedDenom} verified`
          : "Denominator = 0 (N/A)",
    },
    {
      label: "Total Runs & Solved",
      tooltip: "Total runs recorded in SQLite and runs confirmed MATCHED by the Backend Trusted Verifier.",
      value: stats ? `${fmtNum(stats.runs_total)} / ${fmtNum(matchedCount)}` : "—",
      detail:
        scoped && stats?.pass_at_k
          ? `Pass@k: ${fmtPct(stats.pass_at_k.overall.rate)} (${stats.pass_at_k.overall.solved}/${stats.pass_at_k.overall.challenges} challenges)`
          : `${stats?.by_state.finished ?? 0} finished · ${stats?.by_state.failed ?? 0} failed`,
    },
    {
      label: "Avg Cost & Duration",
      tooltip: "Average estimated LLM cost (USD) and average wall-clock duration across recorded runs.",
      value: avgCost != null ? fmtCost(avgCost) : "—",
      detail: ov
        ? `${fmtDuration(ov.average_duration_seconds)} avg · ${fmtNum(ov.average_rounds, 1)} rounds · Total ${fmtCost(ov.total_estimated_cost)}`
        : "—",
    },
  ];

  // Outcome Distribution (Solving vs Operational Error taxonomy — theme-aware colors)
  const slices: Slice[] = useMemo(
    () => [
      { name: "MATCHED", count: matchedCount, color: "var(--green)", group: "solving" },
      { name: "WRONG_FLAG", count: wrongCount, color: "var(--amber)", group: "solving" },
      { name: "NO_FLAG", count: noFlagCount, color: "var(--text-3)", group: "solving" },
      { name: "CHECKER_ERROR", count: checkerCount, color: "#e5484d", group: "operational" },
      { name: "CRASH / TIMEOUT", count: opErrorCount, color: "var(--red)", group: "operational" },
      { name: "MISSING / CANCELLED", count: missingCount, color: "var(--input)", group: "operational" },
    ],
    [matchedCount, wrongCount, noFlagCount, checkerCount, opErrorCount, missingCount],
  );
  const outcomeSum = slices.reduce((s, x) => s + x.count, 0);
  const solvingSlices = slices.filter((s) => s.group === "solving");
  const operationalSlices = slices.filter((s) => s.group === "operational");

  // Success Rate by Category / Model / Challenge (Horizontal Bar Chart)
  const barRows = useMemo(() => {
    if (!stats) return [] as { name: string; total: number; matched: number; rate: number }[];
    const source: Record<string, Summary> =
      chart === "Category"
        ? stats.evaluation.by_category
        : chart === "Model"
          ? stats.by_model
          : stats.evaluation.by_challenge;
    return Object.entries(source).map(([name, s]) => {
      const total = scoped ? (s.benchmark_runs ?? s.runs) : s.runs;
      const matched = scoped ? (s.benchmark_matched_runs ?? s.matched_runs) : s.matched_runs;
      const rate = total > 0 ? matched / total : 0;
      return { name, total, matched, rate };
    });
  }, [stats, chart, scoped]);

  const failureMap = (scoped ? ov?.benchmark_failure_types : ov?.failure_types) ?? {};
  const failureEntries = Object.entries(failureMap);

  return (
    <main className="dash">
      <header className="dash__head">
        <div>
          <h1 className="stagger-l" style={splitVars(-28, 0, 360)}>
            Dashboard
          </h1>
          <p className="stagger-r" style={splitVars(24, 40, 400)}>
            {dataset
              ? `${dataset.name ?? "NYU CTF Bench"} ${dataset.source_tag} · ${dataset.split} split`
              : "NYU CTF Bench · development split"}
            {batchDetail.data?.note ? ` · ${batchDetail.data.note}` : ""}
          </p>
        </div>
        <div className="dash__actions">
          <div className="stagger-l" style={splitVars(-18, 30, 380)}>
            <Select
              ariaLabel="Evaluation scope"
              variant="quiet"
              value={batchId == null ? "" : String(batchId)}
              onChange={(v) => setBatchId(v ? Number(v) : null)}
              options={[
                { value: "", label: "All Runs (Ad-hoc)" },
                ...batchIds.map((id) => ({ value: String(id), label: `Batch #${id}` })),
              ]}
            />
          </div>
          <a
            className="pill pill--small pill--export stagger-r"
            style={splitVars(24, 65, 410)}
            href={api.csvUrl(batchId)}
            download="records.csv"
          >
            <Icon name="download" size={14} />
            Export CSV
          </a>
        </div>
      </header>

      {statsQuery.error && (
        <p className="form-error">Could not load statistics: {statsQuery.error.message}</p>
      )}

      {/* Row 1 — Medium pace (560ms -> 680ms) */}
      <section className="kpis kpis--4 stagger-fade" style={splitVars(0, 85, 560)}>
        {kpis.map((k, idx) => {
          const base = 110 + idx * 55;
          const even = idx % 2 === 0;
          return (
            <div key={k.label}>
              <span
                className={`kpi__label ${even ? "stagger-l" : "stagger-r"}`}
                style={splitVars(even ? -22 : 22, base, 560)}
              >
                {k.label}
                <button
                  type="button"
                  className="tip"
                  aria-label={k.tooltip}
                  data-tip={k.tooltip}
                >
                  ?
                </button>
              </span>
              <strong
                className={even ? "stagger-r" : "stagger-l"}
                style={splitVars(even ? 26 : -26, base + 65, 620)}
              >
                {k.value}
              </strong>
              <small
                className={even ? "stagger-l" : "stagger-r"}
                style={splitVars(even ? -20 : 20, base + 130, 680)}
              >
                {k.detail}
              </small>
            </div>
          );
        })}
      </section>

      {/* Row 2 — Progressively slower toward bottom (740ms -> 1020ms) */}
      <section className="charts charts--equal">
        {/* Left: Outcome Distribution */}
        <div className="tile stagger-l" style={splitVars(-26, 220, 740)}>
          <div className="between">
            <div>
              <h2 className="stagger-r" style={splitVars(22, 285, 760)}>
                Outcome Distribution
              </h2>
              <p className="muted small-caption stagger-l" style={splitVars(-20, 345, 790)}>
                Solving outcomes vs. operational errors
              </p>
            </div>
          </div>

          <div className="outcomes outcomes--grouped">
            <div className="stagger-l" style={splitVars(-24, 370, 820)}>
              <Donut
                slices={slices}
                total={scoped ? (ov?.benchmark_runs ?? outcomeSum) : (ov?.runs ?? outcomeSum)}
              />
            </div>
            <div className="outcome-groups">
              <div className="outcome-group">
                <h3 className="stagger-r" style={splitVars(18, 395, 810)}>
                  Solving
                </h3>
                <ul>
                  {solvingSlices.map((s, idx) => {
                    const left = idx % 2 === 0;
                    return (
                      <li
                        key={s.name}
                        className={left ? "stagger-l" : "stagger-r"}
                        style={splitVars(left ? -18 : 18, 440 + idx * 50, 830 + idx * 35)}
                      >
                        <i style={{ background: s.color }} />
                        <span className="mono">{s.name}</span>
                        <strong>{s.count}</strong>
                        <small>{outcomeSum > 0 ? `${Math.round((s.count / outcomeSum) * 100)}%` : "0%"}</small>
                      </li>
                    );
                  })}
                </ul>
              </div>
              <div className="outcome-group">
                <h3 className="stagger-l" style={splitVars(-18, 560, 900)}>
                  Operational Errors
                </h3>
                <ul>
                  {operationalSlices.map((s, idx) => {
                    const left = idx % 2 === 1;
                    return (
                      <li
                        key={s.name}
                        className={left ? "stagger-l" : "stagger-r"}
                        style={splitVars(left ? -18 : 18, 605 + idx * 50, 920 + idx * 35)}
                      >
                        <i style={{ background: s.color }} />
                        <span className="mono">{s.name}</span>
                        <strong>{s.count}</strong>
                        <small>{outcomeSum > 0 ? `${Math.round((s.count / outcomeSum) * 100)}%` : "0%"}</small>
                      </li>
                    );
                  })}
                </ul>
              </div>
            </div>
          </div>

          {failureEntries.length > 0 && (
            <div className="taxonomy-bar stagger-r" style={splitVars(20, 725, 1020)}>
              <span className="muted">Failure taxonomy:</span>
              {failureEntries.map(([ft, n]) => (
                <span key={ft} className="meta-chip mono">
                  {ft}: {n}
                </span>
              ))}
            </div>
          )}
        </div>

        {/* Right: Success Rate */}
        <div className="tile stagger-r" style={splitVars(26, 265, 760)}>
          <div className="between">
            <div>
              <h2 className="stagger-l" style={splitVars(-22, 330, 780)}>
                Success Rate
              </h2>
              <p className="muted small-caption stagger-r" style={splitVars(20, 390, 810)}>
                Verified match rate by {chart.toLowerCase()}
              </p>
            </div>
            <div className="stagger-l" style={splitVars(-18, 415, 800)}>
              <Segmented
                options={["Category", "Model", "Challenge"]}
                value={chart}
                onChange={(v) => setChart(v as ChartTab)}
              />
            </div>
          </div>

          {statsQuery.loading && !stats ? (
            <div className="tile__empty">
              <Spinner />
            </div>
          ) : barRows.length === 0 ? (
            <p className="tile__empty muted stagger-r" style={splitVars(18, 470, 860)}>
              No completed evaluation records in this scope yet.
            </p>
          ) : (
            <div className="bars">
              {barRows.map((row, idx) => {
                const fromLeft = idx % 2 === 0;
                const d = 465 + idx * 65;
                const dur = 860 + idx * 50;
                return (
                  <div className="bar bar--rate" key={row.name}>
                    <code
                      title={row.name}
                      className={fromLeft ? "stagger-l" : "stagger-r"}
                      style={splitVars(fromLeft ? -20 : 20, d, dur)}
                    >
                      {row.name}
                    </code>
                    <div
                      className={`bar__single-track ${fromLeft ? "stagger-r" : "stagger-l"}`}
                      style={splitVars(fromLeft ? 18 : -18, d + 40, dur + 20)}
                    >
                      <span
                        className="bar__fill bar__fill--match"
                        style={{ width: `${row.rate * 100}%` }}
                      />
                    </div>
                    <span
                      className={`bar__n ${fromLeft ? "stagger-l" : "stagger-r"}`}
                      style={splitVars(fromLeft ? -14 : 14, d + 75, dur + 40)}
                    >
                      <strong>{(row.rate * 100).toFixed(0)}%</strong>
                      <small className="muted">
                        {" "}
                        ({row.matched}/{row.total})
                      </small>
                    </span>
                  </div>
                );
              })}
            </div>
          )}

          <div className="tile__foot stagger-r" style={splitVars(20, 670, 1020)}>
            <button className="link" onClick={openHistory}>
              Inspect individual runs in History &amp; Batches ›
            </button>
          </div>
        </div>
      </section>
    </main>
  );
}
