"""Factor 7 - Related-stock earnings: how 3-5 peers' reports went this season."""
from __future__ import annotations

import pandas as pd

from core.normalize import centered, fmt_pct, is_num, weighted_mean
from factors.base import PIT, Factor


class PeerEarningsFactor(Factor):
    key = "peer_earnings"
    name = "Peer earnings"
    point_in_time = PIT.FULL
    pit_note = "Peer reports are filtered point-in-time, but the peer LIST is today's (minor bias)."

    def get_data(self, ticker, as_of_date=None):
        peers, source = self.ctx.peers(ticker)
        if not peers:
            return None
        as_of = self.ctx.resolve_as_of(as_of_date)
        window = pd.Timedelta(days=int(self.cfg.get("season_days", 75)))
        use_av = bool(self.ctx.cfg["data"].get("use_alphavantage_for_peers", False))
        reports = []
        for p in peers:
            ev = self.ctx.earnings_events(p, as_of_date, use_av=use_av)
            if ev is None or ev.empty:
                continue
            recent = ev[ev["day0_date"] >= as_of - window]
            if recent.empty:
                continue
            r = recent.iloc[-1]
            reports.append(
                {
                    "peer": p,
                    "report_date": r["report_date"],
                    "surprise_pct": r["surprise_pct"],
                    "reaction_pct": r["reaction_pct"],
                    "beat": bool(r["eps_act"] > r["eps_est"]) if is_num(r["eps_est"]) else None,
                }
            )
        return {"peers": peers, "peer_source": source, "reports": reports, "season_days": window.days}

    def score(self, data):
        if not data:
            return None, "No peers found (add an override in config.yaml)"
        reps = data.get("reports") or []
        if not reps:
            return None, f"None of {len(data.get('peers', []))} peers reported in last {data.get('season_days', 75)} days"
        surps = [max(-50.0, min(50.0, float(r["surprise_pct"]))) for r in reps if is_num(r.get("surprise_pct"))]
        moves = [float(r["reaction_pct"]) for r in reps if is_num(r.get("reaction_pct"))]
        beats = [r["beat"] for r in reps if r.get("beat") is not None]
        avg_s = sum(surps) / len(surps) if surps else None
        avg_m = sum(moves) / len(moves) if moves else None
        beat_rate = sum(beats) / len(beats) if beats else None
        sc = weighted_mean(
            [
                (centered(avg_s - 3.0, 8.0) if avg_s is not None else None, 0.3),
                (centered(avg_m, 4.0) if avg_m is not None else None, 0.4),
                (centered(beat_rate - 0.70, 0.25) if beat_rate is not None else None, 0.3),
            ]
        )
        if sc is None:
            return None, "Peer reports lack surprise/move data"
        names = ",".join(r["peer"] for r in reps)
        n_beat = sum(1 for b in beats if b)
        return sc, (
            f"{len(reps)} peers reported ({names}): {n_beat}/{len(beats)} beat, "
            f"avg surprise {fmt_pct(avg_s)}, avg move {fmt_pct(avg_m)} [peers: {data.get('peer_source')}]"
        )
