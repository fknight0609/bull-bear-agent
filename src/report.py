"""Turn a finished run's state into what the chat shows the user.

The user never sees raw state: no error text, no `missing` list, nothing about workers that
dispatch didn't choose. Those stay in the trace. Pure functions, no I/O."""

from typing import Literal, Optional

from pydantic import BaseModel

from src.nodes.synthesize import build_data
from src.scoring import Verdict
from src.state import AgentState

Status = Literal["done", "answer", "needs_answer", "pick", "not_found", "no_report"]

FIELD_LABELS = {
    "price_history.start_price": "Price 30 days ago",
    "price_history.end_price": "Latest price",
    "price_history.pct_change_30d": "30-day change",
    "price_history.high_30d": "30-day high",
    "price_history.low_30d": "30-day low",
    "price_history.drawdown_from_high": "From 30-day high",
    "price_history.avg_volume_30d": "Average daily volume",
    "price_history.volume_trend": "Volume trend (5-day vs 30-day)",
    "price_history.sma_5": "5-day average price",
    "price_history.sma_20": "20-day average price",
    "price_history.price_vs_sma20": "Price vs 20-day average",
    "price_history.volatility_30d": "Daily volatility (30 days)",
    "sector_performance.sector": "Sector",
    "sector_performance.etf_proxy": "Sector ETF",
    "sector_performance.pct_change_30d": "Sector 30-day change",
    "sector_performance.high_30d": "Sector ETF 30-day high",
    "sector_performance.low_30d": "Sector ETF 30-day low",
    "sector_performance.sma_20": "Sector ETF 20-day average",
    "sector_performance.price_vs_sma20": "Sector vs 20-day average",
    "sector_performance.volatility_30d": "Sector daily volatility",
    "financials.gross_margin": "Gross margin",
    "financials.operating_margin": "Operating margin",
    "financials.net_margin": "Net margin",
    "financials.revenue_growth_yoy": "Revenue growth (year over year)",
    "financials.debt_to_equity": "Debt to equity",
    "financials.current_ratio": "Current ratio",
    "financials.quick_ratio": "Quick ratio",
    "derived.relative_return_30d": "30-day return vs sector",
}


class Report(BaseModel):
    company_name: str
    ticker: str
    summary: str
    bull_points: list[str]
    bear_points: list[str]
    overall: list[str]
    partial: bool  # a worker dispatch chose failed, so some data is missing
    verdict: Optional[Verdict] = None  # None when no horizon could be scored


class Fact(BaseModel):
    label: str
    value: str


class AnswerCard(BaseModel):
    company_name: str
    ticker: str
    text: str
    facts: list[Fact]  # figures straight from the fetched data, never from the model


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
    answer: Optional[AnswerCard] = None  # answer


def _non_empty(items: list[str]) -> list[str]:
    return [i.strip() for i in items if i and i.strip()]


def _display(value: object) -> str:
    if isinstance(value, float):
        return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:,.2f}"
    return str(value)


def build_facts(state: AgentState, cited: list[str]) -> list[Fact]:
    """The figures behind an answer: the cited keys, or the whole section if none were cited."""
    data = build_data(state.findings, state.mandates_dispatched)
    values = {f"{section}.{field}": v for section, fields in data.items() if section != "missing" for field, v in fields.items()}
    keys = [k for k in cited if k in values] or list(values)
    return [Fact(label=FIELD_LABELS.get(k, k), value=_display(values[k])) for k in dict.fromkeys(keys)]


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
    if not resolution or resolution.is_present != "yes":
        return ChatReply(status="not_found")

    if state.response_mode == "answer":
        if state.answer is None or not state.answer.text.strip():
            return ChatReply(status="no_report")
        return ChatReply(
            status="answer",
            answer=AnswerCard(
                company_name=state.company_name or state.ticker or "",
                ticker=state.ticker or "",
                text=state.answer.text.strip(),
                facts=build_facts(state, state.answer.evidence),
            ),
        )

    if state.thesis is None:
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
            verdict=state.verdict,
        ),
    )
