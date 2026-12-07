// Types mirror backend/app (main.py, db.py, stats.py) and
// dataset_evaluation (results.py, metrics.py). Keep them in sync with the backend.

export type RunState =
  | "queued"
  | "preparing"
  | "running"
  | "cleaning"
  | "finished"
  | "failed"
  | "cancelled";

export type Verification = "matched" | "wrong_flag" | "no_flag" | "checker_error";

export const ACTIVE_STATES: RunState[] = ["queued", "preparing", "running", "cleaning"];
export const CANCELLABLE_STATES: RunState[] = ["queued", "preparing", "running"];
export const ALL_STATES: RunState[] = [
  "queued",
  "preparing",
  "running",
  "cleaning",
  "finished",
  "failed",
  "cancelled",
];

export type Health = {
  status: string;
  runtime_mode: "none" | "compose";
  private_dataset: boolean;
  flag_verification: boolean;
};

export type DatasetIdentity = {
  name?: string;
  source_repository?: string;
  source_tag: string;
  source_commit?: string;
  split: string;
  development_challenge_count?: number;
};

export type Challenge = {
  id: string;
  name: string;
  category: string;
  description: string;
  agent_files: string[];
};

export type ModelsInfo = {
  default: string;
  models: string[];
  default_max_rounds: number;
  default_max_cost: number;
};

export type TokenUsage = {
  input_tokens?: number;
  output_tokens?: number;
  total_tokens?: number;
};

/** dataset_evaluation.results.EvaluationRecord */
export type EvaluationRecord = {
  run_id: string;
  challenge_id: string;
  dataset_version: string;
  agent_version: string | null;
  model: string | null;
  attempt: number;
  status: string; // verified_success | verified_failure | no_flag | checker_error | error | unverified | missing
  success: boolean | null;
  duration_seconds: number | null;
  rounds: number | null;
  tool_calls: number | null;
  token_usage: TokenUsage | null;
  estimated_cost: number | null;
  failure_type: string | null;
  error_message: string | null;
  category: string | null;
  operational_failure_type: string | null;
};

/** Row of the `runs` table (db.py) */
export type Run = {
  id: number;
  batch_id: number | null;
  challenge_id: string;
  category: string | null;
  split: string;
  model: string;
  max_rounds: number;
  max_cost: number;
  label: string | null;
  attempt: number;
  state: RunState;
  runtime_state: string | null;
  runtime_resource: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  exit_code: number | null;
  log_path: string | null;
  error: string | null;
  submissions: number;
  verification: Verification | null;
  eval_status: string | null;
  success: number | null;
  record: EvaluationRecord | null;
};

export type RunList = { items: Run[]; total: number };

export type RunOptions = {
  model?: string;
  max_rounds?: number;
  max_cost?: number;
  label?: string;
};
export type RunCreate = RunOptions & { challenge_id: string };
export type BatchCreate = RunOptions & {
  challenge_ids: string[];
  repeats: number;
  note?: string;
};

export type Batch = {
  id: number;
  created_at: string;
  note: string | null;
  by_state: Partial<Record<RunState, number>>;
  runs: Pick<Run, "id" | "challenge_id" | "attempt" | "state" | "verification">[];
};

/** metrics._summary */
export type Summary = {
  runs: number;
  verified_runs: number;
  successful_runs: number;
  verified_failures: number;
  unverified_runs: number;
  success_rate: number | null;
  benchmark_runs: number | null;
  benchmark_matched_runs: number | null;
  benchmark_wrong_flag_runs: number | null;
  benchmark_no_flag_runs: number | null;
  benchmark_checker_error_runs: number | null;
  benchmark_missing_runs: number | null;
  benchmark_unverified_runs: number | null;
  benchmark_operational_error_runs: number | null;
  benchmark_failure_types: Record<string, number> | null;
  benchmark_success_rate: number | null;
  verified_only_success_rate: number | null;
  matched_runs: number;
  wrong_flag_runs: number;
  no_flag_runs: number;
  checker_error_runs: number;
  missing_runs: number;
  operational_error_runs: number;
  average_duration_seconds: number | null;
  average_rounds: number | null;
  average_tool_calls: number | null;
  total_estimated_cost: number | null;
  failure_types: Record<string, number>;
};

export type PassAtK = { challenges: number; solved: number; rate: number | null };

export type Stats = {
  runs_total: number;
  by_state: Partial<Record<RunState, number>>;
  scope: { batch_id: number; benchmark_runs: number } | null;
  evaluation: {
    overall: Summary;
    by_challenge: Record<string, Summary>;
    by_category: Record<string, Summary>;
  };
  by_model: Record<string, Summary>;
  pass_at_k: { overall: PassAtK; by_category: Record<string, PassAtK> } | null;
};

// ---- SSE: GET /runs/{id}/stream ------------------------------------------
// event `agent`: one NDJSON event printed by agent/runner.py
export type AgentEvent = {
  event:
    | "run_started"
    | "round_started"
    | "round_finished"
    | "tool_started"
    | "tool_finished"
    | "flag_submitted"
    | "verification_error"
    | "run_error"
    | "run_finished"
    | string;
  run_id?: string;
  ts?: number;
  [key: string]: unknown;
};
// event `log`: {"line": "..."} backend notes and non-JSON agent output
export type LogEvent = { line: string };
