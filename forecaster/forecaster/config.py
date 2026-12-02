"""Asset specs, settlement assumptions and fee defaults.

Everything marked UNVERIFIED should be checked against the contract's own
rules page in the Robinhood app ("Rules" / "Contract terms") before trading.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "data_cache"
REPORTS_DIR = ROOT / "reports"

# Seconds of index averaging at expiry. Kalshi's crypto 15-min rules (per
# third-party summaries of the rulebook) settle on the simple average of the
# CF Benchmarks Real-Time Index over the 60 seconds before the close.
DEFAULT_SETTLE_AVG_SECONDS = 60


@dataclass(frozen=True)
class AssetSpec:
    name: str
    kind: str                      # "crypto" | "futures"
    coinbase: str | None = None    # Coinbase Exchange product id
    kraken: str | None = None      # Kraken pair
    yahoo: str | None = None       # yfinance ticker
    settle_index: str = ""         # what we believe settles the contract
    settle_verified: bool = False
    settle_avg_seconds: int = DEFAULT_SETTLE_AVG_SECONDS
    proxy_note: str = ""
    extra: dict = field(default_factory=dict)


ASSETS: dict[str, AssetSpec] = {
    "BTC": AssetSpec(
        "BTC", "crypto", coinbase="BTC-USD", kraken="XBTUSD", yahoo="BTC-USD",
        settle_index="CF Benchmarks BRTI (Bitcoin Real-Time Index), 60s average before expiry",
        settle_verified=False,
        proxy_note="Coinbase BTC-USD is a BRTI constituent. Typical Coinbase-vs-composite gap is a few bps; "
                   "measure with `python -m forecaster mismatch --asset BTC`.",
    ),
    "ETH": AssetSpec(
        "ETH", "crypto", coinbase="ETH-USD", kraken="ETHUSD", yahoo="ETH-USD",
        settle_index="CF Benchmarks ETHUSD_RTI, 60s average before expiry (assumed same rule as BTC)",
        proxy_note="Coinbase ETH-USD is an index constituent.",
    ),
    "XRP": AssetSpec(
        "XRP", "crypto", coinbase="XRP-USD", kraken="XRPUSD", yahoo="XRP-USD",
        settle_index="CF Benchmarks XRP real-time index (assumed), 60s average before expiry",
        proxy_note="XRP has thinner books, so venue dispersion is larger than for BTC/ETH.",
    ),
    "GOLD": AssetSpec(
        "GOLD", "futures", yahoo="GC=F",
        settle_index="UNKNOWN: could be the CME GC front month or a spot gold (XAU/USD) reference",
        proxy_note="GC=F is the continuous front-month future (rolls on expiry). Spot-vs-front-month "
                   "basis is usually tens of dollars. Pass --ref-price with the live price Robinhood "
                   "shows so the strike is compared in the right units. Yahoo CME data is delayed ~10 min.",
    ),
    "WTI": AssetSpec(
        "WTI", "futures", yahoo="CL=F",
        settle_index="UNKNOWN: most likely the CME CL front month, but which month and price is unverified",
        proxy_note="CL=F is the continuous front-month (rolls monthly, with a jump at the roll). "
                   "Pass --ref-price. Yahoo CME data is delayed ~10 min.",
    ),
}
ALIASES = {"GC": "GOLD", "XAU": "GOLD", "CL": "WTI", "OIL": "WTI", "CRUDE": "WTI"}


def get_asset(name: str) -> AssetSpec:
    key = name.upper()
    key = ALIASES.get(key, key)
    if key not in ASSETS:
        raise KeyError(f"Unknown asset {name!r}; choose from {sorted(ASSETS)}")
    return ASSETS[key]


# ---- Fees -----------------------------------------------------------------
# UNVERIFIED defaults. Robinhood has advertised a $0.01/contract commission,
# and the exchange may add its own fee. Kalshi's published taker fee is
# ceil(0.07 * C * P * (1-P)) dollars per order. Check your actual fill
# confirmations and set these to match.
ROBINHOOD_COMMISSION = 0.01   # $ per contract
EXCHANGE_FEE_FLAT = 0.01      # $ per contract, used by fee_model="flat"
KALSHI_TAKER_RATE = 0.07      # used by fee_model="kalshi"
