"""30-day price/volume history and derived signals for a ticker, from yfinance."""

from typing import Literal, Optional

import yfinance as yf
from pydantic import BaseModel

from src.tools.sources import Link, RawFigure, SourceInfo, as_date, now, yahoo_url

LOOKBACK_DAYS = 30

METHODS = {
    "start_price": "Closing price on the first of the 30 trading days",
    "end_price": "Closing price on the last of the 30 trading days",
    "pct_change_30d": "(last close − first close) ÷ first close",
    "high_30d": "Highest close in the 30 trading days",
    "low_30d": "Lowest close in the 30 trading days",
    "drawdown_from_high": "(last close − 30-day high) ÷ 30-day high",
    "avg_volume_30d": "Average daily volume over the 30 trading days",
    "volume_trend": "Average volume of the last 5 days ÷ average of the 25 days before",
    "sma_5": "Average close of the last 5 trading days",
    "sma_20": "Average close of the last 20 trading days",
    "price_vs_sma20": "Last close compared with the 20-day average",
    "volatility_30d": "Standard deviation of the daily returns",
}


class PriceHistory(BaseModel):
    start_price: float
    end_price: float
    pct_change_30d: float
    high_30d: float
    low_30d: float
    drawdown_from_high: float
    avg_volume_30d: float
    volume_trend: float
    sma_5: float
    sma_20: float
    price_vs_sma20: Literal["above", "below"]
    volatility_30d: float
    source: Optional[SourceInfo] = None  # shown as a reference; never sent to Gemini


def fetch_price_history(ticker: str) -> PriceHistory:
    """Fetch the last 30 trading days of daily OHLCV data for `ticker` and derive summary stats."""
    history = yf.Ticker(ticker).history(period="3mo", interval="1d").tail(LOOKBACK_DAYS)
    if len(history) < LOOKBACK_DAYS:
        raise ValueError(f"Not enough trading history for '{ticker}': only {len(history)} days available")

    closes = history["Close"]
    volumes = history["Volume"]

    start_price = float(closes.iloc[0])
    end_price = float(closes.iloc[-1])
    high_30d = float(closes.max())
    sma_20 = float(closes.tail(20).mean())

    daily_returns = closes.pct_change().dropna()
    last_5d_avg_volume = float(volumes.tail(5).mean())
    prior_25d_avg_volume = float(volumes.iloc[:-5].mean())

    return PriceHistory(
        start_price=start_price,
        end_price=end_price,
        pct_change_30d=(end_price - start_price) / start_price,
        high_30d=high_30d,
        low_30d=float(closes.min()),
        drawdown_from_high=(end_price - high_30d) / high_30d,
        avg_volume_30d=float(volumes.mean()),
        volume_trend=last_5d_avg_volume / prior_25d_avg_volume,
        sma_5=float(closes.tail(5).mean()),
        sma_20=sma_20,
        price_vs_sma20="above" if end_price >= sma_20 else "below",
        volatility_30d=float(daily_returns.std()),
        source=SourceInfo(
            title=f"{ticker} daily prices",
            links=[Link(label=f"{ticker} price history", url=yahoo_url(ticker, "history"))],
            period_kind="daily",
            period_start=as_date(history.index[0]),
            period_end=as_date(history.index[-1]),
            fetched_at=now(),
            inputs=[
                RawFigure(label="First close", value=start_price, kind="price"),
                RawFigure(label="Last close", value=end_price, kind="price"),
                RawFigure(label="Highest close", value=high_30d, kind="price"),
                RawFigure(label="Lowest close", value=float(closes.min()), kind="price"),
                RawFigure(label="Average daily volume", value=float(volumes.mean()), kind="volume"),
            ],
            methods=METHODS,
        ),
    )
