import { useState } from "react";
import { api } from "../api/client";
import type { DatasetIdentity, Health } from "../api/types";
import type { Screen } from "../hooks/useRoute";
import type { Theme } from "../hooks/useTheme";
import { BrandLogo } from "./Brand";
import { Dot, Icon } from "./ui";

export function Header({
  screen,
  go,
  health,
  healthOffline,
  dataset,
  theme,
  toggleTheme,
}: {
  screen: Screen;
  go: (s: Screen) => void;
  health: Health | null;
  healthOffline: boolean;
  dataset: DatasetIdentity | null;
  theme: Theme;
  toggleTheme: () => void;
}) {
  const [open, setOpen] = useState(false);

  const label = healthOffline
    ? "Backend Offline"
    : !health
      ? "Connecting…"
      : health.flag_verification
        ? "Backend Ready"
        : "Verifier Unavailable";

  const statusTone = healthOffline
    ? "danger"
    : !health
      ? "neutral"
      : health.flag_verification
        ? "success"
        : "warning";

  return (
    <header className="topbar">
      <button className="topbar__brand" onClick={() => go("workspace")} title="Go to Workspace">
        <BrandLogo size={24} />
        <span>CTF Agent</span>
      </button>

      <nav aria-label="Primary">
        <button className={screen === "workspace" ? "is-active" : ""} onClick={() => go("workspace")}>
          Workspace
        </button>
        <button className={screen === "history" ? "is-active" : ""} onClick={() => go("history")}>
          History &amp; Batches
        </button>
        <button className={screen === "dashboard" ? "is-active" : ""} onClick={() => go("dashboard")}>
          Dashboard
        </button>
      </nav>

      <div className="topbar__right">
        <button
          className="icon-btn theme-btn"
          onClick={toggleTheme}
          aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
          title={theme === "dark" ? "Light mode" : "Dark mode"}
        >
          <Icon name={theme === "dark" ? "sun" : "moon"} size={15} />
        </button>

        <div className="health">
          <button onClick={() => setOpen(!open)} aria-expanded={open} title="System health (GET /health)">
            <Dot tone={statusTone} pulse={!health && !healthOffline} />
            <span>{label}</span>
          </button>
          {open && (
            <>
              <div className="health__backdrop" onClick={() => setOpen(false)} />
              <dl className="health__panel">
                <dt>Backend</dt>
                <dd>{healthOffline ? "offline" : (health?.status ?? "…")}</dd>
                <dt>Runtime mode</dt>
                <dd>{health?.runtime_mode ?? "—"}</dd>
                <dt>Private dataset</dt>
                <dd>{health ? String(health.private_dataset) : "—"}</dd>
                <dt>Trusted verifier</dt>
                <dd>{health ? String(health.flag_verification) : "—"}</dd>
                <dt>Dataset</dt>
                <dd>{dataset ? `${dataset.source_tag} · ${dataset.split}` : "—"}</dd>
                {health && !health.flag_verification && (
                  <p className="health__note">
                    Backend is online (<code>{health.runtime_mode}</code>), but <code>NYU_DATASET_JSON</code> is not set
                    — flag checks will return <code>checker_error</code>.
                  </p>
                )}
                {healthOffline && (
                  <p className="health__note">
                    Cannot reach <code>{api.streamUrl(0).replace("/runs/0/stream", "/health")}</code>. Start FastAPI on
                    port <code>8100</code>.
                  </p>
                )}
              </dl>
            </>
          )}
        </div>
      </div>
    </header>
  );
}
