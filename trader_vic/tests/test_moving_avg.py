import numpy as np

from sperandeo.moving_avg import daily_200, to_weekly, weekly_10


def test_rising_confirms_up(make_ohlc):
    df = make_ohlc(np.linspace(50, 150, 400))
    m = daily_200(df)
    assert m.position == "above" and m.slope == "rising"
    assert m.verdict("up") == "confirms"
    assert m.verdict("down") == "contradicts"
    assert "confirmation only" in m.explain("up")


def test_short_history(make_ohlc):
    m = daily_200(make_ohlc(np.linspace(50, 60, 50)))
    assert m.ma is None and m.verdict("up") == "neutral"


def test_weekly(make_ohlc):
    df = make_ohlc(np.linspace(150, 50, 300), start="2020-01-06")  # a Monday -> 60 full weeks
    w = to_weekly(df)
    assert len(w) == 60 and w.index.dayofweek.unique().tolist() == [4]
    assert w["High"].iloc[0] == df["High"].iloc[:5].max()
    m = weekly_10(df)
    assert m.position == "below" and m.verdict("down") == "confirms"
