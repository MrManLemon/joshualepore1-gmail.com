import pandas as pd

from factors.news_sentiment import NewsSentimentFactor
from tests.conftest import TODAY, FakeYF, make_ctx


def H(sent, age):
    return {"headline": "x", "sentiment": sent, "age_days": age}


def F(cfg):
    return NewsSentimentFactor(config=cfg)


def test_positive_news_scores_above_neutral(cfg):
    s, _ = F(cfg).score({"headlines": [H(0.6, d) for d in range(10)], "lookback_days": 14})
    assert s > 70


def test_negative_news_scores_below_neutral(cfg):
    s, _ = F(cfg).score({"headlines": [H(-0.6, d) for d in range(10)], "lookback_days": 14})
    assert s < 30


def test_no_news_is_neutral_not_missing(cfg):
    s, expl = F(cfg).score({"headlines": [], "lookback_days": 14})
    assert s == 50.0 and "No headlines" in expl


def test_unavailable_news_is_dropped(cfg):
    s, expl = F(cfg).score(None)
    assert s is None and "unavailable" in expl


def test_recent_headlines_weigh_more(cfg):
    recent_bad = [H(-0.6, 0.5)] * 3 + [H(0.6, 13)] * 3
    recent_good = [H(0.6, 0.5)] * 3 + [H(-0.6, 13)] * 3
    assert F(cfg).score({"headlines": recent_bad})[0] < 50 < F(cfg).score({"headlines": recent_good})[0]


def test_few_headlines_are_shrunk_toward_neutral(cfg):
    one = F(cfg).score({"headlines": [H(0.8, 0)]})[0]
    many = F(cfg).score({"headlines": [H(0.8, 0)] * 20})[0]
    assert 50 < one < many


def test_get_data_filters_window_and_dedupes():
    ts = lambda days: (TODAY - pd.Timedelta(days=days)).tz_localize("UTC") + pd.Timedelta(hours=12)  # noqa: E731
    items = [
        {"headline": "Acme beats estimates, raises guidance", "summary": "", "created_at": ts(1)},
        {"headline": "Acme beats estimates, raises guidance", "summary": "", "created_at": ts(2)},  # dup
        {"headline": "Acme faces fraud probe", "summary": "", "created_at": ts(30)},  # outside 14d
    ]
    # as_of in the past -> cutoff is 16:00 NY on that date; use a date 0 days before TODAY but not live
    ctx = make_ctx(FakeYF(), news={"AAA": items}, today=TODAY + pd.Timedelta(days=10))
    data = NewsSentimentFactor(ctx).get_data("AAA", TODAY)
    assert len(data["headlines"]) == 1
    assert data["headlines"][0]["sentiment"] > 0


def test_finance_lexicon_reads_misses_as_negative():
    from core.sentiment import get_scorer

    s = get_scorer("vader").score(["Acme misses estimates and cuts outlook", "Acme beats and tops forecasts"])
    assert s[0] < 0 < s[1]
