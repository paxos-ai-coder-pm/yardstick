// 127.0.0.1 rather than localhost: on Windows, localhost tries IPv6 first and each new connection to an
// IPv4-only server waits about 200 ms before falling back.
export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, detail: unknown) {
    super(typeof detail === "string" ? detail : ((detail as { message?: string })?.message ?? `Request failed (${status})`));
    this.status = status;
    this.detail = detail;
  }
}

export async function api<T = unknown>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      ...init,
      headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "Can't reach the Yardstick API. Is it running on " + API_URL + "?");
  }
  if (!res.ok) {
    let detail: unknown = res.statusText;
    try {
      detail = (await res.json()).detail;
    } catch {}
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

export const post = <T = unknown>(path: string, body?: unknown) =>
  api<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
export const put = <T = unknown>(path: string, body?: unknown) =>
  api<T>(path, { method: "PUT", body: JSON.stringify(body) });

export function wsUrl(path: string) {
  return API_URL.replace(/^http/, "ws") + path;
}

export type CI = [number, number] | null;

export interface RunMetrics {
  runs: number;
  attempted: number;
  headline_runs: number;
  low_confidence_runs: number;
  successes: number;
  success_rate: number | null;
  success_rate_ci: CI;
  quality: number | null;
  quality_ci: CI;
  total_cost_usd: number;
  cost_complete: boolean;
  cost_basis?: string;
  reported_cost_usd?: number | null;
  cost_verified: boolean;
  cost_per_attempt: number | null;
  cost_per_success: number | null;
  latency_mean_ms: number | null;
  latency_p50_ms: number | null;
  latency_p95_ms: number | null;
  latency_p99_ms: number | null;
  input_tokens: number;
  output_tokens: number;
  failure_rate: number | null;
  retry_rate: number | null;
  failures: Record<string, number>;
  tasks: number;
  insufficient_sample: boolean;
}

export interface Role {
  name: string;
  title?: string;
  system?: string;
  depends_on: string[];
}
export interface ArchSpec {
  roles: Role[];
  stages: string[][];
  final_role?: string;
}

/** Where an experiment's runs come from: simulated demo data, live runs here, or runs imported from another tool. */
export type DataSource = "live" | "demo" | "imported";

export interface Experiment {
  id: number;
  name: string;
  description: string;
  hypothesis: string;
  dataset_id: number;
  dataset: string | null;
  source_system?: string | null;
  config: Record<string, any>;
  status: string;
  status_note: string;
  data_source: DataSource;
  estimate: Estimate | null;
  archived: boolean;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  spent_usd: number | null;
  arms: { id: number; label: string; provider_key: string; model_id: string; is_baseline: boolean; architecture: string; spec: ArchSpec }[];
  run_counts?: Record<string, number>;
  total_runs?: number;
}

export interface Estimate {
  decision: "ok" | "confirm" | "blocked";
  reasons: string[];
  model_calls: number;
  judge_calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  seconds: number;
  tasks: number;
  runs: number;
  judge: { provider_key: string; model_id: string } | null;
  judge_confidence: string | null;
  assumptions: string;
  caps: { experiment_cap_usd: number; monthly_cap_usd: number; confirm_threshold_usd: number; remaining_month_usd: number };
  arms: { label: string; agents: number; calls: number; cost_usd: number | null; seconds: number; speed_source: string; price_verified: boolean | null }[];
}
