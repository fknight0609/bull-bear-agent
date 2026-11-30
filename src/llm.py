"""Shared Gemini client and model name for the nodes that call Gemini."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from typing import Optional

from dotenv import load_dotenv
from google import genai
from google.genai import types
from langsmith.wrappers import wrap_gemini
from pydantic import BaseModel

MODEL = "gemini-3.1-flash-lite"

# A hung or overloaded Gemini call must fail fast: a run makes ~3 sequential calls and the
# Vercel function limit is 100s (vercel.json). Per call: 20s timeout, 2 attempts (one retry);
# the SDK retries 408/429/5xx (e.g. 503 "high demand") with backoff.
REQUEST_TIMEOUT_MS = 20_000
MAX_ATTEMPTS = 2

load_dotenv()


@lru_cache(maxsize=1)
def client() -> genai.Client:
    # wrap_gemini traces generate_content to LangSmith when LANGSMITH_TRACING=true; otherwise a no-op.
    return wrap_gemini(
        genai.Client(
            api_key=os.environ["GEMINI_API_KEY"],
            http_options=types.HttpOptions(
                timeout=REQUEST_TIMEOUT_MS,
                retry_options=types.HttpRetryOptions(attempts=MAX_ATTEMPTS),
            ),
        )
    )


class LLMCall(BaseModel):
    """One Gemini call, kept for the run trace the API returns."""

    node: str
    prompt: str  # prompt file name, e.g. "dispatch.md"
    variables: dict[str, str]  # values filled into the prompt template
    response: str  # Gemini's raw reply text
    seconds: float


_calls: ContextVar[Optional[list[LLMCall]]] = ContextVar("llm_calls", default=None)


@contextmanager
def record_llm_calls() -> Iterator[list[LLMCall]]:
    """Collect every Gemini call made inside the block (including in graph worker threads)."""
    calls: list[LLMCall] = []
    token = _calls.set(calls)
    try:
        yield calls
    finally:
        _calls.reset(token)


def note_llm_call(node: str, prompt: str, variables: dict[str, str], response: str, seconds: float) -> None:
    """Record a Gemini call if a `record_llm_calls` block is active; otherwise do nothing."""
    calls = _calls.get()
    if calls is not None:
        calls.append(LLMCall(node=node, prompt=prompt, variables=variables, response=response, seconds=seconds))
