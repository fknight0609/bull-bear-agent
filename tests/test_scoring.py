"""Verdict scoring: each threshold at and just past its boundary, then how signals combine."""

import pytest

from src.scoring import long_term_signals, score, short_term_signals
from tests.test_workers import FUNDAMENTALS, PRICE_HISTORY, SECTOR_PERFORMANCE


def by_key(signals):
    return {s.key: s.score for s in signals}


def price(**kw):
    return PRICE_HISTORY.model_copy(update=kw)


def sector(**kw):
    return SECTOR_PERFORMANCE.model_copy(update=kw)


def fundamentals(**kw):
    return FUNDAMENTALS.model_copy(update=kw)


NEUTRAL_FUNDAMENTALS = dict(
    gross_margin=0.3, operating_margin=0.1, revenue_growth_yoy=0.05, debt_to_equity=1.0, current_ratio=1.2
)


@pytest.mark.parametrize(
    "stock, etf, expected",
    [(0.08, 0.04, 1), (0.07, 0.04, 0), (0.01, 0.04, 0), (0.00, 0.04, -1)],  # +4, +3, -3, -4 points
)
def test_relative_return_thresholds(stock, etf, expected):
    signals = short_term_signals(price(pct_change_30d=stock), sector(pct_change_30d=etf))
    assert by_key(signals)["derived.relative_return_30d"] == expected


@pytest.mark.parametrize("change, expected", [(0.051, 1), (0.05, 0), (-0.05, 0), (-0.051, -1)])
def test_own_return_used_without_sector(change, expected):
    signals = by_key(short_term_signals(price(pct_change_30d=change), None))
    assert signals["price_history.pct_change_30d"] == expected
    assert "derived.relative_return_30d" not in signals
    assert "sector_performance.price_vs_sma20" not in signals


@pytest.mark.parametrize(
    "vs, sma5, expected",
    [("above", 108.0, 1), ("above", 100.0, 0), ("below", 100.0, -1), ("below", 108.0, 0)],  # sma_20 = 105
)
def test_trend(vs, sma5, expected):
    assert by_key(short_term_signals(price(price_vs_sma20=vs, sma_5=sma5), None))["price_history.price_vs_sma20"] == expected


@pytest.mark.parametrize("dd, expected", [(-0.03, 1), (-0.031, 0), (-0.149, 0), (-0.15, -1)])
def test_drawdown(dd, expected):
    assert by_key(short_term_signals(price(drawdown_from_high=dd), None))["price_history.drawdown_from_high"] == expected


@pytest.mark.parametrize(
    "vs, change, expected",
    [("above", 0.01, 1), ("above", -0.01, 0), ("below", -0.01, -1), ("below", 0.01, 0)],
)
def test_sector_backdrop(vs, change, expected):
    signals = short_term_signals(price(), sector(price_vs_sma20=vs, pct_change_30d=change))
    assert by_key(signals)["sector_performance.price_vs_sma20"] == expected


@pytest.mark.parametrize(
    "field, value, expected",
    [
        ("gross_margin", 0.50, 1), ("gross_margin", 0.49, 0), ("gross_margin", 0.25, 0), ("gross_margin", 0.24, -1),
        ("operating_margin", 0.20, 1), ("operating_margin", 0.05, 0), ("operating_margin", -0.10, -1),
        ("revenue_growth_yoy", 0.15, 1), ("revenue_growth_yoy", 0.0, 0), ("revenue_growth_yoy", -0.01, -1),
        ("debt_to_equity", 0.5, 1), ("debt_to_equity", 2.0, 0), ("debt_to_equity", 2.01, -1),
        ("current_ratio", 1.5, 1), ("current_ratio", 1.0, 0), ("current_ratio", 0.99, -1),
    ],
)
def test_long_term_thresholds(field, value, expected):
    assert by_key(long_term_signals(fundamentals(**{field: value})))[f"financials.{field}"] == expected


def test_all_bullish_with_three_sources_is_high_confidence():
    v = score(PRICE_HISTORY, SECTOR_PERFORMANCE, FUNDAMENTALS)
    assert (v.overall, v.confidence, v.sources) == ("leans_bullish", "high", 3)
    assert v.short_term.lean == v.long_term.lean == "leans_bullish"


def test_neutral_fundamentals_are_mixed():
    v = score(None, None, fundamentals(**NEUTRAL_FUNDAMENTALS))
    assert v.long_term.average == 0 and v.overall == "mixed"
    assert v.short_term is None


def test_opposite_horizons_disagree_and_overall_is_mixed():
    weak = price(pct_change_30d=-0.10, price_vs_sma20="below", sma_5=100.0, drawdown_from_high=-0.2)
    v = score(weak, sector(pct_change_30d=0.02), FUNDAMENTALS)
    assert v.short_term.lean == "leans_bearish" and v.long_term.lean == "leans_bullish"
    assert v.horizons_disagree and v.overall == "mixed"
    assert v.confidence == "medium"  # three sources, dropped one level for the split


def test_two_sources_start_at_medium():
    assert score(PRICE_HISTORY, None, FUNDAMENTALS).confidence == "medium"


def test_high_volatility_lowers_confidence():
    assert score(price(volatility_30d=0.05), SECTOR_PERFORMANCE, FUNDAMENTALS).confidence == "medium"


def test_no_scoreable_data_gives_no_verdict():
    assert score(None, SECTOR_PERFORMANCE, None) is None  # sector alone says nothing about the stock


def test_same_data_same_verdict():
    assert score(PRICE_HISTORY, SECTOR_PERFORMANCE, FUNDAMENTALS) == score(PRICE_HISTORY, SECTOR_PERFORMANCE, FUNDAMENTALS)
