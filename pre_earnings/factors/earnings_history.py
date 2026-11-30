"""Factor 1 - Earnings history: beat rate, average EPS surprise, and post-report moves."""
from __future__ import annotations

from core.normalize import centered, fmt_pct, is_num, weighted_mean
from factors.base import PIT, Factor


class EarningsHistoryFactor(Factor):
    key = "earnings_history"
    name = "Earnings history"
    point_in_time = PIT.FULL
    pit_note = "Uses only reports whose reaction session closed before the scoring date."

    def get_data(self, ticker, as_of_date=None):
        ev = self.ctx.earnings_events(ticker, as_of_date)
        if ev is None or ev.empty:
            return None
        ev = ev.tail(int(self.cfg.get("quarters", 8)))
        quarters = [
            {
                "report_date": r.report_date,
                "eps_est": r.eps_est,
                "eps_act": r.eps_act,
                "surprise_pct": r.surprise_pct,
                "reaction_pct": r.reaction_pct,
            }
            for r in ev.itertuples()
        ]
        return {"quarters": quarters}

    def score(self, data):
        qs = (data or {}).get("quarters") or []
        with_eps = [q for q in qs if is_num(q.get("eps_est")) and is_num(q.get("eps_act"))]
        if len(with_eps) < 2:
            return None, f"Not enough earnings history ({len(with_eps)} quarter(s) with estimates)"

        c = self.cfg
        clip_ = float(c.get("surprise_clip_pct", 50))
        beats = sum(1.0 if q["eps_act"] > q["eps_est"] else 0.5 if q["eps_act"] == q["eps_est"] else 0.0 for q in with_eps)
        beat_rate = beats / len(with_eps)
        surprises = []
        for q in with_eps:
            s = q.get("surprise_pct")
            if not is_num(s) and q["eps_est"] != 0:
                s = (q["eps_act"] - q["eps_est"]) / abs(q["eps_est"]) * 100
            if is_num(s):
                surprises.append(max(-clip_, min(clip_, float(s))))
        avg_surprise = sum(surprises) / len(surprises) if surprises else None
        reactions = [float(q["reaction_pct"]) for q in qs if is_num(q.get("reaction_pct"))]
        avg_reaction = sum(reactions) / len(reactions) if reactions else None

        s_beat = centered(beat_rate - float(c.get("neutral_beat_rate", 0.70)), 0.20)
        s_surp = (
            centered(avg_surprise - float(c.get("neutral_surprise_pct", 3.0)), float(c.get("surprise_scale", 8.0)))
            if avg_surprise is not None else None
        )
        s_react = centered(avg_reaction, float(c.get("reaction_scale", 4.0))) if avg_reaction is not None else None
        sc = weighted_mean([(s_beat, 0.35), (s_surp, 0.35), (s_react, 0.30)])

        n_beat = sum(1 for q in with_eps if q["eps_act"] > q["eps_est"])
        expl = (
            f"Beat {n_beat}/{len(with_eps)} qtrs, avg surprise {fmt_pct(avg_surprise)}, "
            f"avg post-report move {fmt_pct(avg_reaction)}"
            + (f" ({len(reactions)} qtrs)" if len(reactions) != len(with_eps) else "")
        )
        return sc, expl

