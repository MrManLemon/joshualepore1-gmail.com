import pytest

from factors.forward_outlook import ForwardOutlookFactor, classify_guidance
from tests.conftest import TODAY, FakeYF, make_ctx


def P(growth=0.1, rev=0.08, cur=1.10, d30=1.05, d90=1.00, up=8, down=1):
    return {"eps_growth": growth, "rev_growth": rev, "trend_current": cur, "trend_30d": d30,
            "trend_90d": d90, "up_30d": up, "down_30d": down}


def F(cfg):
    return ForwardOutlookFactor(config=cfg)


def test_upward_revisions_score_high(cfg):
    s, expl = F(cfg).score({"periods": {"0q": P(), "0y": P()}})
    assert s > 65 and "revisions" in expl


def test_downward_revisions_score_low(cfg):
    s, _ = F(cfg).score({"periods": {"0q": P(-0.1, -0.05, 0.90, 0.95, 1.0, 0, 9), "0y": P(-0.1, -0.05, 0.9, 0.95, 1.0, 1, 7)}})
    assert s < 35


def test_missing_returns_none(cfg):
    assert F(cfg).score(None)[0] is None
    assert F(cfg).score({"periods": {"0q": {}, "0y": {}}})[0] is None


def test_zero_old_estimate_no_crash(cfg):
    s, _ = F(cfg).score({"periods": {"0q": P(d30=0, d90=0), "0y": {}}})
    assert s is not None


def test_guidance_adds_signal(cfg):
    base = {"periods": {"0q": {"eps_growth": 0.05}, "0y": {}}}
    up = F(cfg).score({**base, "guidance_raises": 3, "guidance_cuts": 0})[0]
    dn = F(cfg).score({**base, "guidance_raises": 0, "guidance_cuts": 3})[0]
    assert up > dn


@pytest.mark.parametrize(
    "h,exp",
    [
        ("Acme raises full-year guidance after strong quarter", 1),
        ("Acme lifts 2025 outlook", 1),
        ("Acme cuts revenue forecast amid weak demand", -1),
        ("Acme withdraws guidance", -1),
        ("Acme guidance below expectations", -1),
        ("Acme reports quarterly results", 0),
    ],
)
def test_guidance_classifier(h, exp):
    assert classify_guidance(h) == exp


def test_historical_date_excluded():
    est = {"earnings_estimate": {"0q": {"avg": 1.0, "growth": 0.1}}}
    ctx = make_ctx(FakeYF(estimates={"AAA": est}))
    f = ForwardOutlookFactor(ctx)
    assert f.get_data("AAA", TODAY - __import__("pandas").Timedelta(days=30)) is None
    assert f.get_data("AAA")["periods"]["0q"]["eps_growth"] == 0.1
