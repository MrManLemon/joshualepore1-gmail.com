from factors.peer_earnings import PeerEarningsFactor
from tests.conftest import FakeYF, make_ctx, make_earnings, make_prices


def R(peer, s, m, beat):
    return {"peer": peer, "surprise_pct": s, "reaction_pct": m, "beat": beat}


def F(cfg):
    return PeerEarningsFactor(config=cfg)


def test_strong_peer_season_scores_high(cfg):
    s, expl = F(cfg).score({"peers": ["A", "B", "C"], "reports": [R("A", 10, 5, True), R("B", 8, 4, True), R("C", 12, 6, True)],
                            "peer_source": "test"})
    assert s > 75 and "3 peers reported" in expl


def test_weak_peer_season_scores_low(cfg):
    s, _ = F(cfg).score({"peers": ["A", "B"], "reports": [R("A", -10, -6, False), R("B", -5, -4, False)]})
    assert s < 25


def test_no_peer_reports_drops(cfg):
    s, expl = F(cfg).score({"peers": ["A", "B"], "reports": [], "season_days": 75})
    assert s is None and "None of 2 peers" in expl


def test_no_peers_drops(cfg):
    assert F(cfg).score(None)[0] is None


def test_manual_override_and_season_window(cfg):
    px = make_prices()
    cfg["factors"]["peer_earnings"]["overrides"] = {"AAA": ["BBB", "AAA", "CCC"]}
    yf = FakeYF(prices={"AAA": px, "BBB": px, "CCC": px, "SPY": px},
                earnings={"BBB": make_earnings(px, beat=0.1), "CCC": make_earnings(px, beat=0.1)})
    ctx = make_ctx(yf, cfg=cfg)
    data = PeerEarningsFactor(ctx).get_data("AAA")
    assert data["peers"] == ["BBB", "CCC"] and data["peer_source"] == "config override"
    assert all(r["beat"] for r in data["reports"])
    # far in the past relative to the last report -> nothing in the 75-day window
    early = PeerEarningsFactor(ctx).get_data("AAA", px.index[30])
    assert early["reports"] == []
