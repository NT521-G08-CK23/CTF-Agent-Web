import type { CSSProperties } from "react";

/** Helper for inline Staggered Split CSS variables (`--sx`, `--sd`, `--sdur`, `--ex`). */
export function splitVars(sx: number, sd: number, sdur?: number, ex?: number): CSSProperties {
  return {
    "--sx": `${sx}px`,
    "--sd": `${sd}ms`,
    ...(sdur !== undefined ? { "--sdur": `${sdur}ms` } : {}),
    ...(ex !== undefined ? { "--ex": `${ex}px` } : {}),
  } as CSSProperties;
}
