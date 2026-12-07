import { useEffect } from "react";

/**
 * Custom Apple-style Command-Line emblem: dark squircle frame housing a crisp,
 * sharp-cornered geometric `>_` prompt (mitered chevron + rectangular underscore).
 */
export function BrandLogo({ size = 24, animated = false }: { size?: number; animated?: boolean }) {
  return (
    <svg
      aria-hidden="true"
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      className={`brand-logo ${animated ? "brand-logo--anim" : ""}`}
    >
      <rect x="1.5" y="1.5" width="29" height="29" rx="6.5" fill="var(--brand-bg)" />
      <rect
        x="1.5"
        y="1.5"
        width="29"
        height="29"
        rx="6.5"
        stroke="var(--brand-stroke)"
        strokeWidth="1"
      />
      <path
        d="M8.5 10.5L14.75 16L8.5 21.5"
        stroke="#FFFFFF"
        strokeWidth="2.5"
        strokeLinecap="square"
        strokeLinejoin="miter"
        strokeMiterlimit="6"
        className="brand-logo__prompt"
      />
      <rect
        x="16.25"
        y="19.5"
        width="7.25"
        height="2.5"
        fill="#0A84FF"
        className="brand-logo__cursor"
      />
    </svg>
  );
}

/**
 * Apple-inspired welcome screen with coordinated 3D depth transition into Workspace.
 */
export function IntroSplash({
  leaving,
  onStartLeave,
}: {
  leaving: boolean;
  onStartLeave: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Enter" && !leaving) onStartLeave();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [leaving, onStartLeave]);

  return (
    <div
      className={`splash ${leaving ? "is-leaving" : ""}`}
      role="dialog"
      aria-label="Welcome to CTF Agent"
    >
      <div className="splash__inner">
        <div className="splash__mark">
          <BrandLogo size={64} animated />
        </div>
        <h1 className="splash__title">CTF Agent</h1>
        <p className="splash__sub">NYU CTF Bench · Autonomous Security Evaluation</p>
        <button className="splash__cta" onClick={onStartLeave} disabled={leaving}>
          <span>Enter Workspace</span>
          <svg
            aria-hidden="true"
            width="15"
            height="15"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            strokeLinejoin="round"
            className="splash__arrow"
          >
            <path d="M5 12h14M13 6l6 6-6 6" />
          </svg>
        </button>
      </div>
    </div>
  );
}
