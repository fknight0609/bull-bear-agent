// Types and client for POST /api/research (api/index.py). Shapes mirror src/report.py and src/run_trace.py.

export type Status = "done" | "needs_answer" | "pick" | "not_found" | "no_report";

export interface Report {
  company_name: string;
  ticker: string;
  summary: string;
  bull_points: string[];
  bear_points: string[];
  overall: string[];
  partial: boolean;
}

export interface Previous {
  user_query: string;
  clarifying_question: string;
}

export interface LLMCall {
  node: string;
  prompt: string;
  variables: Record<string, string>;
  response: string;
  seconds: number;
}

export interface TraceStep {
  node: string;
  started_ms: number;
  duration_ms: number;
  output: Record<string, unknown>;
  llm_calls: LLMCall[];
  error: string | null;
}

export type NodeStatus = "ran" | "failed" | "skipped";

export interface RunTrace {
  steps: TraceStep[];
  nodes: Record<string, NodeStatus>;
  ended: "ask_user" | "report";
  total_ms: number;
}

export interface ResearchResponse {
  status: Status;
  question: string | null;
  candidates: string[];
  previous: Previous | null;
  report: Report | null;
  trace: RunTrace;
}

export interface ResearchRequest {
  query: string;
  previous?: Previous;
  chosen_company?: string;
}

const TIMEOUT_MS = 110_000; // the API function stops at 100 s (vercel.json)

export async function research(body: ResearchRequest): Promise<ResearchResponse> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const res = await fetch("/api/research", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: controller.signal,
    });
    if (!res.ok) throw new Error(`Research request failed with ${res.status}`);
    return (await res.json()) as ResearchResponse;
  } finally {
    clearTimeout(timer);
  }
}
