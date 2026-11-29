"""Turn a finished run's state into what the chat shows the user.

The user never sees raw state: no error text, no `missing` list, nothing about workers that
dispatch didn't choose. Those stay in the trace. Pure functions, no I/O."""

from typing import Literal, Optional

from pydantic import BaseModel

from src.state import AgentState

Status = Literal["done", "needs_answer", "pick", "not_found", "no_report"]


class Report(BaseModel):
    company_name: str
    ticker: str
    summary: str
    bull_points: list[str]
    bear_points: list[str]
    overall: list[str]
    partial: bool  # a worker dispatch chose failed, so some data is missing


class Previous(BaseModel):
    """What the client sends back, with the user's answer, to resume after a clarifying question."""

    user_query: str
    clarifying_question: str


class ChatReply(BaseModel):
    status: Status
    question: Optional[str] = None  # needs_answer
    candidates: list[str] = []  # pick
    previous: Optional[Previous] = None  # needs_answer
    report: Optional[Report] = None  # done


def _non_empty(items: list[str]) -> list[str]:
    return [i.strip() for i in items if i and i.strip()]


def build_reply(state: AgentState) -> ChatReply:
    """Decide where the run ended and shape the user-facing reply."""
    if state.clarifying_question:
        return ChatReply(
            status="needs_answer",
            question=state.clarifying_question,
            previous=Previous(user_query=state.user_query, clarifying_question=state.clarifying_question),
        )
    resolution = state.resolution
    if resolution and resolution.is_present == "ambiguous" and resolution.candidates:
        return ChatReply(status="pick", candidates=resolution.candidates)
    if not resolution or resolution.is_present != "yes" or state.thesis is None:
        return ChatReply(status="not_found")

    thesis = state.thesis
    bull = _non_empty([p.claim for p in thesis.bull_points])
    bear = _non_empty([p.claim for p in thesis.bear_points])
    overall = _non_empty(thesis.overall)
    has_data = any(f.data is not None for f in state.findings)
    if not has_data or not (bull or bear or overall):  # the fixed "no data" / "synthesis failed" theses
        return ChatReply(status="no_report")

    return ChatReply(
        status="done",
        report=Report(
            company_name=state.company_name or state.ticker or "",
            ticker=state.ticker or "",
            summary=thesis.summary.strip(),
            bull_points=bull,
            bear_points=bear,
            overall=overall,
            partial=any(f.error is not None for f in state.findings),
        ),
    )
