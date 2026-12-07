import { useEffect, useRef, useState, type MouseEvent as ReactMouseEvent } from "react";
import type { StreamEntry } from "../hooks/useRunStream";
import { Icon, LogLine, Spinner } from "./ui";

const DEFAULT_HEIGHT = 160;
const MIN_HEIGHT = 120;
const COLLAPSE_THRESHOLD = 80;

/** Split an optional leading `[tag]` (e.g. `[backend]`) into its own aligned grid column. */
function splitLogLine(raw: string): { tag: string; body: string } {
  const m = raw.match(/^(\[[a-zA-Z0-9_.-]+\])\s*(.*)$/);
  if (m) return { tag: m[1], body: m[2] };
  return { tag: "", body: raw };
}

/**
 * Docked real-time System Log (VS Code-style resizable bottom panel):
 * - Top 5px drag handle (min 120px, max 65vh, auto-collapse < 80px)
 * - 3-column wrapped grid (zero horizontal overflow)
 * - Clean `#F8F9FA` header + `#FFFFFF` body + crisp left border when sidebar is open
 */
export function LogDrawer({
  entries,
  live,
  loading = false,
  sidebarOpen = false,
}: {
  entries: StreamEntry[];
  live: boolean;
  loading?: boolean;
  sidebarOpen?: boolean;
}) {
  const [open, setOpen] = useState(true);
  const [height, setHeight] = useState(DEFAULT_HEIGHT);
  const [resizing, setResizing] = useState(false);
  const [filter, setFilter] = useState("");
  const [copied, setCopied] = useState(false);
  const bodyRef = useRef<HTMLDivElement>(null);

  const lines = entries
    .filter((e): e is Extract<StreamEntry, { kind: "log" }> => e.kind === "log")
    .filter((e) => e.line.toLowerCase().includes(filter.toLowerCase()));

  useEffect(() => {
    const el = bodyRef.current;
    if (el && live && !loading && open) el.scrollTop = el.scrollHeight;
  }, [lines.length, live, loading, open]);

  const startResize = (e: ReactMouseEvent<HTMLDivElement>) => {
    e.preventDefault();
    const startY = e.clientY;
    const startHeight = open ? height : 36;
    let lastValidHeight = height;

    setResizing(true);
    document.body.style.userSelect = "none";
    document.body.style.cursor = "ns-resize";

    const onMove = (ev: MouseEvent) => {
      const delta = startY - ev.clientY;
      const raw = startHeight + delta;
      const maxH = Math.max(MIN_HEIGHT, Math.floor(window.innerHeight * 0.65));

      if (raw < COLLAPSE_THRESHOLD) {
        setOpen(false);
        return;
      }
      setOpen(true);
      const clamped = Math.min(maxH, Math.max(MIN_HEIGHT, raw));
      lastValidHeight = clamped;
      setHeight(clamped);
    };

    const onUp = () => {
      setResizing(false);
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
      if (lastValidHeight >= MIN_HEIGHT) setHeight(lastValidHeight);
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };

    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };

  useEffect(() => {
    return () => {
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
    };
  }, []);

  const copy = async () => {
    await navigator.clipboard?.writeText(lines.map((l) => l.line).join("\n"));
    setCopied(true);
    setTimeout(() => setCopied(false), 1200);
  };

  return (
    <section
      className={[
        "drawer",
        open ? "" : "is-collapsed",
        resizing ? "is-resizing" : "",
        sidebarOpen ? "drawer--with-sidebar" : "drawer--full-bleed",
      ]
        .filter(Boolean)
        .join(" ")}
      style={open ? { height } : undefined}
    >
      {/* VS Code-style top 5px resize handle */}
      <div
        className="drawer__resize"
        role="separator"
        aria-orientation="horizontal"
        aria-label="Resize System Log panel"
        title="Drag to resize System Log"
        onMouseDown={startResize}
      />

      <div className="drawer__bar">
        <strong>
          System Log{" "}
          <span className="muted">
            {loading ? "(loading…)" : `(${lines.length} ${lines.length === 1 ? "line" : "lines"})`}
          </span>
        </strong>
        <div>
          <input
            aria-label="Filter log"
            placeholder="Filter"
            value={filter}
            disabled={loading}
            onChange={(e) => setFilter(e.target.value)}
          />
          <button className="link" onClick={copy} disabled={loading || lines.length === 0}>
            {copied ? "Copied" : "Copy"}
          </button>
          <button
            className={`icon-btn chev chev--down ${open ? "is-open" : ""}`}
            aria-label={open ? "Collapse log" : "Expand log"}
            onClick={() => setOpen(!open)}
          >
            <Icon name="chevron" size={14} />
          </button>
        </div>
      </div>

      {open && (
        <div className="drawer__body mono" ref={bodyRef}>
          {loading ? (
            <div className="drawer__loading">
              <Spinner />
              <span>Loading system log…</span>
            </div>
          ) : lines.length === 0 ? (
            <div className="muted drawer__empty">No log lines{filter ? " match this filter" : " yet"}.</div>
          ) : (
            lines.map((l, idx) => {
              const { tag, body } = splitLogLine(l.line);
              return (
                <div
                  key={`${l.id}-${l.receivedAt}`}
                  className="drawer__line"
                  style={{ animationDelay: `${Math.min(idx, 10) * 28}ms` }}
                >
                  <span className="drawer__idx">{l.id >= 0 ? l.id : "·"}</span>
                  <span className="drawer__tag">{tag}</span>
                  <span className="drawer__text">
                    <LogLine text={body} />
                  </span>
                </div>
              );
            })
          )}
        </div>
      )}
    </section>
  );
}
