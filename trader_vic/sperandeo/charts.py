"""Plotly chart of an analysis: candles, swings at each level, the Sperandeo
trendline, 200-day MA, 2B events, 1-2-3 markers and the trade plan."""
from __future__ import annotations

from pathlib import Path

import plotly.graph_objects as go

from .analyzer import Analysis

STYLE = {"minor": (6, "#5f6368"), "intermediate": (9, "#1a73e8"), "primary": (14, "#d93025")}


def build_figure(a: Analysis, bars: int = 500) -> go.Figure:
    df = a.df.iloc[-bars:]
    first = len(a.df) - len(df)
    fig = go.Figure()
    fig.add_trace(go.Candlestick(x=df.index, open=df.Open, high=df.High, low=df.Low, close=df.Close, name=a.ticker))
    ma = a.df["Close"].rolling(200).mean().iloc[-bars:]
    fig.add_trace(go.Scatter(x=df.index, y=ma, name="200-day MA", line=dict(color="#f29900", width=1.5)))

    for lvl in ("minor", "intermediate", "primary"):
        size, color = STYLE[lvl]
        sw = [s for s in a.swings.level(lvl) if s.idx >= first]
        if not sw:
            continue
        fig.add_trace(go.Scatter(
            x=[s.date for s in sw], y=[s.price for s in sw], mode="markers+lines" if lvl != "minor" else "markers",
            name=f"{lvl} swings", line=dict(color=color, width=1, dash="dot"),
            marker=dict(size=size, color=color, symbol=["triangle-down" if s.is_high else "triangle-up" for s in sw],
                        line=dict(width=[2 if s.provisional else 0 for s in sw], color="black")),
            hovertext=[f"{lvl} {'high' if s.is_high else 'low'}{' (provisional)' if s.provisional else ''}" for s in sw]))

    tl = a.trendline
    if tl is not None:
        x0 = max(tl.a_idx, first)
        xs = [a.df.index[x0], a.df.index[-1]]
        ys = [float(tl.value_at(x0)), float(tl.value_at(len(a.df) - 1))]
        fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", name="Sperandeo trendline",
                                 line=dict(color="#188038", width=2)))
        if tl.broken:
            fig.add_annotation(x=tl.break_date, y=tl.break_close, text="TL break", showarrow=True, arrowhead=2)

    r = a.r123
    if r is not None:
        for c in r.conditions:
            if c.met and c.date is not None and c.date >= df.index[0]:
                y = float(a.df.loc[c.date, "Close"])
                fig.add_annotation(x=c.date, y=y, text=f"<b>{c.number}</b>", showarrow=True, arrowhead=1,
                                   ax=0, ay=-35 if r.trend == "down" else 35, font=dict(color="#a142f4", size=14))

    for e in a.two_bs:
        if e.reversal_idx >= first:
            fig.add_trace(go.Scatter(
                x=[a.df.index[e.extreme_idx]], y=[e.extreme_price], mode="markers", showlegend=False,
                marker=dict(symbol="x", size=11, color="#e37400" if e.at_extreme else "#bdc1c6"),
                hovertext=[e.explain()]))

    if a.plan is not None:
        p = a.plan
        fig.add_hline(y=p.stop, line=dict(color="#d93025", dash="dash"), annotation_text=f"stop {p.stop:.2f}")
        if p.target:
            fig.add_hline(y=p.target.price, line=dict(color="#188038", dash="dash"),
                          annotation_text=f"target {p.target.price:.2f} (R:R {p.rr:.1f})")

    fig.update_layout(title=f"{a.ticker} - {a.headline}", xaxis_rangeslider_visible=False, template="plotly_white",
                      height=750, legend=dict(orientation="h", y=-0.08), title_font_size=13)
    fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"])])
    return fig


def save_chart(a: Analysis, path: str | Path, bars: int = 500) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    build_figure(a, bars).write_html(path, include_plotlyjs="cdn")
    return path
