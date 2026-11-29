"""Sector performance for a ticker, proxied by its SPDR sector ETF, from yfinance."""

from typing import Literal, Optional

import yfinance as yf
from pydantic import BaseModel

from src.tools.sources import Link, RawFigure, SourceInfo, as_date, now, yahoo_url

LOOKBACK_DAYS = 30

METHODS = {
    "sector": "The company's sector on its Yahoo Finance profile",
    "etf_proxy": "The SPDR sector ETF that tracks that sector",
    "pct_change_30d": "(ETF last close − ETF first close) ÷ ETF first close",
    "high_30d": "Highest ETF close in the 30 trading days",
    "low_30d": "Lowest ETF close in the 30 trading days",
    "sma_20": "Average ETF close of the last 20 trading days",
    "price_vs_sma20": "ETF last close compared with its 20-day average",
    "volatility_30d": "Standard deviation of the ETF's daily returns",
}

# yfinance's `sector` field uses GICS sector names; map each to its SPDR sector ETF.
SECTOR_ETF_MAP: dict[str, str] = {
    "Technology": "XLK",
    "Financial Services": "XLF",
    "Healthcare": "XLV",
    "Consumer Cyclical": "XLY",
    "Consumer Defensive": "XLP",
    "Industrials": "XLI",
    "Energy": "XLE",
    "Basic Materials": "XLB",
    "Utilities": "XLU",
    "Real Estate": "XLRE",
    "Communication Services": "XLC",
}


class SectorPerformance(BaseModel):
    sector: str
    etf_proxy: str
    pct_change_30d: float
    high_30d: float
    low_30d: float
    sma_20: float
    price_vs_sma20: Literal["above", "below"]
    volatility_30d: float
    source: Optional[SourceInfo] = None  # shown as a reference; never sent to Gemini


def fetch_sector_performance(ticker: str) -> SectorPerformance:
    """Resolve `ticker`'s sector to its SPDR sector ETF, then derive 30-day performance stats for that ETF."""
    sector = yf.Ticker(ticker).info.get("sector")
    if not sector:
        raise ValueError(f"No sector found for '{ticker}'")

    etf_proxy = SECTOR_ETF_MAP.get(sector)
    if etf_proxy is None:
        raise ValueError(f"No ETF proxy mapped for sector '{sector}'")

    history = yf.Ticker(etf_proxy).history(period="3mo", interval="1d").tail(LOOKBACK_DAYS)
    if len(history) < LOOKBACK_DAYS:
        raise ValueError(
            f"Not enough trading history for sector ETF '{etf_proxy}': only {len(history)} days available"
        )

    closes = history["Close"]
    start_price = float(closes.iloc[0])
    end_price = float(closes.iloc[-1])
    sma_20 = float(closes.tail(20).mean())
    daily_returns = closes.pct_change().dropna()

    return SectorPerformance(
        sector=sector,
        etf_proxy=etf_proxy,
        pct_change_30d=(end_price - start_price) / start_price,
        high_30d=float(closes.max()),
        low_30d=float(closes.min()),
        sma_20=sma_20,
        price_vs_sma20="above" if end_price >= sma_20 else "below",
        volatility_30d=float(daily_returns.std()),
        source=SourceInfo(
            title=f"{sector} sector, tracked by {etf_proxy}",
            links=[
                Link(label=f"{ticker} profile (sector)", url=yahoo_url(ticker, "profile")),
                Link(label=f"{etf_proxy} price history", url=yahoo_url(etf_proxy, "history")),
            ],
            period_kind="daily",
            period_start=as_date(history.index[0]),
            period_end=as_date(history.index[-1]),
            fetched_at=now(),
            inputs=[
                RawFigure(label=f"{etf_proxy} first close", value=start_price, kind="price"),
                RawFigure(label=f"{etf_proxy} last close", value=end_price, kind="price"),
            ],
            methods=METHODS,
        ),
    )
