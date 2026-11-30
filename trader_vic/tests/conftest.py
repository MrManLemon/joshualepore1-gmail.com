import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def path_df(points, legs=10, spread=0.2, start="2020-01-01"):
    """OHLC frame that walks linearly between ``points`` with ``legs`` bars per
    segment (an int, or a list with one length per segment)."""
    if isinstance(legs, int):
        legs = [legs] * (len(points) - 1)
    closes = [float(points[0])]
    for (a, b), n in zip(zip(points[:-1], points[1:]), legs):
        closes += list(np.linspace(a, b, n + 1)[1:])
    return ohlc_from_closes(closes, spread, start)


def ohlc_from_closes(closes, spread=0.2, start="2020-01-01"):
    c = np.asarray(closes, dtype=float)
    o = np.concatenate([[c[0]], c[:-1]])
    df = pd.DataFrame({"Open": o, "High": np.maximum(o, c) + spread, "Low": np.minimum(o, c) - spread,
                       "Close": c, "Volume": 1e6}, index=pd.bdate_range(start, periods=len(c)))
    return df


@pytest.fixture
def make_path():
    return path_df


@pytest.fixture
def make_ohlc():
    return ohlc_from_closes
