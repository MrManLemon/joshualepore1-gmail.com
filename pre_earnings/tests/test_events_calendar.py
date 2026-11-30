import pandas as pd
import pytest

from core.calendar import NextEarnings, earnings_warnings, next_earnings
from core.events import attach_reactions, locate_sessions, merge_events, timing_from_ts
from tests.conftest import TODAY, FakeYF, make_ctx

IDX = pd.bdate_range("2024-01-01", periods=20)  # Mon Jan 1 .. (ignores holidays, fine for tests)


def test_timing_classification():
    assert timing_from_ts(pd.Timestamp("2024-01-03 07:00")) == "BMO"
    assert timing_from_ts(pd.Timestamp("2024-01-03 16:05")) == "AMC"
    assert timing_from_ts(pd.Timestamp("2024-01-03 12:00")) == "DMH"
    assert timing_from_ts(pd.Timestamp("2024-01-03 00:00")) == "UNKNOWN"


def test_locate_sessions():
    d = pd.Timestamp("2024-01-10")  # Wednesday, a session
    i = IDX.get_loc(d)
    assert locate_sessions(IDX, d, "BMO") == (i - 1, i, i)
    assert locate_sessions(IDX, d, "AMC") == (i, i + 1, i)
    assert locate_sessions(IDX, d, "UNKNOWN") == (i - 1, i + 1, i)
    sat = pd.Timestamp("2024-01-13")  # weekend report: next session is day0 for AMC
    j = IDX.get_loc(pd.Timestamp("2024-01-15"))
    assert locate_sessions(IDX, sat, "AMC") == (j - 1, j, j)


def test_attach_reactions():
    px = pd.DataFrame({"Adj Close": [100.0] * 9 + [110.0] * 11}, index=IDX)  # jump on IDX[9]
    ev = pd.DataFrame({"report_date": [IDX[8]], "timing": ["AMC"], "eps_est": [1.0], "eps_act": [1.2], "source": ["t"]})
    out = attach_reactions(ev, px)
    assert out["reaction_pct"].iloc[0] == pytest.approx(10.0)
    assert out["surprise_pct"].iloc[0] == pytest.approx(20.0)


def test_merge_prefers_primary_and_fills_timing():
    a = pd.DataFrame({"report_date": [pd.Timestamp("2024-01-10")], "timing": ["UNKNOWN"], "eps_est": [1.0],
                      "eps_act": [1.1], "source": ["alphavantage"]})
    b = pd.DataFrame({"report_date": [pd.Timestamp("2024-01-11"), pd.Timestamp("2024-04-10")], "timing": ["AMC", "BMO"],
                      "eps_est": [9.0, 1.2], "eps_act": [9.0, 1.3], "source": ["yfinance"] * 2})
    m = merge_events(a, b)
    assert len(m) == 2
    assert m["eps_act"].iloc[0] == 1.1 and m["timing"].iloc[0] == "AMC"


def test_next_earnings_confirmed_and_warning():
    ts = int(pd.Timestamp("2024-07-01 16:05", tz="America/New_York").timestamp())
    info = {"AAA": {"earningsTimestamp": ts, "isEarningsDateEstimate": False}}
    ctx = make_ctx(FakeYF(info=info, calendar={"AAA": {"Earnings Date": [pd.Timestamp("2024-07-01").date()]}}))
    ne = next_earnings(ctx, "AAA")
    assert ne.date == pd.Timestamp("2024-07-01") and ne.confirmed and ne.timing == "AMC"
    assert ne.days_until(TODAY) == 3
    assert earnings_warnings(ne, TODAY, 3) == []
    w = earnings_warnings(ne, TODAY, 4)
    assert any("under 4 days" in x for x in w)


def test_next_earnings_unconfirmed_range():
    s = int(pd.Timestamp("2024-07-20", tz="America/New_York").timestamp())
    e = int(pd.Timestamp("2024-07-25", tz="America/New_York").timestamp())
    info = {"AAA": {"earningsTimestampStart": s, "earningsTimestampEnd": e, "isEarningsDateEstimate": True}}
    ctx = make_ctx(FakeYF(info=info))
    ne = next_earnings(ctx, "AAA")
    assert not ne.confirmed
    assert any("UNCONFIRMED" in w for w in earnings_warnings(ne, TODAY, 3))


def test_confirmed_flag_of_past_report_is_not_reused():
    """Real case (NVDA, Nov 2026): the quote still points at the report that just happened
    with isEarningsDateEstimate=False; the next date only exists in the earnings table."""
    past = int(pd.Timestamp("2024-06-20 16:00", tz="America/New_York").timestamp())
    info = {"AAA": {"earningsTimestamp": past, "isEarningsDateEstimate": False}}
    table = pd.DataFrame({"ts": [pd.Timestamp("2024-08-28 16:00"), pd.Timestamp("2024-06-20 16:00")],
                          "eps_est": [1.0, 0.9], "eps_act": [float("nan"), 1.0]})
    ne = next_earnings(make_ctx(FakeYF(info=info, earnings={"AAA": table})), "AAA")
    assert ne.date == pd.Timestamp("2024-08-28") and ne.timing == "AMC"
    assert not ne.confirmed


def test_next_earnings_missing():
    ne = next_earnings(make_ctx(FakeYF()), "AAA")
    assert ne.date is None
    assert earnings_warnings(ne, TODAY, 3) == ["Next earnings date unknown"]
    assert NextEarnings(None).days_until(TODAY) is None
