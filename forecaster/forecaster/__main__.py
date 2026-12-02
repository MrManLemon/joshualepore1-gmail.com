"""CLI.

  python -m forecaster fetch    --asset BTC [--days 30]
  python -m forecaster backtest --asset BTC [--days 30] [--offline]
  python -m forecaster mismatch --asset BTC
  python -m forecaster predict  --asset BTC --strike 59809.45 --expiry 19:15 --yes-price 54
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import backtest as bt
from .baseline import TailModel, prob_above
from .config import REPORTS_DIR, get_asset
from .data import ET, cme_globex_open, coinbase_ticker, fetch_kraken, get_bars
from .decide import decide
from .vol import annualized, per_second_variance


def parse_expiry(s: str) -> pd.Timestamp:
    """ISO timestamp, or HH:MM meaning today in US/Eastern (Robinhood shows ET)."""
    if len(s) <= 5 and ":" in s:
        today = pd.Timestamp.now(tz=ET).normalize()
        h, m = map(int, s.split(":"))
        ts = today + pd.Timedelta(hours=h, minutes=m)
    else:
        ts = pd.Timestamp(s)
        if ts.tz is None:
            ts = ts.tz_localize(ET)
    return ts.tz_convert("UTC")


def cmd_fetch(a):
    asset = get_asset(a.asset)
    df = get_bars(asset, "1m", a.days)
    print(f"{asset.name}: {len(df)} 1m bars {df.index[0]} -> {df.index[-1]}")
    if asset.kind == "futures":
        for iv in ("5m", "15m"):
            d = get_bars(asset, iv, 59)
            print(f"{asset.name}: {len(d)} {iv} bars {d.index[0]} -> {d.index[-1]}")


def cmd_backtest(a):
    asset = get_asset(a.asset)
    df = get_bars(asset, "1m", a.days, refresh=not a.offline)
    out = bt.run(df)
    bt.save(asset.name, out, REPORTS_DIR)
    best = out["best"]
    method, hl, dist = best.split("/")
    cfg = bt.Config(method, float(hl[2:]), dist)
    s = bt.attach_vol(bt.build_samples(df), df, cfg)
    np.save(REPORTS_DIR / f"baseline_{asset.name}_z.npy", bt.standardized_shocks(s))
    print(bt.report_markdown(asset.name, out))


def cmd_features(a):
    from . import residual
    asset = get_asset(a.asset)
    df = get_bars(asset, "1m", a.days, refresh=not a.offline)
    cfg, _, _ = _load_tail(asset.name)
    out = residual.run(df, cfg)
    residual.save(asset.name, cfg, out, REPORTS_DIR)
    print(residual.report_markdown(asset.name, cfg, out))


def cmd_mismatch(a):
    """Coinbase vs Kraken 1m closes, as a stand-in for 'single venue vs
    composite index' error, compared with the 15-minute move size."""
    asset = get_asset(a.asset)
    if asset.kind != "crypto":
        sys.exit("mismatch check is crypto-only; for futures pass --ref-price to predict (see README)")
    kr = fetch_kraken(asset.kraken)
    cb = get_bars(asset, "1m", 2)
    j = pd.concat([cb["close"].rename("cb"), kr["close"].rename("kr")], axis=1).dropna()
    bps = 1e4 * (j["cb"] / j["kr"] - 1)
    v = per_second_variance(cb, "gk", 30).iloc[-1]
    sd15 = 1e4 * np.sqrt(v * 900)
    print(f"{asset.name}: {len(j)} overlapping minutes")
    print(f"  Coinbase - Kraken close (bps): median {bps.median():+.2f}, mean |diff| {bps.abs().mean():.2f}, "
          f"p95 |diff| {bps.abs().quantile(.95):.2f}, max |diff| {bps.abs().max():.2f}")
    print(f"  current 15-min 1-sd move: {sd15:.1f} bps -> mean venue gap is "
          f"{bps.abs().mean()/sd15:.2f} sd of a 15-min move")
    print("  The settlement index is a multi-venue composite averaged over 60s, so the gap between it and "
          "Coinbase alone should be smaller than the venue-to-venue gap above.")


def _load_tail(asset_name: str):
    p = REPORTS_DIR / f"baseline_{asset_name}.json"
    if not p.exists():
        return bt.Config(), TailModel(), "default gk/hl30/normal (run `backtest` to select)"
    j = json.loads(p.read_text())
    best = j["best"]
    row = next(r for r in j["results"] if r["config"] == best)
    cfg = bt.Config(row["method"], row["halflife"], row["dist"])
    if cfg.dist == "t":
        tail = TailModel("t", nu=row["nu"], scale=row["scale"])
    elif cfg.dist == "normal_s":
        tail = TailModel("normal", scale=row["scale"])
    elif cfg.dist == "empirical":
        tail = TailModel("empirical", z=np.load(REPORTS_DIR / f"baseline_{asset_name}_z.npy"))
    else:
        tail = TailModel()
    return cfg, tail, f"{best} (backtest {j['data']['start'][:10]}..{j['data']['end'][:10]})"


def cmd_predict(a):
    asset = get_asset(a.asset)
    cfg, tail, cfg_note = _load_tail(asset.name)
    if a.dist:
        cfg = bt.Config(cfg.method, cfg.halflife, a.dist)
        zp = REPORTS_DIR / f"baseline_{asset.name}_z.npy"
        z = np.load(zp) if zp.exists() else None
        if a.dist != "normal" and z is None:
            sys.exit(f"--dist {a.dist} needs a backtest first")
        tail = {"normal": lambda: TailModel(), "normal_s": lambda: TailModel.fit_normal_scale(z),
                "t": lambda: TailModel.fit_t(z), "empirical": lambda: TailModel("empirical", z=z)}[a.dist]()
    df = get_bars(asset, "1m", 3, refresh=not a.offline)
    now = pd.Timestamp(a.now, tz="UTC") if a.now else pd.Timestamp(datetime.now(timezone.utc))
    expiry = parse_expiry(a.expiry)
    tau = (expiry - now).total_seconds()
    warnings, blocked = [], None

    s2 = float(per_second_variance(df, cfg.method, cfg.halflife).iloc[-1])
    last_bar_end = df.index[-1] + pd.Timedelta(minutes=1)
    staleness = (now - last_bar_end).total_seconds()

    proxy = float(df["close"].iloc[-1])
    if asset.kind == "crypto" and not a.offline and not a.now:
        try:
            proxy = coinbase_ticker(asset.coinbase)
            staleness = 0.0
        except Exception as e:
            warnings.append(f"ticker failed ({e!r}); using last 1m close")
    price = a.ref_price if a.ref_price else proxy
    if a.ref_price and abs(np.log(a.ref_price / proxy)) > 0.002:
        warnings.append(f"--ref-price {a.ref_price} differs from proxy {proxy:.4f} by "
                        f"{1e4*np.log(a.ref_price/proxy):+.0f} bps (basis/source mismatch); using --ref-price")
    if asset.kind == "futures" and not a.ref_price:
        warnings.append("no --ref-price given: comparing the strike to Yahoo's delayed front-month future. "
                        "If Robinhood settles on a different gold/oil price, this can be badly wrong.")
        if not a.allow_proxy:
            blocked = "futures need --ref-price (live settlement price from Robinhood) or --allow-proxy"

    if tau <= 0:
        blocked = "expiry is in the past"
    if asset.kind == "futures":
        if not cme_globex_open(now):
            blocked = "CME futures market closed now"
        elif not cme_globex_open(expiry - pd.Timedelta(seconds=1)):
            blocked = "CME futures market closed at expiry (daily 17:00-18:00 ET halt / weekend)"
    if staleness > (180 if asset.kind == "crypto" else 1200):
        msg = f"price data is {staleness/60:.0f} min old"
        if asset.kind == "futures" and not a.ref_price:
            blocked = blocked or msg + " (pass --ref-price)"
        else:
            warnings.append(msg)
    if 0 < tau < asset.settle_avg_seconds:
        warnings.append("inside the 60s averaging window: observed part approximated by current price")

    p = prob_above(price, a.strike, max(tau, 0), s2, asset.settle_avg_seconds, tail=tail) if tau > 0 else float(price >= a.strike)
    fp = REPORTS_DIR / f"features_{asset.name}.json"
    if tau > 0 and fp.exists():
        fj = json.loads(fp.read_text())
        if fj.get("adopt"):
            from . import residual
            from .features import all_features
            m = fj["model"]
            feats = all_features(df)
            feats = feats[feats.index <= now]
            row = feats.iloc[[-1]].copy()
            row["tau"], row["p_base"] = tau, p
            X, _, _ = residual.design(row, m["cols"], np.array(m["mu"]), np.array(m["sd"]))
            p_feat = float(residual.predict(X, np.array(m["w"]))[0])
            cfg_note += f" + features[{fj['chosen']}] ({p:.3f} -> {p_feat:.3f})"
            p = p_feat
        else:
            cfg_note += "; technical features tested, not adopted"
    d = decide(p, a.yes_price, a.no_price, a.fee_model, a.min_edge, blocked_reason=blocked)

    sd_bps = 1e4 * np.sqrt(s2 * max(tau, 0))
    print(f"{asset.name}  strike {a.strike}  expiry {expiry.tz_convert(ET):%Y-%m-%d %H:%M %Z}  "
          f"({tau/60:.1f} min left)")
    print(f"  price {price:.6g}  ({1e4*np.log(price/a.strike):+.1f} bps vs strike)  "
          f"vol {annualized(s2)*100:.0f}% ann, {sd_bps:.1f} bps to expiry  model {cfg_note}")
    print(f"  settlement: {asset.settle_index}{'' if asset.settle_verified else '  [UNVERIFIED]'}")
    for w in warnings:
        print(f"  ! {w}")
    print("  " + d.summary())
    if a.json:
        print(json.dumps({"p_yes": d.p_yes, "action": d.action, "ev_yes": d.ev_yes, "ev_no": d.ev_no,
                          "reason": d.reason, "warnings": warnings}))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="forecaster")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch"); f.add_argument("--asset", required=True); f.add_argument("--days", type=int, default=30)
    b = sub.add_parser("backtest"); b.add_argument("--asset", required=True); b.add_argument("--days", type=int, default=30)
    b.add_argument("--offline", action="store_true", help="use cached data only")
    ff = sub.add_parser("features", help="test technical features against the baseline")
    ff.add_argument("--asset", required=True); ff.add_argument("--days", type=int, default=30)
    ff.add_argument("--offline", action="store_true")
    m = sub.add_parser("mismatch"); m.add_argument("--asset", required=True)
    p = sub.add_parser("predict")
    p.add_argument("--asset", required=True)
    p.add_argument("--strike", type=float, required=True)
    p.add_argument("--expiry", required=True, help="HH:MM (today, ET) or ISO timestamp")
    p.add_argument("--yes-price", type=float, required=True, help="YES ask in cents")
    p.add_argument("--no-price", type=float, help="NO ask in cents (default 100 - YES)")
    p.add_argument("--ref-price", type=float, help="current settlement-reference price shown by Robinhood")
    p.add_argument("--fee-model", choices=("flat", "kalshi", "none"), default="flat")
    p.add_argument("--min-edge", type=float, default=3.0, help="minimum EV in cents after fees")
    p.add_argument("--dist", choices=("normal", "normal_s", "t", "empirical"), help="override tail model")
    p.add_argument("--allow-proxy", action="store_true", help="futures: trade off Yahoo price without --ref-price")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--now", help="override 'now' (UTC ISO), for replay/testing")
    p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    {"fetch": cmd_fetch, "backtest": cmd_backtest, "features": cmd_features, "mismatch": cmd_mismatch, "predict": cmd_predict}[a.cmd](a)


if __name__ == "__main__":
    main()
