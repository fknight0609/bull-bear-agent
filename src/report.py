"""Turn a finished run's state into what the chat shows the user.

The user never sees raw state: no error text, no `missing` list, nothing about workers that
dispatch didn't choose. Those stay in the trace. Pure functions, no I/O."""

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel

from src.nodes.synthesize import FALLBACK_SUMMARIES, build_data
from src.scoring import Verdict
from src.state import AgentState
from src.tools.sources import Link, RawFigure, SourceInfo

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


DERIVED_METHODS = {"derived.relative_return_30d": "Company's 30-day return − sector ETF's 30-day return"}


class Fact(BaseModel):
    label: str
    value: str


class Calculation(BaseModel):
    label: str
    value: str
    method: str


class Reference(BaseModel):
    """One data source behind the reply, built in Python from the tool's SourceInfo."""

    title: str
    publisher: str
    links: list[Link]
    period: str  # e.g. "Oct 17 – Nov 28, 2026 (30 trading days)"; empty when there is none
    fetched_at: datetime
    inputs: list[Fact]  # raw values read from the source
    calculations: list[Calculation]  # the figures the reply used, and how each was calculated


class Report(BaseModel):
    company_name: str
    ticker: str
    summary: str  # shown inside the verdict panel
    bull_points: list[str]
    bear_points: list[str]
    partial: bool  # a worker dispatch chose failed, so some data is missing
    verdict: Optional[Verdict] = None  # None when no horizon could be scored
    references: list[Reference] = []


class AnswerCard(BaseModel):
    company_name: str
    ticker: str
    text: str
    facts: list[Fact]  # figures straight from the fetched data, never from the model
    references: list[Reference] = []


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


def _values(state: AgentState) -> dict[str, object]:
    """Every "section.field" figure in the data dict, formatted as the prompt saw it."""
    data = build_data(state.findings, state.mandates_dispatched)
    return {f"{section}.{field}": v for section, fields in data.items() if section != "missing" for field, v in fields.items()}


def _answer_keys(state: AgentState, cited: list[str]) -> list[str]:
    """The keys behind an answer: the cited ones, or every key if none were cited."""
    values = _values(state)
    return list(dict.fromkeys([k for k in cited if k in values] or list(values)))


def build_facts(state: AgentState, cited: list[str]) -> list[Fact]:
    """The figures behind an answer: the cited keys, or the whole section if none were cited."""
    values = _values(state)
    return [Fact(label=FIELD_LABELS.get(k, k), value=_display(values[k])) for k in _answer_keys(state, cited)]


def _day(d: date) -> str:
    return f"{d:%b} {d.day}, {d.year}"


def _period(source: SourceInfo) -> str:
    start, end = source.period_start, source.period_end
    if source.period_kind == "daily" and start and end:
        return f"{_day(start)} – {_day(end)} (30 trading days)"
    if source.period_kind == "annual" and end:
        latest = f"Fiscal year ended {_day(end)}"
        return f"{latest}, compared with the year ended {_day(start)}" if start else latest
    return ""


def _money(value: float) -> str:
    sign = "−" if value < 0 else ""
    v = abs(value)
    for size, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if v >= size:
            return f"{sign}${v / size:,.2f}{suffix}"
    return f"{sign}${v:,.0f}"


def _raw(figure: RawFigure) -> str:
    if figure.kind == "price":
        return f"${figure.value:,.2f}"
    if figure.kind == "volume":
        return f"{figure.value / 1e6:,.1f}M shares" if figure.value >= 1e6 else f"{figure.value:,.0f} shares"
    return _money(figure.value)


def build_references(state: AgentState, used: list[str]) -> list[Reference]:
    """One reference per finding that carries a source, listing the figures in `used` that came from it.
    A source none of whose figures were used still lists all of them, so the user can see what was fetched."""
    values = _values(state)
    references = []
    for finding in state.findings:
        source = finding.data.source if finding.data is not None else None
        if source is None:
            continue
        section = finding.source
        keys = [k for k in used if k.startswith(f"{section}.") and k in values]
        if section == "sector_performance":
            keys += [k for k in used if k in DERIVED_METHODS and k in values]
        if not keys:
            keys = [f"{section}.{field}" for field in source.methods if f"{section}.{field}" in values]
        methods = {f"{section}.{field}": m for field, m in source.methods.items()} | DERIVED_METHODS
        references.append(
            Reference(
                title=source.title,
                publisher=source.publisher,
                links=source.links,
                period=_period(source),
                fetched_at=source.fetched_at,
                inputs=[Fact(label=f.label, value=_raw(f)) for f in source.inputs],
                calculations=[
                    Calculation(label=FIELD_LABELS.get(k, k), value=_display(values[k]), method=methods[k])
                    for k in dict.fromkeys(keys)
                    if k in methods
                ],
            )
        )
    return references


def _report_keys(state: AgentState) -> list[str]:
    """The figures a report used: the verdict's signals, then the thesis points' evidence."""
    keys: list[str] = []
    if state.verdict:
        for view in (state.verdict.short_term, state.verdict.long_term):
            keys += [s.key for s in view.signals] if view else []
    if state.thesis:
        keys += [k for p in state.thesis.bull_points + state.thesis.bear_points for k in p.evidence]
    return list(dict.fromkeys(keys))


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
                references=build_references(state, _answer_keys(state, state.answer.evidence)),
            ),
        )

    if state.thesis is None:
        return ChatReply(status="not_found")

    thesis = state.thesis
    bull = _non_empty([p.claim for p in thesis.bull_points])
    bear = _non_empty([p.claim for p in thesis.bear_points])
    summary = thesis.summary.strip()
    has_data = any(f.data is not None for f in state.findings)
    if not has_data or summary in FALLBACK_SUMMARIES or not (summary or bull or bear):
        return ChatReply(status="no_report")

    return ChatReply(
        status="done",
        report=Report(
            company_name=state.company_name or state.ticker or "",
            ticker=state.ticker or "",
            summary=summary,
            bull_points=bull,
            bear_points=bear,
            partial=any(f.error is not None for f in state.findings),
            verdict=state.verdict,
            references=build_references(state, _report_keys(state)),
        ),
    )
