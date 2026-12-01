"""Factor registry. Order here = order in the output table."""
from factors.base import PIT, Factor, FactorResult
from factors.earnings_history import EarningsHistoryFactor
from factors.forward_outlook import ForwardOutlookFactor
from factors.market_trend import MarketTrendFactor
from factors.news_sentiment import NewsSentimentFactor
from factors.options_flow import OptionsFlowFactor
from factors.peer_earnings import PeerEarningsFactor
from factors.rsi import RSIFactor
from factors.stock_trend import StockTrendFactor
from factors.valuation import ValuationFactor

FACTOR_CLASSES: list[type[Factor]] = [
    EarningsHistoryFactor,
    StockTrendFactor,
    MarketTrendFactor,
    NewsSentimentFactor,
    ValuationFactor,
    RSIFactor,
    PeerEarningsFactor,
    ForwardOutlookFactor,
    OptionsFlowFactor,
]


def build_factors(ctx, include_pit: tuple[PIT, ...] | None = None) -> list[Factor]:
    """Instantiate factors; optionally keep only those with the given point-in-time support."""
    out = [cls(ctx) for cls in FACTOR_CLASSES]
    if include_pit is not None:
        out = [f for f in out if f.point_in_time in include_pit]
    return out


__all__ = ["PIT", "Factor", "FactorResult", "FACTOR_CLASSES", "build_factors"]
