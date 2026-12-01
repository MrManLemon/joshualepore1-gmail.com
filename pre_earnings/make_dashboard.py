"""Build an interactive HTML dashboard from live scores (+ the latest backtest, if any).

    python make_dashboard.py                      # tickers.txt + backtest_tickers.txt
    python make_dashboard.py NVDA AMD JPM         # specific tickers
    python make_dashboard.py -w tickers.txt

Writes results/dashboard.html - open it in any browser. Weights, thresholds and RSI mode
can be changed on the page; scores recompute instantly from the saved factor scores.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from core.calendar import next_earnings  # noqa: E402
from core.config import FACTOR_KEYS, load_config, resolve_path  # noqa: E402
from core.context import DataContext  # noqa: E402
from core.evaluation import (  # noqa: E402
    bucket_stats,
    recommendation_hit_rate,
    signal_summary,
    walk_forward,
    weighted_composite,
)
from factors import PIT, FACTOR_CLASSES, build_factors  # noqa: E402
from factors.rsi import RSIFactor  # noqa: E402
from score import read_watchlist  # noqa: E402

TEMPLATE = ROOT / "dashboard" / "template.html"


def score_one(ctx: DataContext, t: str) -> dict | None:
    px = ctx.prices(t)
    if px is None or len(px) < 30:
        return None  # no usable price history: not worth showing
    res = [f.evaluate(t) for f in build_factors(ctx)]
    rsi_d = RSIFactor(ctx).get_data(t)
    ne = next_earnings(ctx, t)
    info = ctx.info(t)
    spark = px["Adj Close"].iloc[-126:]
    pts = spark.values[::2].tolist()
    if (len(spark) - 1) % 2:  # keep the latest close as the last point
        pts.append(float(spark.iloc[-1]))
    return {
        "ticker": t,
        "name": info.get("shortName") or info.get("longName") or t,
        "sector": info.get("sector") or "",
        "mcap": info.get("marketCap"),
        "price": round(float(spark.iloc[-1]), 2),
        "chg6m": round(float(spark.iloc[-1] / spark.iloc[0] - 1) * 100, 1) if len(spark) > 1 else None,
        "spark": [round(float(v), 2) for v in pts],
        "rsi": round(rsi_d["rsi"], 1) if rsi_d else None,
        "factors": {
            r.key: {"score": None if r.score is None else round(r.score, 1), "expl": r.explanation} for r in res
        },
        "options": next((r.details for r in res if r.key == "options_flow" and r.details), None),
        "next": ne.date.strftime("%Y-%m-%d") if ne.date is not None else None,
        "days": ne.days_until(ctx.today),
        "confirmed": ne.confirmed,
        "timing": ne.timing,
        "notes": ne.notes,
    }


def score_stocks(ctx: DataContext, tickers: list[str], workers: int = 1) -> list[dict]:
    """Score tickers (optionally in parallel threads; the disk cache is thread-safe)."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    results: dict[str, dict] = {}
    done = 0
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futs = {pool.submit(score_one, ctx, t): t for t in tickers}
        for fut in as_completed(futs):
            t = futs[fut]
            done += 1
            try:
                rec = fut.result()
                if rec is not None:
                    results[t] = rec
                status = "ok" if rec else "skipped (no prices)"
            except Exception as exc:  # noqa: BLE001
                status = f"failed ({exc})"
            print(f"  [{done}/{len(tickers)}] {t}: {status}", flush=True)
    return [results[t] for t in tickers if t in results]


def large_cap_universe(n: int, min_cap: float = 10e9) -> list[str]:
    """Largest US-listed stocks by market cap from Yahoo's screener (one share class per company)."""
    import yfinance as yf
    from yfinance import EquityQuery as Q

    q = Q("and", [Q("eq", ["region", "us"]), Q("gt", ["intradaymarketcap", min_cap]),
                  Q("is-in", ["exchange", "NMS", "NYQ", "NGM", "NCM", "ASE"])])
    from core.clients import with_retries

    out, names = [], set()
    for off in range(0, 2000, 250):
        resp = with_retries(lambda: yf.screen(q, offset=off, size=250, sortField="intradaymarketcap", sortAsc=False),
                            attempts=4, base_delay=3, label="Yahoo screener")
        if resp is None:
            raise RuntimeError("Yahoo screener unavailable; try again in a minute")
        quotes = resp.get("quotes", [])
        for x in quotes:
            nm = (x.get("shortName") or x["symbol"]).lower()
            if x.get("quoteType") == "EQUITY" and nm not in names:
                names.add(nm)
                out.append(x["symbol"].upper())
        if len(quotes) < 250 or len(out) >= n:
            break
    return out[:n]


def backtest_summary(cfg: dict) -> dict | None:
    files = sorted(resolve_path(cfg, cfg["output"]["results_dir"]).glob("backtest_events_*.csv"))
    if not files:
        return None
    df = pd.read_csv(files[-1], parse_dates=["entry_date", "exit_date"])
    keys = [c.key for c in FACTOR_CLASSES if c.point_in_time != PIT.NONE and c.key in df.columns]
    keys = [k for k in keys if df[k].notna().any()]
    w = {k: 1 for k in keys}
    df["composite_eq"] = weighted_composite(df, keys, w, 3)
    oos, _ = walk_forward(df, keys, w, "xret_5d", int(cfg["backtest"]["min_train_years"]), 3)
    if oos.empty:
        return None
    th = cfg["thresholds"]
    sig = signal_summary(oos, {**{k: k for k in keys}, "composite": "composite_eq"}, {"5d": "xret_5d", "1d": "xret_1d"})
    b = bucket_stats(oos["composite_eq"], oos["xret_5d"], th, int(cfg["backtest"]["bootstrap_samples"]))
    return {
        "source": files[-1].name,
        "n_events": int(len(df)),
        "n_oos": int(len(oos)),
        "years": [int(oos["year"].min()), int(oos["year"].max())],
        "tickers": int(df["ticker"].nunique()),
        "signals": json.loads(sig.round(4).to_json(orient="records")),
        "buckets": json.loads(b.round(3).to_json(orient="records")),
        "hit": {k: round(v, 2) for k, v in recommendation_hit_rate(oos["composite_eq"], oos["xret_5d"], th).items()},
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("tickers", nargs="*")
    ap.add_argument("--watchlist", "-w")
    ap.add_argument("--out", help="Output HTML path (default results/dashboard.html)")
    ap.add_argument("--fragment", action="store_true", help="Omit the <!doctype>/meta prefix (for hosts that add their own)")
    ap.add_argument("--universe", type=int, default=0,
                    help="Also score the N largest US stocks by market cap (searchable on the page)")
    ap.add_argument("--universe-file", help="Also score every ticker in this file (one per line), searchable on the page")
    ap.add_argument("--workers", type=int, default=4, help="Parallel scoring threads (default 4)")
    ap.add_argument("--data-file", help="Write the data to this JSON file next to the HTML instead of inlining it")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.ERROR)
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    logging.getLogger("core.clients").setLevel(logging.ERROR)

    cfg = load_config()
    watch = [t.upper() for t in args.tickers]
    if args.watchlist:
        watch += read_watchlist(args.watchlist)
    if not watch:
        watch = read_watchlist(str(ROOT / "tickers.txt")) + read_watchlist(str(resolve_path(cfg, cfg["backtest"]["tickers_file"])))
    watch = list(dict.fromkeys(watch))
    tickers = list(watch)
    if args.universe:
        print(f"Fetching the {args.universe} largest US stocks...")
        tickers = list(dict.fromkeys(watch + large_cap_universe(args.universe)))
    if args.universe_file:
        tickers = list(dict.fromkeys(tickers + read_watchlist(args.universe_file)))

    ctx = DataContext(cfg)
    print(f"Scoring {len(tickers)} tickers with {args.workers} worker(s)...")
    stocks = score_stocks(ctx, tickers, args.workers)
    for s in stocks:
        s["watch"] = s["ticker"] in watch
    data = {
        "as_of": str(ctx.today.date()),
        "generated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d %H:%M UTC"),
        "config": {
            "weights": {k: cfg["weights"].get(k, 0) for k in FACTOR_KEYS},
            "thresholds": cfg["thresholds"],
            "min_factors": cfg["min_factors"],
            "warn_days": cfg["earnings_date"]["warn_days"],
            "rsi": cfg["factors"]["rsi"],
        },
        "stocks": stocks,
        "backtest": backtest_summary(cfg),
    }
    payload = json.dumps(data, separators=(",", ":"))
    html = TEMPLATE.read_text(encoding="utf-8")
    if args.data_file:
        Path(args.data_file).write_text(payload, encoding="utf-8")
        print(f"Wrote {args.data_file} ({len(payload) / 1e6:.2f} MB)")
    else:
        html = html.replace("/*__DATA__*/null", payload.replace("</", "<\\/"))
    if not args.fragment:
        html = (
            '<!doctype html>\n<html lang="en">\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n' + html + "\n</html>\n"
        )
    out = Path(args.out) if args.out else resolve_path(cfg, cfg["output"]["results_dir"]) / "dashboard.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
