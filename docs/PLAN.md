# Plan

Planning decisions for the Financial Advisor app. CLAUDE.md holds the rules;
this file holds the decisions behind them, the build order, and open questions.
Update it when a decision changes.

## Status

**V1 is done and in production** (https://bull-bear-agent.vercel.app, merged
Nov 29, 2026 as `17c4d25`): the chat UI, clarifying questions resumed from
client-held state, a run trace for each reply, answer mode for narrow questions,
a Python-scored verdict with bull and bear points for broad ones, and a Sources
section on every reply. **Next: evals** (Build order below). Still open before
the URL is shared widely: rate limit and API key (Backlog).

| Step | State |
|---|---|
| Fetch tools: price history, sector performance, financials | done |
| resolve_ticker tool (CSV lookup) | done |
| Ticker data: ~6.4k US + UK listings (`scripts/build_tickers.py`) and ranked name matching in `resolve_ticker` | done |
| parse_query node (Gemini extracts company, resolves ticker, or asks to clarify) | done |
| State schema (`src/state.py`) + CLAUDE.md architecture update | done |
| Minimal graph (`START → parse_query → END`) + debug UI (`app.py` prints final state as JSON) | done |
| dispatch node (Gemini picks workers; shared Gemini client in `src/llm.py`) | done, run live locally in the debug UI |
| Worker nodes (x3) + fan-out edge after dispatch | done, run live locally in the debug UI |
| synthesize node + `Thesis` model | done, run live locally in the debug UI |
| LangSmith tracing (`src/tracing.py`, `wrap_gemini` in `src/llm.py`, flush in the API) | done locally: traces arrive with node spans, nested Gemini calls and `source` tags; checked that no API key appears in trace data. Vercel `LANGSMITH_*` vars not set yet |
| LangSmith evals (`evals/`, `scripts/run_evals.py`), dataset curated in LangSmith (decision 17) | built for V0, evaluators unit-tested and updated for answer mode and the verdict; dataset not seeded, no experiment run yet |
| **Next:** evals for V1 (see Build order and "Evals for V1") | not started |
| Trace-driven error analysis | started on V0; findings in "Error analysis log", to redo on V1 traces |
| Baseline eval experiment | after error analysis |
| Reviewer loop | after the baseline, compared against it |
| Supabase: `runs` table / chat history | after the reviewer; for the chat UI, not for debugging (decision 18) |
| Next.js chat UI (decision 16), client-held resume (19), run trace (20), user-facing reply (21) | done, V1 |
| Response mode by worker count (23) + Python-scored verdict (24) | done, V1 |
| Verdict summary replaces Overall; Sources section built in Python (25) | done, V1 |
| FastAPI endpoint (`api/index.py`: `GET /health`, `POST /api/research`, docs at `/api/docs` off in production) | done, tests in `tests/test_api.py` |
| Gemini client timeout and retry (`src/llm.py`), model `gemini-3.1-flash-lite` | done, live run through the API worked |
| Model fallback on retry | backlog |
| `requirements.txt` (runtime) and `requirements-dev.txt`, `pytest.ini` | done |
| Vercel config (`vercel.json` with `maxDuration` 100, `.vercelignore`) | done |
| Deploy to Vercel (project `bull-bear-agent`, GitHub connected) | done: chat UI and API in one project (decision 22). Merging to `main` deploys production; branch pushes don't build previews, so previews come from `vercel deploy` |
| UI redo, AI disclaimer | done, V1 |
| Rate limit, API key | backlog, before the URL is shared widely |
| Supabase pgvector + RAG | later, corpus not decided |

## Build order (current)

V1 (everything up to the chat UI, response modes, verdict and sources) is
done. The order from here is evals, then the reviewer, then Supabase.

1. **Tracing on.** Set `LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY`,
   `LANGSMITH_PROJECT` in `.env`; run queries from Streamlit or uvicorn and
   check each trace shows parse_query → dispatch → workers → synthesize with
   the Gemini calls nested inside.
2. **Generate traces on purpose.** 20–30 hand-picked queries over a few days
   (free-tier quota): narrow and broad questions, aliases (Google, AMD), dual
   listings (Shell), several companies, nonsense, and clarifying-question
   follow-ups and candidate picks from the chat UI. Set the `LANGSMITH_*` vars
   in Vercel too, so production runs are traced.
3. **Error analysis before evals.** Read the traces, note each failure in
   plain words, then group them into failure types. Only failure types that
   actually occur get an evaluator.
4. **Grow the dataset from traces.** Add failing or interesting runs to the
   `bull-bear-agent` dataset from the trace view ("Add to Dataset"), with the
   expected outputs (schema in decision 17). Add an evaluator per failure
   type: deterministic first, an LLM judge only for judgement calls such as
   "the summary answers the question".
5. **Baseline experiment.** `python scripts/run_evals.py`; this is what the
   reviewer must beat.
6. **Reviewer loop**, compared against the baseline in LangSmith.
7. **Supabase** (chat history). The Next.js chat UI was built earlier than
   planned (V1), so prototype feedback could shape the API.

## How we build

- **Incrementally, end to end.** Each new node is added to `src/graph.py` and
  checked in the debug UI before the next one is built.
- **The UI only calls `graph.invoke({"user_query": ...})`** and renders the
  final state. It never calls nodes directly, so it doesn't change as the
  graph grows.
- **Each run is independent.** There's no checkpointer, so the graph doesn't
  remember the previous query.
- **Two Claude windows:** one for planning (Opus), one for coding (Sonnet).
  This file is how they stay in sync.

## Architecture

```
parse_query
  ├─ clarifying question / not found / ambiguous ─→ END (UI shows question or candidates)
  └─ resolved ─→ dispatch (Gemini picks workers)
                   ├─→ price_history worker      ─┐
                   ├─→ sector_performance worker ─┼─→ synthesize ─→ END
                   └─→ financials worker         ─┘
                   (any non-empty subset, run in parallel)
```

## Decisions

1. **Dynamic fan-out over a fixed worker set.** Dispatch picks one to three
   workers depending on the query ("Nvidia's margin?" → financials only;
   "should I buy Nvidia?" → all three).
2. **Mandates are worker names only.** No per-worker instructions. That means
   no `Send()`: a conditional edge after dispatch returns a list of node names.
   Instructions only become useful once a worker can act on them (likely with
   the reviewer loop).
3. **Dispatch uses Gemini** with structured output limited to the allowed
   worker names. Gemini chooses tools and never produces figures, so hard
   rule 1 holds.
4. **Workers are deterministic.** No LLM inside a worker: it calls its fetch
   tool and appends a `Finding`. Gemini is used only in parse_query, dispatch
   and synthesize.
5. **Fan-in uses plain edges, not an explicit join.** Each worker → synthesize.
   `add_edge([a, b, c], "synthesize")` would wait for all three and never fire
   when only one was dispatched.
6. **A failed worker doesn't stop the run.** It writes a `Finding` with
   `error` set. synthesize works with what arrived and says what is missing;
   it never fills gaps.
7. **Disambiguation stays in the UI.** `TickerResolution` gains `candidates`
   so the UI has options to show.
8. **Dispatch falls back to all three workers** when Gemini picks none or the
   call fails. The company is already resolved, so a vague question gets the
   full picture rather than another clarifying question.
9. **`Thesis` shape.** `summary` (answers the user's question first), then
   `bull_points` and `bear_points`, each a `ThesisPoint` (`claim` plus
   `evidence`: keys like `financials.gross_margin` or
   `derived.relative_return_30d`) and `missing` (what was unavailable, set in
   Python). The three `overall` paragraphs were dropped in decision 25. No buy/sell instruction:
   the report states a lean (decision 24), which is not an instruction. Evidence keys make every claim traceable to the data
   dict, so rule 1 can be checked rather than trusted.
10. **Cross-source arithmetic lives inside synthesize, not in state.**
    `build_data` (pure Python, rule 2) formats fractions as percentage strings,
    rounds the rest, and adds a `derived` section (currently
    `relative_return_30d` = stock minus sector 30-day return, only when both
    were fetched). The data dict goes to Gemini and is not stored in state, since the UI
    doesn't show it. Move it into state if a UI ever needs it.
11. **synthesize never crashes the run, and checks Gemini's output.** Evidence
    keys not present in the data dict are dropped with a warning. With no
    successful finding it returns a fixed "no data" thesis and does not call
    Gemini. If Gemini fails it returns a thesis whose summary says synthesis
    failed. `build_data(findings, mandates_dispatched)` builds the `missing`
    list (errored workers with the message, plus workers that weren't
    dispatched). `Thesis.missing` is always set from it in Python, never by
    Gemini (Gemini could omit items). Gemini's prompt leaves `missing` and
    undispatched workers out entirely and gets a separate "Research that
    failed" list, so its text never mentions workers dispatch didn't choose
    (it did, in live runs, when the list was in the prompt). A point whose
    evidence keys are all dropped is kept with empty `evidence`.
12. **Ticker matching is ranked, not plain substring.** `resolve_ticker` tries
    four tiers and uses only the best non-empty one: the exact name (so a
    candidate the user picked always resolves), then the name starts with the
    query as a whole word ("Ford" → Ford Motor, not Ashford), then the query
    as a whole word anywhere, then plain substring. Several matches in the
    chosen tier are `ambiguous` with `candidates`, so "Apple" and "Alphabet"
    still ask which one. Substring-only matching was fine for 18 rows but made
    "Meta", "Visa" and "Intel" ambiguous once the list grew.
13. **Ticker data is generated, not hand-edited.** `src/tools/data/tickers.csv`
    (`company,ticker,exchange`) is rebuilt by `scripts/build_tickers.py` from
    NASDAQ Trader's symbol directory (US common equity only: no ETFs, test
    symbols, warrants, rights, preferreds, notes or units) and the FTSE 100,
    FTSE 250 and FTSE SmallCap tables on Wikipedia (UK). Tickers are in Yahoo
    Finance form, which is what the fetch tools use: `BRK-B`, `HSBA.L`. Names
    that would collide get the ticker appended, e.g. `Berkshire Hathaway Inc.
    (BRK-B)`.

14. **The API layer is a thin adapter.** `api/index.py` only turns HTTP into
    `graph.invoke({"user_query": ...})` and the validated `AgentState` back
    into JSON (`model_dump(mode="json")`, the same state the debug UI shows).
    No business logic, and `src/` is unchanged. *Updated by decisions 20–22:*
    it now calls `run_with_trace` and returns `build_reply(state)` plus the
    trace instead of the raw state, at `POST /api/research`.
    - **Sync request first.** `POST /research` blocks until the run finishes
      (a plain `def`, so FastAPI runs it in a threadpool). Streaming and
      job + poll stay as later steps (see Deployment).
    - **Errors are hidden from clients.** Any exception is logged server-side
      with the traceback, and the client gets 500 `{"detail": "Research
      failed"}`. For local debugging only, `EXPOSE_ERRORS=1` adds an `error`
      field with `ExceptionType: message`. It is off by default and must not
      be set on a deployment.
    - **Input is validated at the edge.** `query` is stripped and must be 1–500
      characters, otherwise 422.
    - **CORS comes from the environment.** `ALLOWED_ORIGINS` (comma-separated,
      default `http://localhost:3000`), GET and POST only.
    - **Logging uses `logging.basicConfig` at INFO**, so the `advisor` lines
      (including run duration) show under uvicorn and in Vercel function logs.
15. **Gemini calls have a timeout and one retry; the function limit is 100 s.**
    The first live runs hit `503 UNAVAILABLE` ("high demand") from
    `gemini-3.8-flash` and one request hung for minutes, because the client had
    no timeout. `src/llm.py` now sets a 20 s timeout per request and 2 attempts
    (one retry; the SDK retries 408, 429 and 5xx with backoff). A run makes
    about three sequential calls, so the worst case is roughly 3 × 2 × 20 s plus
    backoff. That can pass 100 s only if every call hangs, and then Vercel ends
    the function at `maxDuration` 100 (`vercel.json`), down from the earlier 300
    s. A normal run is expected to be ~10–40 s (not yet timed live). Retry
    attempts are not counted per run in the logs. The model was then switched
    to `gemini-3.1-flash-lite`, and a live run through the API worked. Falling
    back to another model on retry is in the Backlog.

16. **Chat UI is Next.js on Vercel; each message is an independent run.**
    A chat (header greeting, example prompts, message list, composer) at the
    repo root (`app/`, `components/`, `lib/`), in the same Vercel project as
    the API. Listed in CLAUDE.md's Stack. Plain CSS ported from the prototype
    artifact, light and dark themes.
    - **No graph memory.** The UI keeps the conversation; the graph stays
      stateless (decision 19). True follow-ups ("what about its margins?")
      still need a checkpointer and `thread_id`; revisit with the reviewer
      loop, when a pause would come after expensive steps. A checkpointer on
      Vercel needs an outside store (Redis or Postgres), since in-memory and
      SQLite savers don't survive across function instances.
    - **"Researching…" indicator while it runs,** not per-node progress. Live
      progress needs a streaming endpoint (request model step 2); not done.
    - **Every report carries the AI disclaimer,** and so does the composer.
    - **"Check traces"** opens a right-hand drawer for the latest run only: the
      graph (ran / failed / not chosen / not reached, with timings) and then
      one row per step (decision 20). There is no run history.
    - **Past chats come from Supabase** later, and the `runs` table may gain a
      `conversation_id`.
17. **Evals are deterministic and quota-aware; the dataset lives in LangSmith.**
    - **Source of truth is the LangSmith dataset `bull-bear-agent`,** because
      examples are added from traces in the LangSmith UI.
      `evals/dataset.json` (9 examples) only seeds it once
      (`scripts/run_evals.py --seed`, which refuses if the dataset exists).
      Git doesn't version the dataset; LangSmith keeps its version history.
    - **Expected-output schema** for an example (every key optional; a metric
      without its key is skipped): `status` (`resolved` | `ambiguous` |
      `not_found` | `clarify`), `ticker`, `candidates_include` (list),
      `required_workers`, `allowed_workers` (default: all three). With no
      `status`, thesis metrics run whenever the run resolved.
    - **Quota:** free-tier Gemini, so `--dry-run` prints the call estimate
      (the seed set is ~21 calls for a full run), `--mode routing` runs only
      parse_query and dispatch, `--only <ids>` picks examples (metadata `id`,
      or the first 8 characters of the example uuid), and examples run one at
      a time.
    - **Metrics** (`evals/evaluators.py`): `status`, `ticker`, `candidates`,
      `dispatch` (required ⊆ chosen ⊆ allowed), `thesis_present`,
      `evidence_valid`, `evidence_coverage` (share of points that cite data),
      `percent_grounded` (every "N%" in the text matches a data figure within
      0.5 pp, a rule 1 check), `missing_complete`, and since V1
      `verdict_stated` and `answer_present` (answer mode). The V1 additions
      are under "Evals for V1". `evidence_valid` should
      always be 1, since synthesize drops unknown keys; `evidence_coverage` is
      where dropped keys show up.
18. **Run persistence for debugging is LangSmith, not Supabase.** Every traced
    run (each node, Gemini prompts and responses, fetched data, final state,
    timings) is stored and searchable in LangSmith, and runs added to a
    dataset are kept there. Supabase is for app features (chat history,
    users) and is built with the chat UI. Revisit if traces are needed past
    LangSmith's retention, or SQL over runs is wanted.

19. **Clarifying questions resume with client-held state, not a checkpointer.**
    The graph still ends at the question; the next request carries what the
    first run knew. `POST /api/research` takes `{query}`, or
    `{query: answer, previous: {user_query, clarifying_question}}`, or
    `{query, chosen_company}`. `previous` becomes `AgentState.clarification`;
    parse_query then reads the original message, its question and the answer
    together (`parse_answer.md`). `chosen_company` skips Gemini and calls
    `resolve_ticker` on the exact name. Dispatch and synthesize get
    `AgentState.question_text` (the original question plus the Q&A). Not
    signed: the state holds only the user's own words, and every pick is
    looked up again.
20. **The API returns a run trace (`src/run_trace.py`).** `graph.stream`
    with `stream_mode=["tasks", "values"]` gives each node's start, finish and
    state update; `src/llm.py` records every Gemini call (node, prompt file,
    filled-in values, raw reply, seconds) through a context variable, so no
    LangSmith call is needed. The trace also lists node status (`ran`,
    `failed`, `skipped` = not chosen by dispatch) and how the run ended
    (`ask_user` or `report`). Worker error text appears only here.
21. **The user never sees raw state (`src/report.py`).** The reply has a
    `status` (`done`, `needs_answer`, `pick`, `not_found`, `no_report`) and,
    when done, a `Report`: summary, bull and bear points, `partial` (true only
    if a chosen worker failed) and, since decision 25, the verdict and
    `references`. No `missing`, no error text, nothing about unchosen
    workers. Blank points are dropped; an empty side shows "No clear … points"
    in the UI; the fallback theses become `no_report` and a plain "try again"
    message. The not-found dead end from the error-analysis log shows a
    friendly message; fixing parse_query to ask a question is still open.
22. **One Vercel project serves the chat and the API.** Next.js owns the
    pages; the FastAPI function serves `/health` and `/api/*` through rewrites
    (see Deployment). The interactive docs page is off in production, since
    nobody needs to try the API by hand there and it advertises an endpoint
    that spends Gemini quota.

23. **The number of workers decides the response mode.** `dispatch` sets
    `response_mode`: one worker means a narrow question and gets an answer
    card (`answer.md`: one to three sentences plus the figures, which Python
    takes straight from the data); two or more get the full report with a
    verdict. No extra Gemini call or classification: it follows from the
    worker choice, and the dispatch fallback (all workers) gives a report. A
    judgment question that needs only one source ("Is Nvidia's stock going
    up?") gets an answer card, since one source isn't enough for a verdict.
    Asking for the full report after an answer waits for multi-turn chat
    (checkpointer + store); for now the user asks a broader question.
24. **The verdict is scored in Python (`src/scoring.py`), not by the model.**
    Each figure becomes a signal (+1, 0, -1) against fixed thresholds; a
    horizon's lean is the signal average (>= +0.34 "Leans bullish", <= -0.34
    "Leans bearish", else "Mixed"). Short term (weeks) needs price history:
    30-day return vs sector (+-3 points; own return +-5% without sector data),
    trend vs the 20-day average, distance from the 30-day high (within 3% /
    15% or more below), sector backdrop. Long term (years) needs financials:
    gross margin (50% / 25%), operating margin (20% / 5%), revenue growth
    (15% / 0%), debt to equity (0.5 / 2.0), current ratio (1.5 / 1.0).
    Overall: the average of the horizons, or "Mixed" when one leans bullish
    and the other bearish. Confidence starts at high with three sources and
    medium with two, and drops a level when signals are split or daily
    volatility is above 4%. Figures are compared at their displayed
    precision, so the score always matches what the user sees. Gemini gets
    the verdict and must explain it; the `verdict_stated` eval checks the
    summary names the lean and not the opposite one. Not a reviewer: it runs
    once, before the text, and sends nothing back. The reviewer loop can
    later use it to reject a thesis that contradicts it.
    - **Known weak spots:** margin thresholds aren't sector-aware (Costco's
      ~13% gross margin scores -1 by design of its business), and there is no
      valuation signal, so "Leans bullish" can mean a good business at a high
      price. Both are in the Backlog.
25. **No "Overall" section; the summary sits in the verdict panel, and every
    reply lists its sources.** Summary, Overall and the verdict panel said the
    same thing three times. Now the summary (2-3 sentences: the answer, the lean
    and confidence, the main figures, and which horizon points which way) is
    the report's only prose, shown under the lean. In its place at the bottom,
    a collapsible "Sources" section on reports and answer cards, built in
    Python, not by Gemini: Gemini never fetches data (rule 1), so it has no
    citations to give, and Google Search grounding would bring in outside
    figures. Each tool attaches a `SourceInfo` (`src/tools/sources.py`): the
    Yahoo Finance pages, the period (30 trading days, or the two fiscal years
    compared), the fetch time, the raw values read (closes, revenue, debt...)
    and how each field is calculated. `src/report.py` turns it into one
    `Reference` per finding, listing the figures the reply used (verdict
    signals plus cited evidence) with their method; the relative return sits
    under the sector source. `build_data` leaves `source` out, so none of it
    reaches the prompt. A section, not a `/references` page: runs aren't
    stored, so a page would have nothing to load. The note says yfinance is
    unofficial and can differ slightly from filings.
## State schema (`src/state.py`)

Pydantic `AgentState`. Nodes receive the model instance and return a partial
dict of only the changed keys.

| Field | Type | Writer |
|---|---|---|
| `user_query` | `str` | input |
| `clarification` | `Optional[Clarification]` (question, answer) | input, when resuming (decision 19) |
| `chosen_company` | `Optional[str]` | input, when the user picked a candidate |
| `company_name` | `Optional[str]` | parse_query |
| `resolution` | `Optional[TickerResolution]` | parse_query |
| `clarifying_question` | `Optional[str]` | parse_query |
| `mandates_dispatched` | `list[WorkerName]` | dispatch |
| `response_mode` | `"answer"` (one worker) or `"report"` | dispatch |
| `findings` | `Annotated[list[Finding], operator.add]` | workers |
| `thesis` | `Optional[Thesis]` | synthesize (report mode) |
| `verdict` | `Optional[Verdict]` (`src/scoring.py`) | synthesize (report mode) |
| `answer` | `Optional[Answer]` (text + evidence keys) | synthesize (answer mode) |
| `ticker` | read-only property from `resolution` | — |
| `question_text` | read-only property: `user_query` plus any clarifying Q&A | — |

- `Finding` = `source: WorkerName` + `data` (one of the three tool models)
  **or** `error: str`, never both.
- `WorkerName` = `Literal["price_history", "sector_performance", "financials"]`.
- **Reducer rule:** a key needs a reducer only if several nodes write it in
  the same step. Without one, LangGraph raises `InvalidUpdateError`. Keys
  written in different steps just overwrite. Only `findings` has one.
- No separate stored `ticker`, so it can't drift from `resolution`.
- `review_round` is added when the reviewer is built.

## Deployment

Target host is **Vercel**, and the API is deployed there (project
`bull-bear-agent`, production alias `bull-bear-agent.vercel.app`). Streamlit
can't run there: it needs a long-running server with a WebSocket per browser,
and Vercel runs short-lived functions.

```
Next.js (React) frontend ──HTTP──→ FastAPI (Vercel Python function) ──→ graph.invoke(...)
```

- Keep Streamlit as the local debug UI until synthesize works end to end.
  Building a React UI earlier means reworking it each time the state changes.
- **Why FastAPI.** The Next.js frontend runs JavaScript and can't run the
  Python graph, and `GEMINI_API_KEY` must stay server-side. FastAPI is a thin
  HTTP layer: `POST /research {query}` → `graph.invoke({"user_query": query})`
  → final state as JSON. It holds no business logic, and `src/` is unchanged.
  The Pydantic state serialises directly. Any Python HTTP handler would work;
  FastAPI was chosen for native Pydantic, Vercel Python support, local
  `uvicorn` runs and the `/docs` page.
- `src/` doesn't change (hard rule 3). Only the UI layer is replaced.
- The CLAUDE.md Stack section now lists FastAPI (`api/index.py`) as the HTTP
  layer for deploys and Streamlit as the local debug UI.
- `requirements.txt` (runtime only, pinned) and `requirements-dev.txt` exist.
- `vercel.json` sets `maxDuration` to 100 and `includeFiles: "src/**"` for
  `api/index.py`, so `tickers.csv` and the prompt files are bundled.
  With the FastAPI preset, Vercel routed every path to the app, and a first
  version that rewrote `/(.*)` to `/api/index` made FastAPI see that path and
  return 404 for `/health` and `/docs`. The project now uses the Next.js preset
  with rewrites in `next.config.ts` (decision 22); check `/health` and
  `/api/research` on each preview.
- `.vercelignore` excludes tests, scripts, `src/temp/`, `app.py`, `.env`,
  `.venv`, `__pycache__`, `docs/`, `.env.local` and `.vercel`. The root
  `app.py` is Streamlit, so it is excluded and `api/index.py` is the
  entrypoint.
- Env vars `GEMINI_API_KEY` and `ALLOWED_ORIGINS` are set in the Vercel
  project (Preview and Production, marked sensitive), never in files.
  `EXPOSE_ERRORS` is not set there and must not be.
- **Git is connected** (GitHub `fknight0609/bull-bear-agent`). A push to any
  branch builds a preview and a PR gets a Vercel comment with its link. A
  merge into `main` deploys to production automatically.
- **A project's first deployment goes to production.** Ours did, so the first
  (broken-rewrite) build briefly sat behind the production alias until a
  `--prod` deploy and then the PR merge replaced it.
- **The production domain is public.** Deployment Protection covers previews
  but not the production alias, so anyone who finds the URL can call
  `POST /research` and use Gemini quota. Accepted for now; see Backlog.
- `vercel curl` against a protected preview created a "Protection Bypass for
  Automation" secret on the project. It stays until revoked (Project Settings →
  Deployment Protection).
- Check the deployed app with `vercel curl <url>/health` (previews) or plain
  `curl` (production). Function logs: dashboard → Logs, or
  `vercel logs --deployment <url>`.

**Check before committing to Vercel for the backend:**
1. **Function timeout.** Limits per the Vercel docs (checked 2026-11-18):
   Hobby 300 s default and max; Pro/Enterprise 300 s default, 800 s max
   (1800 s in beta). We set 100 s on purpose (decision 15). One live run on
   the preview took 24 s ("What is Nvidia's gross margin?", one worker, so a
   three-worker query will take longer). The Hobby plan is for
   non-commercial use only.
2. **Bundle size.** Checked: the function is 70.7 MB, and the build took
   about 35 s.

**Fallback:** keep the frontend on Vercel and host only the Python API on
Cloud Run or Render. The frontend code stays the same.

**Next.js and FastAPI in one project (decision 22).**
- `vercel.json` sets `"framework": "nextjs"`; `api/index.py` still deploys as a
  Python function (`maxDuration` 100, `includeFiles: "src/**"`, frontend files
  excluded from its bundle).
- `next.config.ts` rewrites `/health` and `/api/*` to the Python function
  (to uvicorn on :8000 under `npm run dev`). `/home` redirects to `/`.
- Routes: `/` chat, `GET /health` (unchanged), `POST /api/research` (was
  `/research`, removed), `/api/docs` + `/api/openapi.json` (was `/docs`), off
  when `VERCEL_ENV=production`.
- The page and API share one origin, so production needs no CORS;
  `ALLOWED_ORIGINS` is for local development only.

**Request model, in order:**
1. Synchronous `POST /api/research` first.
2. Add streaming via `graph.stream()` if waiting with no feedback feels bad.
   This is still one request.
3. Async job + poll only if runs approach the limit (e.g. a reviewer loop with
   many rounds).

Vercel has no always-on workers. Vercel Workflows/Queues exist, but their
Python support is unverified. If real workers are needed, use Cloud Run or
Render.

**Risk:** the Gemini free-tier quota (~20 requests/day, ~3–4 per run) and
yfinance rate limits from cloud IPs will likely bind before any Vercel limit.
Gemini capacity errors (503) have already been seen locally; retries only
help for short spikes.

## Observability and evals: LangSmith

Goal: read a trace of every run (each node, each Gemini call, inputs and
outputs, timings) and score the agent against a fixed dataset.

**Tracing** (built)
- On only when `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` are set;
  `LANGSMITH_PROJECT` picks the project (default `default`). Local runs need
  no deployment: the process sends traces straight to LangSmith's cloud.
- LangGraph traces node spans itself. Gemini calls go through `google-genai`,
  so `src/llm.py` wraps the client with `langsmith.wrappers.wrap_gemini`
  (beta); each call shows its prompt, response and token usage under its node.
- `src/tracing.py`: `run_config(source)` names the root run `research` and
  tags it with the source (`api`, `streamlit`, `eval`) and the model;
  `flush_traces()` blocks until traces are sent. The API calls it in a
  `finally`, since Vercel can freeze the function on return; a flush error is
  logged and never fails the request.
- Ticker and dispatched workers are not tags (they are known only after
  parse_query); filter on the root run's outputs instead.
- Tags are inherited by every node span; the Gemini runs from `wrap_gemini`
  carry none. In the UI, `source` and `model` are under the run's Attributes
  (metadata); tags show as labels in the runs list. LangSmith also records
  `revision_id` (git commit, `-dirty` with uncommitted changes), so commit
  before an eval experiment to tie it to an exact code version.
- No `@traceable` decorators in our code: LangGraph records the root and
  every node, `wrap_gemini` records Gemini calls. Plain functions inside
  nodes (`resolve_ticker`, `fetch_*`, `build_data`) are not separate spans;
  decorate them only if a trace needs their inputs and outputs.
- **Open:** `api` doesn't separate local uvicorn from Vercel. Add an
  environment tag from `VERCEL_ENV` (`local` / `preview` / `production`) when
  production tracing is set up.
- **Vercel:** add the three `LANGSMITH_*` vars to the project settings, then
  confirm production traces arrive. Flushing adds a little latency per request.
- Traces contain user queries and fetched data; acceptable for this app.
- `src/` runs with tracing off (no key set); tests don't need LangSmith.

**Evals** (built; see decision 17)
- Live Gemini and yfinance calls, so not part of `pytest` (the evaluators
  themselves are unit-tested with fixtures). Run by hand, and before/after
  prompt or model changes.
- Later: an LLM judge for "summary answers the question", once error analysis
  shows it's needed.

**Evals for V1** (the next step; the V0 evals only knew one response shape)
- **Dataset schema:** add `response_mode` (`answer` | `report`) to the
  expected outputs, and examples that resume: a clarifying answer
  (`clarification`) and a picked candidate (`chosen_company`) as inputs, since
  the graph is stateless and both are ordinary runs.
- **New deterministic metrics:**
  - `response_mode`: matches the expected mode (follows from `dispatch`, but
    states the intent).
  - `specificity`: share of bull and bear points whose text states the value
    of a key they cite. The first V1 run (Nvidia, Nov 29) had most points
    without a figure (see the log), so this starts low.
  - `references_complete`: every successful finding has a reference and every
    figure the reply used appears in its calculations. Cheap; could also be a
    pytest test.
  - `summary_length`: the summary is 2-3 sentences (decision 25).
- **Existing metrics to keep:** `status`, `ticker`, `candidates`, `dispatch`,
  `evidence_valid`, `evidence_coverage`, `percent_grounded` (summary and
  points, plus the answer text), `verdict_stated`, `missing_complete`,
  `answer_present`.
- **LLM judge, only once hand labels exist:** `answers_question` and
  `evidence_relevance`, calibrated against 20-30 labelled runs.
- **Frozen-findings synthesize cases:** save the findings from a trace and
  run only synthesize, so the data stays fixed while prompts change (one
  Gemini call per case). Use these for the bullet-figure problem before
  touching the prompt again.
- **Order:** seed the dataset, run `--mode routing` (no synthesize calls),
  then a full baseline. Commit before each experiment so `revision_id` ties it
  to the code.

**Why before the reviewer loop:** the loop adds rounds and re-runs that are
hard to debug from the final state alone; traces show each round.

**Error analysis log** (findings from traces; each becomes an eval case and
is fixed separately, not as part of logging it)

| Query | What happened | Failure type |
|---|---|---|
| "Should I buy facebook stock" | Gemini extracted "Facebook"; `resolve_ticker` returned `no` (CSV lists "Meta Platforms, Inc. Class A"); `clarifying_question` stayed null, so the run ended with neither a question nor a thesis. | **Silent dead end** on not-found (parse_query only asks a question when zero or several companies are extracted). **Alias / former name** not resolved. |
| "Tell me should I invest in a company that has recently in new because of their CEO's sex scandals" | No company extracted; generic clarifying question. Correct not to guess. | Clarifying question ignores the context. Event-based resolution needs a news/search tool, not model memory. No news data even once a company is named. |
| "Should I invest in ServiceNow" | All deterministic metrics 1.0, all three workers. Thesis states no figures; "underperforming the sector" cites `price_history.price_vs_sma20`; missed the ~33% one-week drop (real, not a split artefact) and the gross-vs-operating margin gap; `missing` empty although there is no news. | **Vague claims** (no figures), **irrelevant evidence**, **missed key story**, **incomplete use of data**, **doesn't frame the question**. |
| "What is Nvidia's gross margin?" | Correct: financials only, margin stated with evidence. | — (regression case) |
| "Should I buy Nvidia?" (V1, Nov 29, 2026) | Verdict, summary and sources correct; the summary quotes its figures. Most bull and bear points state no figure ("Exceptional profitability supports a strong long-term case") and leave the figures in `evidence`, even after two prompt changes. | **Vague claims** (no figures). Fix candidate: show each point's cited figures from Python (Backlog). |

Implications for the evaluators and the seed set:
- The seed `not-found` example expects `status: not_found` with no question,
  which is the silent dead end above; it should expect `clarify` once that is
  fixed.
- Passing every current metric doesn't mean a good thesis (ServiceNow).
  Candidate metrics: `specificity` (a claim states the value of a cited key,
  deterministic), `must_cite` (expected keys cited, deterministic),
  `evidence_relevance`, `uses_key_data` and `answers_question` (LLM judge,
  calibrated against hand labels).
- Feedback keys for hand labelling in LangSmith: `specificity`,
  `evidence_relevance`, `uses_key_data`, `honest_gaps`, `answers_question`,
  plus a categorical `failure_type`.
- Dataset splits: `regression` (must stay passing) and `capability`
  (expected to fail now, climbed). Reference outputs describe behaviour and
  evidence keys, not today's figures, since data is live. For synthesize
  capability cases, freeze the findings from the trace as input and run only
  synthesize (stable data, one Gemini call).

## Database: Supabase

Supabase is one Postgres database. "Vector" means the optional `pgvector`
extension in that same database, not a separate DB.

**Step 1: persist runs.** Write each finished run to a `runs` table from the
API layer (not from inside graph nodes). A write failure is logged and does
not fail the request.

**Step 2: pgvector + RAG (later).** The corpus isn't decided. Options: past
theses (find similar earlier research), or filings / earnings-call text (gives
synthesize qualitative context). Constraints:
- Retrieved text is tool-fetched data under rule 1: it goes into the prompt as
  given data with a source, and any figure taken from it needs an evidence
  key.
- Retrieval would be a deterministic worker (embed query, vector search),
  keeping decision 4. The embedding call is the one exception to "no LLM in
  workers"; decide whether that's acceptable or embed in dispatch.
- Embeddings via a Gemini embedding model; dimension fixed in the schema.

**Connection from Vercel:** use Supabase's pooled connection string
(transaction mode), since every function invocation opens a fresh connection.

What else it may store:
- **Research history (first use):** past queries and theses. Sketch of a
  `runs` table:

  | Column | Type | Note |
  |---|---|---|
  | `id` | uuid | primary key |
  | `user_query` | text | |
  | `ticker` | text | |
  | `thesis` | jsonb | the `Thesis` model |
  | `findings` | jsonb | optional |
  | `created_at` | timestamptz | |
  | `user_id` | uuid | later, with Supabase Auth |

- **Users and auth:** Supabase Auth, if the app gets logins.
- **Graph checkpointer:** LangGraph's Postgres checkpointer can use Supabase.
  This is separate from run history: `runs` holds finished results, while the
  checkpointer holds mid-run state. It is only needed for multi-turn
  clarification (see open questions), later.
- **Fetch cache:** store yfinance results to cut latency and rate-limit risk.

Constraints that carry over: credentials go in `.env`, tests don't make live
Supabase calls, and database access sits in its own module, not scattered
through the nodes.

## Backlog

- **Verdict: valuation and sector-aware margins (decision 24).** Add P/E (or
  similar) to `fetch_financials` and score it as a long-term signal; score
  margins against sector medians once those are fetched. Tune all thresholds
  from error analysis on real traces.
- **Sources: link the SEC filing (decision 25).** Look up the company's CIK
  and link the 10-K/10-Q the fiscal year came from, next to the Yahoo pages.
- **Figures next to each bull/bear point (decision 25).** Gemini tends to
  write points without numbers and leave the figures in `evidence`; showing
  each point's cited figures in Python would make them concrete without
  trusting the model to quote them.
- **"Give me the full report" after an answer card (decision 23).** Needs
  multi-turn chat: a checkpointer with an outside store (Redis or Postgres),
  built with Supabase chat history.

- **API key on `POST /research` (removed, re-add later).** The production URL
  is publicly reachable (Deployment Protection doesn't cover it) and every
  call uses Gemini quota. An `X-API-Key` header check, compared in constant
  time against an `API_KEY` env var, was built and then taken out for now.
  Re-add it before the URL is shared. Fail closed (503) when `API_KEY` is
  unset, so a deploy without the key isn't open. The key must be random, not
  derived from the repo owner or project name (the repo is public).

- **UI redo, then public sharing.** The current UI isn't ready to show. Do
  these with it, before the URL goes on a resume or LinkedIn:
  - Per-IP rate limit or daily request cap in `api/index.py`.
  - A "not financial advice" disclaimer, and a note that figures come from
    yfinance (unofficial, possibly stale).
  - A landing route or frontend at `/` (the bare URL returns 404 today).
  - Confirm the Gemini key has no billing attached, or use a dedicated key.
  - Decide how a frontend holds the API key. A key in browser JavaScript is
    public, so a real frontend should call the API through its own server-side
    route.
  - Check git history for committed secrets before linking the repo.

- **Model fallback on retry (not built).** Today a retry repeats the same
  model, so an overloaded model fails both attempts (seen with
  `gemini-3.8-flash`: 503s, then 504 `DEADLINE_EXCEEDED` twice). Instead, when
  a call fails with a retryable error (timeout, 408, 429, 5xx), retry on the
  next model in an ordered list. Sketch:
  - One helper in `src/llm.py` wraps `generate_content`. The three nodes call
    it instead of `client().models.generate_content`, and `MODEL` becomes an
    ordered `MODELS` list (e.g. `gemini-3.1-flash-lite`, then `gemini-3.7-flash`
    or another Flash model; to be picked and tested).
  - Fall back only on retryable errors. Bad requests and auth errors (400, 401,
    403) fail at once, since another model won't fix them.
  - Keep the total inside the 100 s function limit: one attempt per model with
    the 20 s timeout, and a cap on how many models to try per call.
  - Log which model answered and why it fell back. Every model in the list must
    support structured JSON output (`response_schema`), which the nodes use.
  - Check how the free-tier quota counts across models before relying on it.
  - Tests with a fake client; no live calls.

## Open questions

- **Run time of a full query:** a one-worker query took 24 s on Vercel. A
  "should I buy" query (all three workers) hasn't been timed, so whether 100 s
  holds with retries is unmeasured. Check the `Graph invoke took` log line.
- **Python version on Vercel:** the venv is 3.13 and CLAUDE.md says 3.12+. No
  version is pinned for the deployment, and the version Vercel used wasn't
  recorded.
- **yfinance from Vercel:** it worked on the one live run. Yahoo may still
  rate-limit or block cloud IPs under more traffic.

- **Ticker coverage:** UK is FTSE 100/250/SmallCap only (about 430 names, and
  the SmallCap table is partial), not every LSE listing. No free official UK
  list was found. yfinance coverage of every ticker is unchecked.
- **Aliases:** the lookup matches company names only, so "Google" (Alphabet)
  and "AMD" (Advanced Micro Devices) don't resolve. Needs an alias list or a
  Gemini suggestion checked against the CSV.
- **Dual listings:** a company listed in both the US and UK ("Shell", "HSBC",
  "AstraZeneca") comes back `ambiguous`. Decide whether to prefer the US line,
  or ask the user.
- **Exchange codes:** 10 rows have an unidentified exchange code in the NASDAQ
  Trader file and are labelled `US`. The column isn't used by the resolver.
- **Reviewer loop (later):** a `review_round` cap of 1–2. On a re-run,
  `operator.add` keeps the old finding next to the new one. Decide whether
  that's wanted, or use a reducer that replaces findings by `source`.
- **Multi-turn clarification:** answering a clarifying question and resuming
  needs a checkpointer and a `thread_id`. Not needed yet.
- **Stack section in CLAUDE.md:** LangSmith and Supabase are additions, so
  CLAUDE.md's Stack list needs updating when each one is built.
- **Supabase client:** `psycopg` with the pooled connection string, or
  `supabase-py` (REST). Not decided.
- **RAG corpus:** past theses vs. filings / transcripts (see Database).
