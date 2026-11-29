// Types and client for POST /api/research (api/index.py). Shapes mirror src/report.py and src/run_trace.py.

export type Status = "done" | "answer" | "needs_answer" | "pick" | "not_found" | "no_report";

export type Lean = "leans_bullish" | "mixed" | "leans_bearish";

export interface Signal {
  key: string;
  label: string;
  value: string;
  score: -1 | 0 | 1;
  rule: string;
}

export interface HorizonView {
  lean: Lean;
  average: number;
  signals: Signal[];
}

export interface Verdict {
  overall: Lean;
  confidence: "high" | "medium" | "low";
  short_term: HorizonView | null;
  long_term: HorizonView | null;
  horizons_disagree: boolean;
  sources: number;
}

export interface Fact {
  label: string;
  value: string;
}

export interface Reference {
  title: string;
  publisher: string;
  links: { label: string; url: string }[];
  period: string;
  fetched_at: string;
  inputs: Fact[];
  calculations: { label: string; value: string; method: string }[];
}

export interface AnswerCard {
  company_name: string;
  ticker: string;
  text: string;
  facts: Fact[];
  references: Reference[];
}

export interface Report {
  company_name: string;
  ticker: string;
  summary: string;
  bull_points: string[];
  bear_points: string[];
  partial: boolean;
  verdict: Verdict | null;
  references: Reference[];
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
  answer: AnswerCard | null;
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
