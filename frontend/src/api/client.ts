import type {
  Batch,
  BatchCreate,
  Challenge,
  DatasetIdentity,
  Health,
  ModelsInfo,
  Run,
  RunCreate,
  RunList,
  Stats,
} from "./types";

/** Base URL of the backend. Default `/api` goes through the Vite proxy (vite.config.ts). */
export const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, "") || "/api";

export class ApiError extends Error {
  status: number;
  code?: string;
  constructor(status: number, message: string, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

const ERROR_TEXT: Record<string, string> = {
  challenge_not_found: "Challenge is not in the public catalog.",
  unsupported_model: "Model is not supported by the agent.",
};

function describe(status: number, detail: unknown): ApiError {
  if (typeof detail === "string") return new ApiError(status, detail);
  if (Array.isArray(detail)) {
    // FastAPI / pydantic validation errors
    const msg = detail
      .map((d: { loc?: unknown[]; msg?: string }) =>
        `${(d.loc ?? []).filter((x) => x !== "body").join(".")}: ${d.msg ?? "invalid"}`,
      )
      .join("; ");
    return new ApiError(status, msg || "Invalid request");
  }
  if (detail && typeof detail === "object" && "error_code" in detail) {
    const code = String((detail as { error_code: unknown }).error_code);
    return new ApiError(status, ERROR_TEXT[code] ?? code, code);
  }
  return new ApiError(status, `Request failed (${status})`);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ApiError(0, "Backend unreachable");
  }
  if (!res.ok) {
    let body: { detail?: unknown } | null = null;
    try {
      body = await res.json();
    } catch {
      /* not JSON */
    }
    throw describe(res.status, body?.detail);
  }
  return (await res.json()) as T;
}

function qs(params: Record<string, string | number | null | undefined>) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}

export type RunFilters = {
  state?: string;
  challenge_id?: string;
  batch_id?: number | null;
  limit?: number;
  offset?: number;
};

export const api = {
  health: () => request<Health>("/health"),
  dataset: () => request<DatasetIdentity>("/dataset"),
  challenges: () => request<Challenge[]>("/challenges"),
  models: () => request<ModelsInfo>("/models"),

  createRun: (body: RunCreate) => request<Run>("/runs", { method: "POST", body: JSON.stringify(body) }),
  listRuns: (f: RunFilters = {}) => request<RunList>(`/runs${qs(f)}`),
  getRun: (id: number) => request<Run>(`/runs/${id}`),
  getRunFlag: (id: number) => request<{ flag: string }>(`/runs/${id}/flag`),
  cancelRun: (id: number) => request<Run>(`/runs/${id}/cancel`, { method: "POST" }),
  /** Full redacted agent JSON log (conversation replay). 404 until the run wrote it. */
  getRunLog: (id: number) => request<Record<string, unknown>>(`/runs/${id}/log`),

  createBatch: (body: BatchCreate) =>
    request<{ id: number; run_ids: number[] }>("/batches", { method: "POST", body: JSON.stringify(body) }),
  getBatch: (id: number) => request<Batch>(`/batches/${id}`),

  stats: (batchId?: number | null) => request<Stats>(`/stats${qs({ batch_id: batchId })}`),

  streamUrl: (id: number) => `${API_BASE}/runs/${id}/stream`,
  csvUrl: (batchId?: number | null) => `${API_BASE}/export/records.csv${qs({ batch_id: batchId })}`,
  logUrl: (id: number) => `${API_BASE}/runs/${id}/log`,
};
