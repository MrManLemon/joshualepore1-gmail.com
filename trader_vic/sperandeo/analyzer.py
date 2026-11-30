"""Runs every rule on one price history and explains where the stock is in
its trend, which rules fired, and why."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .fourday import FourDaySignal, four_day_rule
from .moving_avg import MACheck, daily_200, weekly_10
from .pattern2b import TwoB, TwoBWatch, find_2b
from .reversal123 import Reversal123, evaluate_123
from .risk import Target, TradePlan, atr, plan_trade
from .swings import LEVELS, Swing, SwingSet, build_swing_set
from .trend import Correction, TrendState, classify_trend, retracement_zone, secondary_corrections, trend_series
from .trend_stats import LegDistribution, TrendAge, current_leg, leg_distributions, trend_age
from .trendline import Trendline, sperandeo_trendline


@dataclass
class Config:
    lookback: int = 5                 # minor swing bars on each side
    intermediate_window: int = 1      # minor swings on each side for an intermediate pivot
    primary_window: int = 2           # intermediate swings on each side for a primary pivot
    level: str = "intermediate"       # trend level for the trendline / 1-2-3
    two_b_bars: int = 3
    two_b_extreme_lookback: int = 63
    four_day_run: int = 4
    four_day_min_bars: int | None = None   # None -> median of past intermediate legs (fallback 20)
    recent_bars: int = 15             # how many bars back an event counts as "recent"
    account: float = 100_000.0
    risk_pct: float = 0.01
    stop_atr_buffer: float = 0.25
    side: str | None = None           # force "long"/"short" for the trade plan


@dataclass
class RuleResult:
    number: int
    name: str
    fired: bool
    status: str
    details: list[str] = field(default_factory=list)


@dataclass
class CurrentCorrection:
    primary: str
    prior_start: Swing
    prior_end: Swing
    extreme: Swing
    close: float

    @property
    def max_retracement(self) -> float:
        return abs(self.extreme.price - self.prior_end.price) / abs(self.prior_end.price - self.prior_start.price)

    @property
    def retracement_now(self) -> float:
        return abs(self.close - self.prior_end.price) / abs(self.prior_end.price - self.prior_start.price)

    def explain(self) -> str:
        return (f"Secondary correction against the primary {self.primary}trend: the {self.prior_start.price:.2f} -> "
                f"{self.prior_end.price:.2f} swing has been retraced {self.max_retracement:.0%} at the extreme "
                f"({self.extreme.price:.2f}) and {self.retracement_now:.0%} at the last close -> "
                f"{retracement_zone(self.max_retracement)}.")


@dataclass
class Analysis:
    ticker: str
    df: pd.DataFrame
    cfg: Config
    swings: SwingSet
    trends: dict[str, TrendState]
    corrections: list[Correction]
    current_correction: CurrentCorrection | None
    trendline: Trendline | None
    r123: Reversal123 | None
    two_bs: list[TwoB]
    two_b_watch: list[TwoBWatch]
    fourday: list[FourDaySignal]
    four_day_min_bars: int
    ma200: MACheck
    ma10w: MACheck
    distributions: dict[str, dict[str, LegDistribution]]
    ages: dict[str, TrendAge | None]
    bench_ages: dict[str, TrendAge | None]
    plan: TradePlan | None = None
    rules: list[RuleResult] = field(default_factory=list)
    headline: str = ""

    @property
    def asof(self) -> pd.Timestamp:
        return self.df.index[-1]

    @property
    def close(self) -> float:
        return float(self.df["Close"].iloc[-1])

    def recent(self, i: int) -> bool:
        return i >= len(self.df) - self.cfg.recent_bars


# --------------------------------------------------------------------------

def _current_correction(df: pd.DataFrame, inter: list[Swing], primary_dir: str) -> CurrentCorrection | None:
    leg = current_leg(inter)
    if leg is None or primary_dir not in ("up", "down") or leg.direction == primary_dir:
        return None
    k = inter.index(leg.start)
    if k == 0:
        return None
    prior_start = inter[k - 1]
    if prior_start.price == leg.start.price:
        return None
    return CurrentCorrection(primary_dir, prior_start, leg.start, leg.end, float(df["Close"].iloc[-1]))


def _trade_plan(a: Analysis) -> TradePlan | None:
    cfg, df = a.cfg, a.df
    close = a.close
    trend = a.trends[cfg.level].direction
    minor_conf = [s for s in a.swings.minor if not s.provisional]
    buf = cfg.stop_atr_buffer * atr(df)

    side: str | None = None
    setup = ""
    inval: float | None = None
    inval_reason = ""
    r = a.r123
    if r is not None and r.confirmed and a.recent(df.index.get_loc(r.conditions[2].date)):
        side = "short" if r.signal == "bearish" else "long"
        setup = f"1-2-3 {r.signal} reversal"
        sw = r.retest_swing
        if sw is not None:
            inval, inval_reason = sw.price, f"retest swing {'high' if side == 'short' else 'low'} of {sw.date:%Y-%m-%d}"
        else:
            inval, inval_reason = a.trendline.extreme_price, "trend extreme"
    recent2b = [e for e in a.two_bs if a.recent(e.reversal_idx) and e.at_extreme]
    if recent2b and (side is None or recent2b[-1].reversal_idx > df.index.get_loc(r.conditions[2].date)):
        e = recent2b[-1]
        side = "short" if e.kind == "top" else "long"
        setup = f"2B {e.kind}"
        inval, inval_reason = e.extreme_price, f"2B {'high' if e.kind == 'top' else 'low'} of {df.index[e.extreme_idx]:%Y-%m-%d}"
    if side is None and trend in ("up", "down"):
        side = "long" if trend == "up" else "short"
        setup = f"with the {cfg.level} {trend}trend"
    if cfg.side in ("long", "short") and cfg.side != side:
        side, setup, inval = cfg.side, f"user-forced {cfg.side}", None
    if side is None:
        return None
    if inval is None:
        want_low = side == "long"
        cands = [s for s in minor_conf if (not s.is_high) == want_low and ((s.price < close) if want_low else (s.price > close))]
        if not cands:
            return None
        sw = cands[-1]
        inval, inval_reason = sw.price, f"last minor swing {'low' if want_low else 'high'} of {sw.date:%Y-%m-%d}"

    # targets: next intermediate swing level, next minor swing level, then the typical move size
    long = side == "long"
    targets: list[Target] = []
    for lvl in ("intermediate", "primary", "minor"):
        lv = [s for s in a.swings.level(lvl) if s.is_high == long and ((s.price > close) if long else (s.price < close))]
        if lv:
            s = min(lv, key=lambda x: abs(x.price - close))
            targets.append(Target(s.price, f"next {lvl} swing {'high' if long else 'low'} of {s.date:%Y-%m-%d}"))
    dist = a.distributions[cfg.level]["up" if long else "down"]
    if dist.count:
        leg = current_leg(a.swings.level(cfg.level))
        base = leg.start.price if leg is not None and leg.direction == ("up" if long else "down") else inval
        m = dist.median_pct()
        targets.append(Target(base * (1 + m) if long else base * (1 - m),
                              f"median {cfg.level} {'up' if long else 'down'} swing of {m:.1%} from {base:.2f}"))
    seen: set[float] = set()
    uniq = []
    for t in targets:
        if round(t.price, 4) not in seen:
            seen.add(round(t.price, 4))
            uniq.append(t)
    return plan_trade(side, setup, close, inval, inval_reason, uniq, cfg.account, cfg.risk_pct, buf)


# --------------------------------------------------------------------------

def analyze(ticker: str, df: pd.DataFrame, cfg: Config | None = None,
            benchmark: tuple[str, SwingSet] | None = None) -> Analysis:
    cfg = cfg or Config()
    if cfg.level not in LEVELS:
        raise ValueError(f"level must be one of {LEVELS}")
    if len(df) < 4 * cfg.lookback + 10:
        raise ValueError(f"{ticker}: only {len(df)} bars, not enough history")

    # 1. swings
    ss = build_swing_set(df, cfg.lookback, cfg.intermediate_window, cfg.primary_window)
    # 2. trends + secondary corrections
    trends = {lvl: classify_trend(ss.level(lvl), lvl) for lvl in LEVELS}
    pdir = trend_series(trends["primary"], df.index)
    corrections = secondary_corrections(ss.intermediate, pdir)
    cur_corr = _current_correction(df, ss.intermediate, trends["primary"].direction)
    # 3. trendline on the analysis level
    tstate = trends[cfg.level]
    tl = (sperandeo_trendline(df, tstate.direction, tstate.start.idx, ss.minor)
          if tstate.direction in ("up", "down") and tstate.start is not None else None)
    # 5. 2B (needed by the 1-2-3 for condition 2)
    inter_idx = {s.idx for s in ss.intermediate}
    two_bs, watch = find_2b(df, ss.minor, cfg.two_b_bars, cfg.two_b_extreme_lookback, inter_idx)
    # 4. 1-2-3
    twob_ext = None
    if tl is not None:
        kind = "top" if tl.direction == "up" else "bottom"
        twob_ext = {e.extreme_idx for e in two_bs if e.kind == kind}
    r123 = evaluate_123(df, tl, ss.minor, twob_ext)
    # 8. trend-age statistics (computed before 6 so "long move" can use them)
    dists = {lvl: leg_distributions(ss.level(lvl), lvl) for lvl in LEVELS}
    ages = {lvl: trend_age(ss.level(lvl), dists[lvl], lvl, last_idx=len(df) - 1) for lvl in LEVELS}
    bench_ages: dict[str, TrendAge | None] = {}
    if benchmark is not None:
        bname, bss = benchmark
        for lvl in LEVELS:
            bd = leg_distributions(bss.level(lvl), lvl)
            bench_ages[lvl] = trend_age(ss.level(lvl), bd, lvl, benchmark=bname, last_idx=len(df) - 1)
    # 6. four-day rule
    if cfg.four_day_min_bars is not None:
        min_bars = cfg.four_day_min_bars
    else:
        allb = [d.median_bars() for d in dists["intermediate"].values() if d.count >= 5]
        min_bars = int(round(min(allb))) if allb else 20
    fourday = four_day_rule(df, ss.intermediate, cfg.four_day_run, min_bars)
    # 7. moving averages
    ma200, ma10w = daily_200(df), weekly_10(df)

    a = Analysis(ticker, df, cfg, ss, trends, corrections, cur_corr, tl, r123, two_bs, watch, fourday, min_bars,
                 ma200, ma10w, dists, ages, bench_ages)
    # 10. risk / reward
    a.plan = _trade_plan(a)
    a.rules = _rule_results(a)
    a.headline = _headline(a)
    return a


# --------------------------------------------------------------------------
# Explanations
# --------------------------------------------------------------------------

def _rule_results(a: Analysis) -> list[RuleResult]:
    R: list[RuleResult] = []
    df, cfg = a.df, a.cfg
    ss = a.swings

    # 1
    lines = []
    for lvl in LEVELS:
        sw = [s for s in ss.level(lvl) if not s.provisional]
        prov = [s for s in ss.level(lvl) if s.provisional]
        last = sw[-2:] if len(sw) >= 2 else sw
        lines.append(f"{lvl}: {len(sw)} confirmed swings; latest " + ", ".join(
            f"{'H' if s.is_high else 'L'} {s.price:.2f} ({s.date:%Y-%m-%d})" for s in last)
            + (f"; provisional {', '.join(f'{chr(72) if s.is_high else chr(76)} {s.price:.2f} ({s.date:%Y-%m-%d})' for s in prov)}" if prov else ""))
    R.append(RuleResult(1, "Swing detection", False, f"minor pivots use {cfg.lookback} bars each side", lines))

    # 2
    lines = [f"{t.describe()}. {t.reason}" for t in a.trends.values()]
    corr_fired = False
    if a.current_correction is not None:
        lines.append(a.current_correction.explain())
        corr_fired = True
    elif a.corrections:
        c = a.corrections[-1]
        lines.append(f"Last completed secondary correction ({c.leg.start.date:%Y-%m-%d} -> {c.leg.end.date:%Y-%m-%d}) "
                     f"retraced {c.retracement:.0%} of the prior swing -> {c.zone}.")
    if a.corrections:
        normal = sum(c.in_normal_zone for c in a.corrections)
        lines.append(f"History: {normal} of {len(a.corrections)} past secondary corrections ended in the 1/3-2/3 zone.")
    p, i = a.trends["primary"].direction, a.trends["intermediate"].direction
    R.append(RuleResult(2, "Trend classification (Dow Theory)", corr_fired,
                        f"primary {p}, intermediate {i}, minor {a.trends['minor'].direction}"
                        + ("; secondary correction in progress" if corr_fired else ""), lines))

    # 3
    tl = a.trendline
    if tl is None:
        R.append(RuleResult(3, "Sperandeo trendline", False, f"no {cfg.level} trend to draw a line on"))
    else:
        R.append(RuleResult(3, "Sperandeo trendline", tl.broken,
                            f"{cfg.level} {tl.direction}trend line " + ("BROKEN" if tl.broken else "intact"), [tl.explain()]))

    # 4
    r = a.r123
    if r is None:
        R.append(RuleResult(4, "1-2-3 reversal", False, "no trendline, so no 1-2-3 to evaluate"))
    else:
        R.append(RuleResult(4, "1-2-3 reversal", r.count >= 2, f"{r.count}/3 ({r.signal} reversal of the {cfg.level} {r.trend}trend)",
                            r.explain()[1:]))

    # 5
    rec = [e for e in a.two_bs if a.recent(e.reversal_idx)]
    lines = [e.explain() for e in rec] + [w.explain(df.index) for w in a.two_b_watch]
    if not lines:
        last = a.two_bs[-1] if a.two_bs else None
        lines = [f"No 2B in the last {cfg.recent_bars} bars." + (f" Most recent: {last.explain()}" if last else "")]
    R.append(RuleResult(5, f"2B pattern ({cfg.two_b_bars}-bar window)", bool(rec),
                        (f"{len(rec)} recent 2B ({', '.join(f'{e.kind} {e.date:%Y-%m-%d}' for e in rec)})" if rec else "none recent")
                        + ("; watch active" if a.two_b_watch else ""), lines))

    # 6
    live = [f for f in a.fourday if a.recent(f.run_end_idx)]
    basis = (f"'long' = intermediate leg of at least {a.four_day_min_bars} bars"
             + (" (median of this stock's past intermediate legs)" if cfg.four_day_min_bars is None else ""))
    lines = [f.explain() for f in live] or [f"No four-day signal in the last {cfg.recent_bars} bars. {basis}."]
    if live:
        lines.append(basis + ".")
    R.append(RuleResult(6, "Four-day rule", bool(live), "fired" if live else "not fired", lines))

    # 7
    tdir = a.trends[cfg.level].direction
    v1, v2 = a.ma200.verdict(tdir), a.ma10w.verdict(tdir)
    R.append(RuleResult(7, "Moving-average check", v1 == "contradicts" or v2 == "contradicts",
                        f"200d {v1}, 10w {v2}", [a.ma200.explain(tdir), a.ma10w.explain(tdir)]))

    # 8
    lines = []
    for lvl in LEVELS:
        if a.ages.get(lvl):
            lines.append(a.ages[lvl].explain())
        if a.bench_ages.get(lvl):
            lines.append("  " + a.bench_ages[lvl].explain())
    old = [x for x in a.ages.values() if x and x.age_pctile is not None and x.age_pctile >= 90]
    R.append(RuleResult(8, "Trend-age statistics", bool(old),
                        "; ".join(f"{x.level} {x.direction} {x.stage()}" for x in a.ages.values() if x), lines))

    # 10 (9 = market context is added by the caller that has SPY/Dow data)
    if a.plan is None:
        R.append(RuleResult(10, "Risk / reward & sizing", False, "no setup to size"))
    else:
        rr = a.plan.rr
        R.append(RuleResult(10, "Risk / reward & sizing", a.plan.rr_ok,
                            f"{a.plan.side} R:R {rr:.2f}:1" + ("" if a.plan.rr_ok else " (under 3:1)") if rr else f"{a.plan.side}: no target",
                            a.plan.explain()))
    return R


def _headline(a: Analysis) -> str:
    t = a.trends
    p, i = t["primary"].direction, t["intermediate"].direction
    parts = []
    if p == "sideways":
        parts.append("No defined primary trend")
    else:
        parts.append(f"Primary {p}trend")
    age = a.ages.get("intermediate")
    if a.current_correction is not None:
        c = a.current_correction
        parts.append(f"in a secondary correction ({c.max_retracement:.0%} retraced, {retracement_zone(c.max_retracement)})")
    elif age is not None:
        with_p = "" if p == "sideways" else (" with it" if age.direction == p else " against it")
        parts.append(f"intermediate {age.direction} swing{with_p} is {age.stage()} "
                     f"({age.bars} bars, {age.age_pctile:.0f}th pct)" if age.age_pctile is not None
                     else f"intermediate {age.direction} swing")
    if i != p and i != "sideways":
        parts.append(f"intermediate trend structure is {i}")
    r = a.r123
    if r is not None and r.count >= 1:
        parts.append(f"1-2-3 {r.signal} {r.count}/3" + (" CONFIRMED" if r.confirmed else ""))
    rec = [e for e in a.two_bs if a.recent(e.reversal_idx) and e.at_extreme]
    if rec:
        parts.append(f"2B {rec[-1].kind} at an extreme on {rec[-1].date:%Y-%m-%d}")
    if any(a.recent(f.run_end_idx) for f in a.fourday):
        parts.append("four-day rule fired")
    return "; ".join(parts) + "."
