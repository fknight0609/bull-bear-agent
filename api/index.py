"""HTTP adapter for the research graph. No business logic: it turns HTTP into a graph run and
returns the user-facing reply (src/report.py) plus the run trace (src/run_trace.py).

Routes: GET /health, POST /api/research. The docs page (/api/docs) is off in production."""

import logging
import os
import time
from typing import Any, Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from src.graph import graph
from src.report import ChatReply, build_reply
from src.run_trace import RunTrace, run_with_trace
from src.tracing import flush_traces, run_config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("advisor")


def docs_enabled() -> bool:
    """The interactive docs page is for local runs and protected previews, never production."""
    return os.environ.get("VERCEL_ENV") != "production"


app = FastAPI(
    title="Financial Advisor API",
    docs_url="/api/docs" if docs_enabled() else None,
    redoc_url=None,
    openapi_url="/api/openapi.json" if docs_enabled() else None,
)

allowed_origins = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "http://localhost:3000").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


class PreviousTurn(BaseModel):
    """Client-held state: the run that ended with a clarifying question."""

    model_config = ConfigDict(str_strip_whitespace=True)

    user_query: str = Field(min_length=1, max_length=500)
    clarifying_question: str = Field(min_length=1, max_length=1000)


class ResearchRequest(BaseModel):
    """`query` alone starts a run. With `previous`, `query` is the user's answer to its question.
    With `chosen_company`, `query` is the original message and the user picked that candidate."""

    model_config = ConfigDict(str_strip_whitespace=True)

    query: str = Field(min_length=1, max_length=500)
    previous: Optional[PreviousTurn] = None
    chosen_company: Optional[str] = Field(default=None, min_length=1, max_length=200)


class ResearchResponse(ChatReply):
    trace: RunTrace


def graph_input(request: ResearchRequest) -> dict:
    if request.previous:
        return {
            "user_query": request.previous.user_query,
            "clarification": {"question": request.previous.clarifying_question, "answer": request.query},
        }
    if request.chosen_company:
        return {"user_query": request.query, "chosen_company": request.chosen_company}
    return {"user_query": request.query}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/research", response_model=ResearchResponse)
def research(request: ResearchRequest) -> Any:
    started = time.perf_counter()
    try:
        state_in = graph_input(request)
        log.info("Graph invoked: %s", state_in)
        state, trace = run_with_trace(graph, state_in, config=run_config("api"))
        log.info("Graph run took %.2fs", time.perf_counter() - started)
        log.info(
            "Graph finished: ticker=%s dispatched=%s findings=%s thesis=%s",
            state.ticker,
            state.mandates_dispatched,
            [(f.source, "error" if f.error else "ok") for f in state.findings],
            "yes" if state.thesis else "no",
        )
        reply = build_reply(state)
        return ResearchResponse(**reply.model_dump(), trace=trace)
    except Exception as e:
        # Server-side only: the client just gets "Research failed".
        log.exception("Graph failed after %.2fs: %s: %s", time.perf_counter() - started, type(e).__name__, e)
        content = {"detail": "Research failed"}
        if os.environ.get("EXPOSE_ERRORS") == "1":  # local debugging only; never set this on a deployment
            content["error"] = f"{type(e).__name__}: {e}"
        return JSONResponse(status_code=500, content=content)
    finally:
        try:
            flush_traces()
        except Exception:
            log.exception("Trace flush failed")  # tracing must never fail a request
