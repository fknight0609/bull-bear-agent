"""Graph state schema shared by all nodes."""

import operator
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, model_validator

from src.scoring import Verdict
from src.tools.fetch_financials import Fundamentals
from src.tools.fetch_price_history import PriceHistory
from src.tools.fetch_sector_performance import SectorPerformance
from src.tools.resolve_ticker import TickerResolution

WorkerName = Literal["price_history", "sector_performance", "financials"]
ResponseMode = Literal["answer", "report"]  # answer: one worker, a direct reply; report: verdict + bull/bear


class Finding(BaseModel):
    """One worker's result: either its tool data or an error, never both."""

    source: WorkerName
    data: Optional[PriceHistory | SectorPerformance | Fundamentals] = None
    error: Optional[str] = None

    @model_validator(mode="after")
    def _exactly_one_of_data_or_error(self) -> "Finding":
        if (self.data is None) == (self.error is None):
            raise ValueError("Finding requires exactly one of data or error")
        return self


class ThesisPoint(BaseModel):
    """One claim in the thesis, with the data keys that support it."""

    claim: str
    evidence: list[str]  # keys into the synthesize data dict, e.g. "financials.gross_margin"


class Thesis(BaseModel):
    summary: str
    bull_points: list[ThesisPoint]
    bear_points: list[ThesisPoint]
    missing: list[str]
    overall: list[str] = []  # three short paragraphs; empty on the fallback theses


class Answer(BaseModel):
    """A direct reply to a narrow question (one worker dispatched)."""

    text: str
    evidence: list[str]  # keys into the synthesize data dict, e.g. "financials.gross_margin"


class Clarification(BaseModel):
    """The user's answer to a clarifying question from an earlier run (client-held state)."""

    question: str
    answer: str


class AgentState(BaseModel):
    user_query: str
    clarification: Optional[Clarification] = None  # input: set when resuming after a clarifying question
    chosen_company: Optional[str] = None  # input: candidate name the user picked after an ambiguous lookup
    company_name: Optional[str] = None
    resolution: Optional[TickerResolution] = None
    clarifying_question: Optional[str] = None
    mandates_dispatched: list[WorkerName] = []  # written only by dispatch
    response_mode: Optional[ResponseMode] = None  # written only by dispatch, from how many workers it chose
    findings: Annotated[list[Finding], operator.add] = []  # fan-in: each worker appends one
    thesis: Optional[Thesis] = None  # written only by synthesize, report mode
    verdict: Optional[Verdict] = None  # written only by synthesize, report mode (src/scoring.py)
    answer: Optional[Answer] = None  # written only by synthesize, answer mode

    @property
    def ticker(self) -> Optional[str]:
        return self.resolution.ticker if self.resolution else None

    @property
    def question_text(self) -> str:
        """The user's question for dispatch and synthesize, including any clarifying answer."""
        if self.clarification is None:
            return self.user_query
        return (
            f"{self.user_query}\n"
            f"(Asked: {self.clarification.question} The user answered: {self.clarification.answer})"
        )
