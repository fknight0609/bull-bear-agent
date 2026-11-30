## What this is
Given a company name, resolve it to a ticker, research it (price action,
sector performance, financials), and produce a bull/bear thesis.

## Stack — do not substitute without asking
LangGraph (Python SDK) · Gemini (google-genai)
FastAPI (api/index.py) as the HTTP layer for deploys · Streamlit as the local debug UI
Next.js + React + TypeScript (app/, components/, lib/) as the chat UI, plain CSS, no Tailwind
LangSmith (tracing + evals; evals/ + scripts/run_evals.py, run by hand, not in pytest)
Python 3.12+ · pip + venv

## Architecture
Dynamic fan-out over a fixed set of workers (conditional edge returning a list of node names; no Send()):
  parse_query (extract company -> resolve ticker)
    -> clarifying question / not found / ambiguous -> end
       (surfaced to the UI; disambiguation among candidates is handled in the UI, not the graph)
       The graph is stateless: the client holds the state and resumes with a new run
       (`clarification` = question + answer, or `chosen_company` = picked candidate).
    -> resolved -> dispatch (Gemini picks a subset of workers from a fixed list based on the query;
       one worker = answer mode, two or more = report mode)
    -> parallel: any of {price_history, sector_performance, financials} workers
    -> each worker appends one Finding to state.findings
    -> synthesize -> answer mode: short answer + figures
                  -> report mode: verdict scored in Python (src/scoring.py), then a summary + bull/bear points explaining it
    Every reply lists its sources, built in Python from each tool's SourceInfo (never from Gemini).
    -> end
Workers are deterministic: no LLM calls inside workers.
Planned later: a reviewer loop after the workers, capped by a review_round counter.

## Hard rules
1. The model NEVER states a figure from its own weights. Every
   quantitative claim comes from a tool-fetched dict passed into the
   prompt. The model interprets data it was given; it does not recall it.
2. All arithmetic happens in Python, not in the prompt.
3. No Streamlit imports anywhere in src/. UI must be swappable.
4. Prompts live in src/prompts/*.md as files, never inline strings.

## Repo layout
src/tools/     data fetchers (yfinance); each result carries a SourceInfo (src/tools/sources.py)
src/nodes/     one graph node per file
src/graph.py   wires nodes into the LangGraph graph
src/prompts/   prompt templates
src/scoring.py deterministic verdict: thresholds -> signals -> lean per horizon + confidence
src/report.py  final state -> what the chat shows (no errors, no `missing`, no unchosen workers)
src/run_trace.py  runs the graph and records the per-node trace for "Check traces"
api/index.py   FastAPI: GET /health, POST /api/research (docs at /api/docs, off in production)
app/ components/ lib/   Next.js chat UI (same Vercel project as the API)
app.py         Streamlit entrypoint
tests/
src/tests/     unrelated test functions

## Conventions
Type hints everywhere; pydantic models for all tool returns.
Secrets via .env. Tool tests use recorded fixtures, no live network calls.

## Commands
streamlit run app.py
uvicorn api.index:app --reload   # API on :8000
npm run dev                      # chat UI on :3000, proxies /api and /health to :8000
npm run build
pytest