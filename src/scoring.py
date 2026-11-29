"""Deterministic verdict: fetched figures -> signals -> lean per horizon -> overall lean + confidence.

Pure Python (hard rule 2), no I/O and no model. The same data always gives the same verdict;
synthesize passes it to Gemini, which explains it and cannot change it.

Each signal scores +1 (bullish), 0 or -1 (bearish) against the thresholds below. A horizon's lean
is the average of its signals. Short term needs price history (sector data adds to it); long term
needs financials. Thresholds are starting values, tuned through error analysis (docs/PLAN.md)."""

from typing import Literal, Optional

from pydantic import BaseModel

from src.tools.fetch_financials import Fundamentals
from src.tools.fetch_price_history import PriceHistory
from src.tools.fetch_sector_performance import SectorPerformance

Lean = Literal["leans_bullish", "mixed", "leans_bearish"]
Confidence = Literal["high", "medium", "low"]
Score = Literal[-1, 0, 1]

LEAN_CUTOFF = 0.34  # average >= +cutoff leans bullish, <= -cutoff leans bearish
HIGH_VOLATILITY = 0.04  # daily volatility above this lowers confidence one level
SPLIT_CUTOFF = 0.5  # bullish and bearish signals both present with |average| below this: split

# Short term (weeks): fractions, e.g. 0.03 = 3 percentage points.
RELATIVE_RETURN = (0.03, -0.03)  # stock minus sector, 30 days: above -> +1, below -> -1
OWN_RETURN = (0.05, -0.05)  # 30-day return, used when sector data is missing
DRAWDOWN = (-0.03, -0.15)  # from the 30-day high: at or above -> +1, at or below -> -1

# Long term (years): (bullish at or above, bearish below), except debt where lower is better.
GROSS_MARGIN = (0.50, 0.25)
OPERATING_MARGIN = (0.20, 0.05)
REVENUE_GROWTH = (0.15, 0.0)
DEBT_TO_EQUITY = (0.5, 2.0)  # at or below -> +1, above -> -1
CURRENT_RATIO = (1.5, 1.0)


class Signal(BaseModel):
    key: str  # evidence key, e.g. "financials.gross_margin"
    label: str
    value: str  # formatted for display
    score: Score
    rule: str  # the thresholds, in words


class HorizonView(BaseModel):
    lean: Lean
    average: float
    signals: list[Signal]


class Verdict(BaseModel):
    overall: Lean
    confidence: Confidence
    short_term: Optional[HorizonView] = None
    long_term: Optional[HorizonView] = None
    horizons_disagree: bool = False
    sources: int  # data sources that returned data (price, sector, financials)


def _shown(x: float) -> float:
    """Percent figures are compared at the precision they are displayed (0.1 point), so the score
    always matches the figure the user sees, and float noise (0.07 - 0.04) can't cross a threshold."""
    return round(x, 3)


def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def _points(x: float) -> str:
    return f"{x * 100:+.1f} pts"


def _at_least(value: float, bull: float, bear: float) -> Score:
    """Higher is better: >= bull -> +1, < bear -> -1."""
    return 1 if value >= bull else -1 if value < bear else 0


def _lean(average: float) -> Lean:
    if average >= LEAN_CUTOFF:
        return "leans_bullish"
    if average <= -LEAN_CUTOFF:
        return "leans_bearish"
    return "mixed"


def _view(signals: list[Signal]) -> HorizonView:
    average = round(sum(s.score for s in signals) / len(signals), 2)
    return HorizonView(lean=_lean(average), average=average, signals=signals)


def short_term_signals(price: PriceHistory, sector: Optional[SectorPerformance]) -> list[Signal]:
    signals: list[Signal] = []
    if sector is not None:
        relative = _shown(price.pct_change_30d - sector.pct_change_30d)
        bull, bear = RELATIVE_RETURN
        signals.append(Signal(
            key="derived.relative_return_30d", label="30-day return vs sector", value=_points(relative),
            score=1 if relative > bull else -1 if relative < bear else 0,
            rule="above +3 pts bullish, below -3 pts bearish",
        ))
    else:
        bull, bear = OWN_RETURN
        signals.append(Signal(
            key="price_history.pct_change_30d", label="30-day return", value=_pct(price.pct_change_30d),
            score=1 if _shown(price.pct_change_30d) > bull else -1 if _shown(price.pct_change_30d) < bear else 0,
            rule="above +5% bullish, below -5% bearish",
        ))

    up = price.price_vs_sma20 == "above" and price.sma_5 > price.sma_20
    down = price.price_vs_sma20 == "below" and price.sma_5 < price.sma_20
    signals.append(Signal(
        key="price_history.price_vs_sma20", label="Trend (20-day average)",
        value=f"price {price.price_vs_sma20}, 5-day {'above' if price.sma_5 > price.sma_20 else 'below'} 20-day",
        score=1 if up else -1 if down else 0,
        rule="price and 5-day average both above the 20-day bullish, both below bearish",
    ))

    near, far = DRAWDOWN
    dd = _shown(price.drawdown_from_high)
    signals.append(Signal(
        key="price_history.drawdown_from_high", label="Distance from 30-day high", value=_pct(dd),
        score=1 if dd >= near else -1 if dd <= far else 0,
        rule="within 3% of the high bullish, 15% or more below bearish",
    ))

    if sector is not None:
        up = sector.price_vs_sma20 == "above" and sector.pct_change_30d > 0
        down = sector.price_vs_sma20 == "below" and sector.pct_change_30d < 0
        signals.append(Signal(
            key="sector_performance.price_vs_sma20", label=f"Sector backdrop ({sector.etf_proxy})",
            value=f"{_pct(sector.pct_change_30d)} in 30 days, {sector.price_vs_sma20} 20-day average",
            score=1 if up else -1 if down else 0,
            rule="sector up and above its 20-day average bullish, down and below bearish",
        ))
    return signals


def long_term_signals(f: Fundamentals) -> list[Signal]:
    debt_bull, debt_bear = DEBT_TO_EQUITY
    return [
        Signal(key="financials.gross_margin", label="Gross margin", value=_pct(f.gross_margin),
               score=_at_least(_shown(f.gross_margin), *GROSS_MARGIN), rule="50% or more bullish, under 25% bearish"),
        Signal(key="financials.operating_margin", label="Operating margin", value=_pct(f.operating_margin),
               score=_at_least(_shown(f.operating_margin), *OPERATING_MARGIN), rule="20% or more bullish, under 5% bearish"),
        Signal(key="financials.revenue_growth_yoy", label="Revenue growth (year over year)",
               value=_pct(f.revenue_growth_yoy), score=_at_least(_shown(f.revenue_growth_yoy), *REVENUE_GROWTH),
               rule="15% or more bullish, below 0% bearish"),
        Signal(key="financials.debt_to_equity", label="Debt to equity", value=f"{f.debt_to_equity:.2f}",
               score=1 if round(f.debt_to_equity, 2) <= debt_bull else -1 if round(f.debt_to_equity, 2) > debt_bear else 0,
               rule="0.5 or less bullish, above 2.0 bearish"),
        Signal(key="financials.current_ratio", label="Current ratio", value=f"{f.current_ratio:.2f}",
               score=_at_least(round(f.current_ratio, 2), *CURRENT_RATIO), rule="1.5 or more bullish, under 1.0 bearish"),
    ]


def _lower(confidence: Confidence) -> Confidence:
    return {"high": "medium", "medium": "low", "low": "low"}[confidence]


def score(
    price: Optional[PriceHistory], sector: Optional[SectorPerformance], fundamentals: Optional[Fundamentals]
) -> Optional[Verdict]:
    """The verdict for whatever data arrived; None if no horizon can be scored."""
    short = _view(short_term_signals(price, sector)) if price is not None else None
    long = _view(long_term_signals(fundamentals)) if fundamentals is not None else None
    views = [v for v in (short, long) if v is not None]
    if not views:
        return None

    disagree = short is not None and long is not None and {short.lean, long.lean} == {"leans_bullish", "leans_bearish"}
    combined = sum(v.average for v in views) / len(views)
    overall: Lean = "mixed" if disagree else _lean(combined)

    sources = sum(x is not None for x in (price, sector, fundamentals))
    confidence: Confidence = {3: "high", 2: "medium"}.get(sources, "low")
    scores = [s.score for v in views for s in v.signals]
    if 1 in scores and -1 in scores and abs(combined) < SPLIT_CUTOFF:
        confidence = _lower(confidence)
    if price is not None and price.volatility_30d > HIGH_VOLATILITY:
        confidence = _lower(confidence)

    return Verdict(
        overall=overall, confidence=confidence, short_term=short, long_term=long,
        horizons_disagree=disagree, sources=sources,
    )
