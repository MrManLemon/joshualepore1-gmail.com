"""Factor 9 - Options flow: positioning in the listed options market.

Built from Yahoo option-chain snapshots (per-strike volume, open interest, implied vol).
This is NOT trade-level flow: free data has no sweeps, blocks or buyer/seller side, so
"call volume" can be call selling as well as buying. Treat it as a positioning read.

Sub-signals (expiries within `horizon_days`, at most `max_expiries`):
  * put/call volume ratio          lower than usual -> bullish
  * put/call open-interest ratio   lower than usual -> bullish
  * skew = OTM put IV - OTM call IV (~10% OTM, first expiry >= 14 days)
                                   more downside protection bid than usual -> bearish
  * unusual activity: strikes trading far above their open interest; net call vs put
    premium in those strikes -> direction

Also reported (display only, not scored): the move options price through the first
expiry after the report (ATM straddle / spot) vs the stock's average past post-report move.

Snapshot-only on free data -> excluded from the backtest.
"""
from __future__ import annotations

import math

import pandas as pd

from core.calendar import next_earnings
from core.normalize import centered, is_num, weighted_mean
from factors.base import PIT, Factor


def _mid(row) -> float | None:
    bid, ask, last = row.get("bid"), row.get("ask"), row.get("last")
    if is_num(bid) and is_num(ask) and bid > 0 and ask > 0 and ask >= bid:
        return (bid + ask) / 2
    return float(last) if is_num(last) and last > 0 else None


def _iv_near(df: pd.DataFrame, target: float, tol: float = 0.04) -> float | None:
    """IV at the strike closest to target, if within tol (fraction) and sane."""
    if df is None or df.empty:
        return None
    d = df[(df["iv"] > 0.03) & (df["iv"] < 3.0)]
    if d.empty:
        return None
    i = (d["strike"] - target).abs().idxmin()
    if abs(d.at[i, "strike"] / target - 1) > tol:
        return None
    return float(d.at[i, "iv"])


def implied_move_pct(chain: dict, spot: float) -> float | None:
    """ATM straddle price as % of spot."""
    calls, puts = chain.get("calls"), chain.get("puts")
    if calls is None or puts is None or calls.empty or puts.empty or not spot:
        return None
    common = sorted(set(calls["strike"]) & set(puts["strike"]), key=lambda k: abs(k - spot))
    for k in common[:3]:  # nearest strikes first; skip ones without a usable price
        c = _mid(calls[calls["strike"] == k].iloc[0].to_dict())
        p = _mid(puts[puts["strike"] == k].iloc[0].to_dict())
        if c and p:
            return (c + p) / spot * 100
    return None


def atm_iv(chain: dict, spot: float) -> float | None:
    """Average of call and put implied vol at the strike nearest spot (sane values only)."""
    ivs = [_iv_near(chain.get(side), spot, tol=0.05) for side in ("calls", "puts")]
    ivs = [v for v in ivs if v is not None]
    return sum(ivs) / len(ivs) if ivs else None


def event_move_pct(iv_before: float, t_before: float, iv_after: float, t_after: float) -> float | None:
    """Expected absolute earnings-day move (%) from the IV term structure around the report.

    Variance through the post-report expiry = normal daily variance + one jump. Using the
    pre-report expiry's IV as the normal rate: jump var = iv_after^2*t_after - iv_before^2*t_after.
    Expected |move| of a normal jump = sigma * sqrt(2/pi).
    """
    if not all(is_num(x) and x > 0 for x in (iv_before, t_before, iv_after, t_after)):
        return None
    jump_var = iv_after**2 * t_after - iv_before**2 * t_after
    if jump_var <= 0:
        return None
    return math.sqrt(jump_var) * math.sqrt(2 / math.pi) * 100


class OptionsFlowFactor(Factor):
    key = "options_flow"
    name = "Options flow"
    point_in_time = PIT.NONE
    pit_note = "Option chains are a current snapshot on free data (no historical chains); excluded from backtest."

    def get_data(self, ticker, as_of_date=None):
        if not self.ctx.is_live(as_of_date):
            return None
        exps = self.ctx.option_expiries(ticker)
        px = self.ctx.prices(ticker)
        if not exps or px is None or px.empty:
            return None
        c = self.cfg
        today = self.ctx.today
        spot = float(px["Close"].iloc[-1])
        dated = [(e, pd.Timestamp(e)) for e in exps]
        near = [e for e, d in dated if 0 <= (d - today).days <= int(c.get("horizon_days", 60))]
        near = near[: int(c.get("max_expiries", 5))]
        ne = next_earnings(self.ctx, ticker)
        earn_exp = pre_exp = None
        # Far from the report the event premium is too small a share of option prices to
        # isolate reliably (checked live: estimates scatter widely beyond ~30 days).
        if ne.date is not None and (ne.date - today).days <= int(c.get("implied_move_max_days", 30)):
            # first expiry that settles after the report is priced in, and the last one before it
            cutoff = ne.date + pd.Timedelta(days=1 if ne.timing == "AMC" else 0)
            earn_exp = next((e for e, d in dated if d >= cutoff), None)
            before = [e for e, d in dated if (d - today).days >= 3 and d < ne.date]
            pre_exp = before[-1] if before else None

        chains = {}
        for e in dict.fromkeys(near + [x for x in (earn_exp, pre_exp) if x]):
            ch = self.ctx.option_chain(ticker, e)
            if ch is not None:
                chains[e] = ch
        if not chains:
            return None

        cv = pv = coi = poi = cprem = pprem = 0.0
        unusual = []
        umin, uratio = float(c.get("unusual_min_volume", 250)), float(c.get("unusual_vol_oi_ratio", 1.5))
        for e in near:
            ch = chains.get(e)
            if ch is None:
                continue
            for side, df in (("C", ch["calls"]), ("P", ch["puts"])):
                if df is None or df.empty:
                    continue
                vol = df["volume"].fillna(0)
                oi = df["oi"].fillna(0)
                mids = df.apply(lambda r: _mid(r.to_dict()) or 0.0, axis=1)
                prem = float((vol * mids * 100).sum())
                if side == "C":
                    cv += vol.sum(); coi += oi.sum(); cprem += prem
                else:
                    pv += vol.sum(); poi += oi.sum(); pprem += prem
                hot = df[(vol >= umin) & (vol >= uratio * oi.clip(lower=1))]
                for i, r in hot.iterrows():
                    unusual.append({
                        "side": side, "strike": float(r["strike"]), "expiry": e,
                        "volume": int(r["volume"]), "oi": int(r["oi"]) if is_num(r["oi"]) else 0,
                        "premium": float(r["volume"] * (mids.loc[i] or 0) * 100),
                    })

        # Skew at the first expiry at least 14 days out (else the last near one)
        skew = None
        skew_exp = next((e for e, d in dated if e in chains and (d - today).days >= 14), near[-1] if near else None)
        if skew_exp in chains:
            put_iv = _iv_near(chains[skew_exp]["puts"], spot * 0.9)
            call_iv = _iv_near(chains[skew_exp]["calls"], spot * 1.1)
            if put_iv is not None and call_iv is not None:
                skew = put_iv - call_iv

        # Implied earnings move: isolate the jump from the term structure when an expiry
        # before the report exists; otherwise use the straddle only if it is close in
        # (a far-dated straddle mostly prices ordinary movement, not the report).
        imp, imp_method = None, None
        if earn_exp in chains:
            t_after = max((pd.Timestamp(earn_exp) - today).days, 1) / 365
            if pre_exp in chains:
                t_before = max((pd.Timestamp(pre_exp) - today).days, 1) / 365
                imp = event_move_pct(atm_iv(chains[pre_exp], spot), t_before, atm_iv(chains[earn_exp], spot), t_after)
                imp_method = "term structure" if imp is not None else None
            if imp is None and (pd.Timestamp(earn_exp) - today).days <= 14:
                imp = implied_move_pct(chains[earn_exp], spot)
                imp_method = "straddle" if imp is not None else None
        ev = self.ctx.earnings_events(ticker)
        moves = ev["reaction_pct"].dropna().abs().tail(8) if ev is not None and len(ev) else pd.Series(dtype=float)
        unusual.sort(key=lambda u: -u["premium"])
        return {
            "spot": spot,
            "call_volume": cv, "put_volume": pv, "call_oi": coi, "put_oi": poi,
            "call_premium": cprem, "put_premium": pprem,
            "skew": skew, "skew_expiry": skew_exp,
            "unusual": unusual[:10], "n_unusual_calls": sum(u["side"] == "C" for u in unusual),
            "n_unusual_puts": sum(u["side"] == "P" for u in unusual),
            "unusual_call_premium": sum(u["premium"] for u in unusual if u["side"] == "C"),
            "unusual_put_premium": sum(u["premium"] for u in unusual if u["side"] == "P"),
            "implied_move_pct": imp, "implied_move_expiry": earn_exp, "implied_move_method": imp_method,
            "hist_move_pct": float(moves.mean()) if len(moves) else None,
            "expiries_used": len([e for e in near if e in chains]),
        }

    def score(self, data):
        if not data:
            return None, "No listed options data (or historical date: options are snapshot-only)"
        c = self.cfg
        cv, pv = data.get("call_volume", 0) or 0, data.get("put_volume", 0) or 0
        if cv + pv < float(c.get("min_total_volume", 200)):
            return None, f"Thin options market ({int(cv + pv)} contracts traded) - not scored"
        comps, parts = [], []

        pc_vol = pv / cv if cv > 0 else None
        if pc_vol is not None:
            comps.append((centered(-math.log(max(pc_vol, 1e-3) / float(c.get("neutral_pc_volume", 0.7))), 0.6), 0.30))
            prem_tot = (data.get("call_premium") or 0) + (data.get("put_premium") or 0)
            share = f" (calls {data['call_premium'] / prem_tot * 100:.0f}% of premium)" if prem_tot > 0 else ""
            parts.append(f"P/C volume {pc_vol:.2f}{share}")
        coi, poi = data.get("call_oi", 0) or 0, data.get("put_oi", 0) or 0
        if coi > 0:
            pc_oi = poi / coi
            comps.append((centered(-math.log(max(pc_oi, 1e-3) / float(c.get("neutral_pc_oi", 0.8))), 0.6), 0.20))
            parts.append(f"P/C open interest {pc_oi:.2f}")
        skew = data.get("skew")
        if skew is not None:
            comps.append((centered(-(skew - float(c.get("neutral_skew", 0.03))), 0.06), 0.25))
            parts.append(f"put-call skew {skew * 100:+.1f} vol pts")
        uc, up = data.get("unusual_call_premium", 0) or 0, data.get("unusual_put_premium", 0) or 0
        nc, np_ = data.get("n_unusual_calls", 0), data.get("n_unusual_puts", 0)
        if uc + up > 0:
            comps.append((50 + 35 * (uc - up) / (uc + up), 0.25))
            top = (data.get("unusual") or [None])[0]
            top_s = (f"; top {top['side']} {top['strike']:g} {pd.Timestamp(top['expiry']):%b-%d} "
                     f"{top['volume']:,} vs {top['oi']:,} OI") if top else ""
            parts.append(f"unusual: {nc} call / {np_} put strikes{top_s}")
        else:
            parts.append("no unusual strikes")

        sc = weighted_mean(comps)
        if sc is None:
            return None, "Option chain had no usable volume or open interest"
        imp, hist = data.get("implied_move_pct"), data.get("hist_move_pct")
        if imp is not None:
            exp = data.get("implied_move_expiry")
            parts.append(f"options imply a ±{imp:.1f}% earnings move"
                         + (f" vs ±{hist:.1f}% avg past move" if hist is not None else ""))
        return sc, "; ".join(parts)

    def details(self, data):
        if not data:
            return None
        return {
            "implied_move_pct": None if data.get("implied_move_pct") is None else round(data["implied_move_pct"], 2),
            "implied_move_expiry": data.get("implied_move_expiry"),
            "implied_move_method": data.get("implied_move_method"),
            "hist_move_pct": None if data.get("hist_move_pct") is None else round(data["hist_move_pct"], 2),
            "unusual": [
                {**u, "premium": round(u["premium"])} for u in (data.get("unusual") or [])[:5]
            ],
        }
