import type { ReactNode } from "react";
import { stateLabels, tone, type Tone } from "../lib/format";

export type IconName =
  | "terminal"
  | "shield"
  | "download"
  | "chevron"
  | "x"
  | "refresh"
  | "copy"
  | "flag"
  | "alert"
  | "play"
  | "stop"
  | "user"
  | "spark"
  | "sidebar"
  | "plus"
  | "layers"
  | "arrowRight"
  | "clock"
  | "search"
  | "sliders"
  | "filter"
  | "sun"
  | "moon";

export function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  const paths: Record<IconName, ReactNode> = {
    terminal: (
      <>
        <path d="m5 8 4 4-4 4M12 17h7" />
        <rect x="3" y="4" width="18" height="16" rx="3" />
      </>
    ),
    shield: (
      <>
        <path d="M12 3 5 6v5c0 4.8 2.9 8.2 7 10 4.1-1.8 7-5.2 7-10V6z" />
        <path d="m9 12 2 2 4-4" />
      </>
    ),
    download: <path d="M12 4v11m0 0 4-4m-4 4-4-4M5 20h14" />,
    chevron: <path d="m9 6 6 6-6 6" />,
    x: <path d="m6 6 12 12M18 6 6 18" />,
    refresh: (
      <>
        <path d="M20 7v5h-5" />
        <path d="M19 12a7 7 0 1 1-2-5" />
      </>
    ),
    copy: (
      <>
        <rect x="9" y="9" width="11" height="11" rx="2" />
        <path d="M15 9V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h3" />
      </>
    ),
    flag: (
      <>
        <path d="M5 21V4" />
        <path d="M5 4h11l-2 4 2 4H5" />
      </>
    ),
    alert: (
      <>
        <circle cx="12" cy="12" r="9" />
        <path d="M12 7v6M12 16.5v.5" />
      </>
    ),
    play: <path d="M8 5v14l11-7z" />,
    stop: <rect x="6" y="6" width="12" height="12" rx="2" />,
    user: (
      <>
        <circle cx="12" cy="8" r="4" />
        <path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6" />
      </>
    ),
    spark: <path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6" />,
    sidebar: (
      <>
        <rect x="3" y="4" width="18" height="16" rx="2.5" />
        <path d="M9 4v16" />
      </>
    ),
    plus: <path d="M12 5v14M5 12h14" />,
    layers: (
      <>
        <path d="m12 3 9 4.5-9 4.5-9-4.5z" />
        <path d="m3 12 9 4.5 9-4.5" />
        <path d="m3 16.5 9 4.5 9-4.5" />
      </>
    ),
    arrowRight: <path d="M5 12h14M13 6l6 6-6 6" />,
    clock: (
      <>
        <circle cx="12" cy="12" r="9" />
        <path d="M12 7v5l3 2" />
      </>
    ),
    search: (
      <>
        <circle cx="11" cy="11" r="7" />
        <path d="m20 20-3.5-3.5" />
      </>
    ),
    sliders: (
      <>
        <path d="M4 7h16M4 17h16" />
        <circle cx="9" cy="7" r="2" />
        <circle cx="15" cy="17" r="2" />
      </>
    ),
    filter: <path d="M4 6h16M7 12h10M10 18h4" />,
    sun: (
      <>
        <circle cx="12" cy="12" r="4" />
        <path d="M12 2.5v2M12 19.5v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2.5 12h2M19.5 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
      </>
    ),
    moon: <path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5Z" />,
  };
  return (
    <svg
      aria-hidden="true"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {paths[name]}
    </svg>
  );
}

export function Dot({ tone: t, pulse }: { tone: Tone; pulse?: boolean }) {
  return <i className={`dot dot--${t}${pulse ? " dot--pulse" : ""}`} />;
}

export function Status({ value, label }: { value: string; label?: string }) {
  const t = tone(value);
  return (
    <span className="status">
      <Dot tone={t} pulse={t === "active"} />
      {label ?? stateLabels[value] ?? value}
    </span>
  );
}

export function Segmented({
  options,
  value,
  onChange,
}: {
  options: string[];
  value: string;
  onChange: (v: string) => void;
}) {
  return (
    <div className="segmented" role="tablist">
      {options.map((option) => (
        <button
          key={option}
          role="tab"
          aria-selected={value === option}
          className={value === option ? "is-active" : ""}
          onClick={() => onChange(option)}
        >
          {option}
        </button>
      ))}
    </div>
  );
}

export function Spinner() {
  return <span className="spinner" aria-label="Loading" />;
}

/** Highlights `[backend]` prefixes and `[REDACTED_*]` tokens in log lines. */
export function LogLine({ text }: { text: string }) {
  return (
    <>
      {text.split(/(\[backend\]|\[REDACTED_[A-Z_]+\])/).map((part, i) =>
        part === "[backend]" ? (
          <b key={i}>{part}</b>
        ) : /^\[REDACTED_[A-Z_]+\]$/.test(part) ? (
          <mark key={i}>{part}</mark>
        ) : (
          part
        ),
      )}
    </>
  );
}
