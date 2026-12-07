import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api/client";
import type { Run } from "./api/types";
import { BatchModal } from "./components/BatchModal";
import { IntroSplash } from "./components/Brand";
import { Header } from "./components/Header";
import { useApi } from "./hooks/useApi";
import { useRoute, type Route, type Screen } from "./hooks/useRoute";
import { useTheme } from "./hooks/useTheme";
import { Dashboard } from "./pages/Dashboard";
import { History } from "./pages/History";
import { Workspace } from "./pages/Workspace";

type SplashPhase = "open" | "entering" | "done";
type LeavingSnapshot = { route: Route; seq: number; scrollY: number; durationMs: number };

const EXIT_SPLIT_MS = 320;
const EXIT_FADE_MS = 300;
const EXIT_HD_FADE_MS = 460; // Slower fade between History <-> Dashboard

function prefersReducedMotion() {
  return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export default function App() {
  const { theme, toggle: toggleTheme } = useTheme();
  const [route, navigate] = useRoute();
  const [displayed, setDisplayed] = useState<Route | null>(route);
  const [exitingWorkspace, setExitingWorkspace] = useState(false);
  const [leaving, setLeaving] = useState<LeavingSnapshot | null>(null);
  const [enterSeq, setEnterSeq] = useState(0);
  const exitTimer = useRef<number | null>(null);
  const fadeTimer = useRef<number | null>(null);

  // Show welcome screen on root entry (/); deep links skip directly to content
  const [splash, setSplash] = useState<SplashPhase>(() =>
    route.screen === "workspace" && route.runId === null ? "open" : "done",
  );

  // Screen transition coordinator:
  // - Leaving History, Dashboard, or an open Run -> smooth 240ms fade-out with a 110ms
  //   breathing gap before the incoming page mounts and runs its Staggered Split entrance.
  // - Leaving Workspace Start Screen -> Staggered Split exit (320ms), then mount incoming.
  useEffect(() => {
    if (displayed && route.screen === displayed.screen) {
      setDisplayed(route);
      return;
    }
    if (exitTimer.current != null) {
      window.clearTimeout(exitTimer.current);
      exitTimer.current = null;
    }
    if (fadeTimer.current != null) {
      window.clearTimeout(fadeTimer.current);
      fadeTimer.current = null;
    }

    if (!displayed || prefersReducedMotion()) {
      setExitingWorkspace(false);
      setLeaving(null);
      setDisplayed(route);
      window.scrollTo(0, 0);
      return;
    }

    const useFadeExit =
      displayed.screen === "history" ||
      displayed.screen === "dashboard" ||
      (displayed.screen === "workspace" && displayed.runId !== null);

    if (useFadeExit) {
      const isHistoryDashboard =
        (displayed.screen === "history" && route.screen === "dashboard") ||
        (displayed.screen === "dashboard" && route.screen === "history");
      const fadeDuration = isHistoryDashboard ? EXIT_HD_FADE_MS : EXIT_FADE_MS;
      const savedScrollY = window.scrollY;
      setLeaving({ route: displayed, seq: enterSeq, scrollY: savedScrollY, durationMs: fadeDuration });
      setExitingWorkspace(false);
      setDisplayed(null);
      if (savedScrollY > 0) window.scrollTo(0, 0);

      // Mount the next page right after the outgoing page finishes fading out
      exitTimer.current = window.setTimeout(() => {
        exitTimer.current = null;
        setLeaving(null);
        setDisplayed(route);
        setEnterSeq((n) => n + 1);
      }, fadeDuration);
      return;
    }

    // Leaving Workspace Start Screen -> staggered split exit
    setLeaving(null);
    setExitingWorkspace(true);
    exitTimer.current = window.setTimeout(() => {
      exitTimer.current = null;
      setDisplayed(route);
      setExitingWorkspace(false);
      setEnterSeq((n) => n + 1);
      window.scrollTo(0, 0);
    }, EXIT_SPLIT_MS);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [route, displayed?.screen]);

  useEffect(() => {
    return () => {
      if (exitTimer.current != null) window.clearTimeout(exitTimer.current);
      if (fadeTimer.current != null) window.clearTimeout(fadeTimer.current);
    };
  }, []);

  const startEnter = useCallback(() => {
    setSplash((prev) => {
      if (prev !== "open") return prev;
      if (prefersReducedMotion()) {
        setEnterSeq((n) => n + 1);
        return "done";
      }
      window.setTimeout(() => setEnterSeq((n) => n + 1), 540);
      window.setTimeout(() => setSplash("done"), 1180);
      return "entering";
    });
    navigate({ screen: "workspace", runId: null, readOnly: false }, true);
  }, [navigate]);

  const [batchOpen, setBatchOpen] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  const health = useApi(() => api.health(), [], { intervalMs: 15000 });
  const challenges = useApi(() => api.challenges(), []);
  const models = useApi(() => api.models(), []);
  const dataset = useApi(() => api.dataset(), []);

  const goScreen = (screen: Screen) => {
    if (screen === "history") navigate({ screen: "history" });
    else if (screen === "dashboard") navigate({ screen: "dashboard", batchId: null });
    else navigate({ screen: "workspace", runId: null, readOnly: false });
  };

  const openRun = (runId: number | null, replay = false) => {
    navigate({ screen: "workspace", runId, readOnly: replay });
    setRefreshKey((k) => k + 1);
  };

  const inspectFromHistory = (run: Run) =>
    navigate({ screen: "workspace", runId: run.id, readOnly: true });

  const onBatchCreated = (batchId: number, runIds: number[]) => {
    setBatchOpen(false);
    setRefreshKey((k) => k + 1);
    if (route.screen === "dashboard") {
      navigate({ screen: "dashboard", batchId });
    } else if (route.screen === "history") {
      navigate({ screen: "history" });
    } else if (runIds.length > 0) {
      navigate({ screen: "workspace", runId: runIds[0], readOnly: false });
    }
  };

  const renderScreen = (target: Route) => {
    if (target.screen === "workspace") {
      return (
        <Workspace
          runId={target.runId}
          readOnly={target.readOnly}
          openRun={openRun}
          challenges={challenges.data ?? []}
          models={models.data}
          health={health.data}
          refreshKey={refreshKey}
        />
      );
    }
    if (target.screen === "history") {
      return (
        <History
          challenges={challenges.data ?? []}
          onBatch={() => setBatchOpen(true)}
          inspect={inspectFromHistory}
          openDashboardBatch={(batchId) => navigate({ screen: "dashboard", batchId })}
          refreshKey={refreshKey}
        />
      );
    }
    return (
      <Dashboard
        batchId={target.batchId}
        setBatchId={(batchId) => navigate({ screen: "dashboard", batchId })}
        dataset={dataset.data}
        openHistory={() => navigate({ screen: "history" })}
        refreshKey={refreshKey}
      />
    );
  };

  return (
    <div className="stage">
      {splash !== "done" && (
        <IntroSplash leaving={splash === "entering"} onStartLeave={startEnter} />
      )}
      <div
        className={`app ${
          splash === "open" ? "app--behind" : splash === "entering" ? "app--arriving" : ""
        }`}
      >
        <Header
          screen={route.screen}
          go={goScreen}
          health={health.data}
          healthOffline={!!health.error}
          dataset={dataset.data}
          theme={theme}
          toggleTheme={toggleTheme}
        />

        <div className="page-viewport">
          {displayed && (
            <div
              key={`${displayed.screen}-${enterSeq}`}
              className={`page-stage page-stage--${displayed.screen} ${exitingWorkspace ? "is-exiting" : ""}`}
            >
              {renderScreen(displayed)}
            </div>
          )}

          {/* Outgoing History / Dashboard / Run fades smoothly before next page enters */}
          {leaving && (
            <div
              key={`leaving-${leaving.route.screen}-${leaving.seq}`}
              className="page-layer--leaving"
              aria-hidden="true"
              style={{
                ...(leaving.scrollY ? { top: -leaving.scrollY } : {}),
                animationDuration: `${leaving.durationMs}ms`,
              }}
            >
              {renderScreen(leaving.route)}
            </div>
          )}
        </div>

        {/* Soft Gemini-style bottom fade shadow on scrollable pages */}
        {displayed && displayed.screen !== "workspace" && (
          <div className="bottom-fade" aria-hidden="true" />
        )}

        {batchOpen && (
          <BatchModal
            challenges={challenges.data ?? []}
            models={models.data}
            close={() => setBatchOpen(false)}
            onCreated={onBatchCreated}
          />
        )}
      </div>
    </div>
  );
}
