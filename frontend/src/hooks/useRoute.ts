import { useCallback, useEffect, useState } from "react";

export type Screen = "workspace" | "history" | "dashboard";

export type Route =
  | { screen: "workspace"; runId: number | null; readOnly?: boolean }
  | { screen: "history" }
  | { screen: "dashboard"; batchId: number | null };

function parse(pathname: string, search: string): Route {
  const parts = pathname.replace(/^\/+/, "").split("/").filter(Boolean);
  const params = new URLSearchParams(search || "");

  if (parts[0] === "history") {
    return { screen: "history" };
  }
  if (parts[0] === "dashboard") {
    const n = Number(parts[1]);
    return { screen: "dashboard", batchId: parts[1] && Number.isFinite(n) ? n : null };
  }
  const n = Number(parts[1]);
  return {
    screen: "workspace",
    runId: parts[0] === "runs" && Number.isFinite(n) ? n : null,
    readOnly: params.get("mode") === "replay",
  };
}

export function toPath(route: Route) {
  if (route.screen === "history") return "/history";
  if (route.screen === "dashboard") return route.batchId ? `/dashboard/${route.batchId}` : "/dashboard";
  if (route.runId) {
    return route.readOnly ? `/runs/${route.runId}?mode=replay` : `/runs/${route.runId}`;
  }
  return "/";
}

function readCurrentRoute(): Route {
  // Seamlessly migrate any legacy hash URL (#/history, #/runs/3) to clean HTML5 path
  if (window.location.pathname === "/" && window.location.hash.startsWith("#/")) {
    const [rawPath, rawSearch] = window.location.hash.slice(1).split("?");
    const clean = rawPath + (rawSearch ? `?${rawSearch}` : "");
    window.history.replaceState(null, "", clean);
    return parse(rawPath, rawSearch ? `?${rawSearch}` : "");
  }
  return parse(window.location.pathname, window.location.search);
}

/**
 * HTML5 History API router (BrowserRouter style — clean URLs without `#`):
 *   /                    Workspace start screen
 *   /runs/:id            Workspace active/replay run (?mode=replay)
 *   /history             History & Batches
 *   /dashboard[/:batch]  Evaluation Dashboard
 */
export function useRoute() {
  const [route, setRoute] = useState<Route>(() => readCurrentRoute());

  useEffect(() => {
    const onPop = () => setRoute(parse(window.location.pathname, window.location.search));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const navigate = useCallback((next: Route, replace = false) => {
    const url = toPath(next);
    const current = window.location.pathname + window.location.search;
    if (url !== current) {
      if (replace) window.history.replaceState(null, "", url);
      else window.history.pushState(null, "", url);
    }
    const [p, q] = url.split("?");
    setRoute(parse(p, q ? `?${q}` : ""));
  }, []);

  return [route, navigate] as const;
}
