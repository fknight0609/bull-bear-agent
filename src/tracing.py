"""LangSmith tracing helpers for the entrypoints (API, debug UI, eval script).

Tracing is on only when LANGSMITH_TRACING=true and LANGSMITH_API_KEY are set (.env locally,
project settings on Vercel). With them unset both helpers are harmless and nothing is sent."""

from langchain_core.tracers.langchain import wait_for_all_tracers
from langsmith.run_trees import get_cached_client
from langsmith.utils import tracing_is_enabled

from src.llm import MODEL


def run_config(source: str) -> dict:
    """Config for graph.invoke: names the root trace and tags it so runs can be filtered."""
    return {"run_name": "research", "tags": [source, MODEL], "metadata": {"source": source, "model": MODEL}}


def flush_traces() -> None:
    """Block until queued traces are sent. Needed on Vercel, where the process may freeze on return."""
    if not tracing_is_enabled():
        return
    wait_for_all_tracers()  # LangGraph node spans
    get_cached_client().flush()  # Gemini calls traced by wrap_gemini
