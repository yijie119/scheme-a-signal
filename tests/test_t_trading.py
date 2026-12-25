import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research"))
import t_trading as t  # noqa: E402


@pytest.fixture(scope="module")
def bars():
    rng = np.random.default_rng(4)
    n = 700
    c = 100 * np.exp(np.cumsum(rng.normal(3e-4, 0.02, n)))
    o = c * np.exp(rng.normal(0, 0.008, n))
    h, lo = np.maximum(o, c) * np.exp(np.abs(rng.normal(0, 0.006, n))), np.minimum(o, c) * np.exp(-np.abs(rng.normal(0, 0.006, n)))
    return pd.DataFrame({"Open": o, "High": h, "Low": lo, "Close": c}, pd.bdate_range("2015-01-05", periods=n))


def test_signals_use_no_future(bars):
    """Changing prices after day k must not change what any rule wanted up to k."""
    k = 520
    later = bars.copy()
    later.iloc[k + 1:] *= np.random.default_rng(0).uniform(0.6, 1.6, (len(bars) - k - 1, 1))
    for f in (t.signals, t.sell_first):
        a, b = f(bars), f(later)
        moved = 0
        for name in a:
            pd.testing.assert_series_equal(a[name].iloc[:k + 1], b[name].iloc[:k + 1])
            assert a[name].between(0, 1).all()
            moved += not a[name].equals(b[name])
        assert moved > 0.8 * len(a)
    assert len(t.signals(bars)) == 95 and len(t.sell_first(bars)) == 46


def test_ledger_core_only_and_all_in():
    o, year = np.array([100.0, 150.0, 300.0]), [2020, 2020, 2021]
    eq, _, fin, n = t.ledger(o, o, year, np.zeros(3), cost=0.0)
    assert n == 0 and eq == pytest.approx([1e6, 1.25e6, 2e6])
    assert fin == pytest.approx(5e5 + 1.5e6 - t.TAX * 1e6)
    assert t.ledger(o, o, year, np.zeros(3), cost=0.0, core=1.0)[2] == pytest.approx(3e6 - t.TAX * 2e6)


def test_ledger_mixes_or_separates_the_cost():
    """5,000 units bought at 100 as the core; 2,500 bought at 200 and sold at 300 as a trade."""
    p, year, want = np.array([100.0, 200.0, 300.0, 300.0]), [2020] * 4, [0, 1, 0, 0]
    mixed, apart = (t.ledger(p, p, year, want, cost=0.0, apart=a) for a in (False, True))
    avg = (5000 * 100 + 2500 * 200) / 7500
    assert mixed[1][3] == pytest.approx(2500 * 300 - t.TAX * 2500 * (300 - avg))
    assert apart[1][3] == pytest.approx(2500 * 300 - t.TAX * 2500 * (300 - 200))
    assert mixed[2] == pytest.approx(apart[2])  # everything sold in the same year: only the timing of the tax differs
    assert mixed[3] == 2


def test_ledger_averages_the_days_purchase_before_the_sale():
    """Night trade: sold at the open, bought back at the close; the sale is taxed on the average that includes that purchase."""
    o, c = np.array([100.0, 120.0]), np.array([100.0, 160.0])
    _, mine, fin, n = t.ledger(o, c, [2020, 2020], [0, 0], [1, 1], cost=0.0, apart=True)
    bought = 5000 * 120 / 160
    avg = (5000 * 100 + bought * 160) / (5000 + bought)
    tax = t.TAX * 5000 * (120 - avg)
    left = t.TAX * (5000 * (120 - avg) + bought * (160 - avg) + 5000 * 60) - tax
    assert n == 3 and mine[1] == pytest.approx(6e5)
    assert fin == pytest.approx(5000 * 160 + bought * 160 - tax - left)


def test_ledger_loss_refunds_tax_within_the_year_only():
    p, want = np.array([100.0, 100.0, 200.0, 200.0, 100.0, 100.0]), [0, 1, 0, 1, 0, 0]
    same = t.ledger(p, p, [2020] * 6, want, cost=0.0, apart=True)[1]
    split = t.ledger(p, p, [2020] * 3 + [2021] * 3, want, cost=0.0, apart=True)[1]
    after = 1e6 - t.TAX * 5e5
    assert split[5] == pytest.approx(after / 2)
    assert same[5] == pytest.approx(after / 2 + t.TAX * min(5e5, after / 2))


def test_limit_trades_by_hand():
    d = pd.DataFrame({"Open": [100.0, 100, 100], "High": [100.5, 103, 101], "Low": [98.0, 99.5, 99], "Close": [99.99, 102, 100]}, pd.bdate_range("2020-01-06", periods=3))
    assert t.limit_trades(d, 0.01, 1).to_list() == pytest.approx([0.01, 100 / 99 - 1])
    assert t.limit_trades(d, 0.01, -1).to_list() == pytest.approx([1 - 102 / 101, 1 - 100 / 101])


def test_scalp_by_hand():
    #                 open   high   low    close
    x = np.array([[100.0, 100.0, 100.0, 100.0], [100, 100, 98.9, 99.0], [99.2, 99.5, 98.9, 99.4], [99.4, 100.2, 99.3, 100.0], [100, 100, 100, 100],
                  [100, 100, 100, 100], [100, 100, 98.9, 99.0], [99.2, 100.5, 98.0, 99.5], [99.5, 99.5, 99.5, 99.5],
                  [100, 100, 100, 100], [100, 100, 98.9, 99.0], [99.2, 99.2, 97.9, 98.0], [98.1, 98.6, 98.1, 98.5]])
    day = np.array([0] * 5 + [1] * 4 + [2] * 4)
    combos = np.array([[1, 0.01, 0.01, 0.005, 1, -1], [1, 0.01, 0.01, 0.005, -1, 1], [1, 0.01, 0.5, 0.5, 1, -1], [1, 0.5, 0.01, 0.005, 1, -1]])
    r, n = t.scalp(x, day, combos, cost=0.001)
    # Buys the dip at the next open, 99.2: target on day 0; on day 1 one bar reaches both levels, so the stop counts;
    # on day 2 it is stopped, buys the next fall at 98.1 and is closed with the day.
    assert r[0] == pytest.approx([0.01 - 0.001, -0.005 - 0.001, -0.005 + 98.5 / 98.1 - 1 - 0.002]) and n[0] == 4
    # Sells into the same falls: stopped twice, then one target and one stop.
    assert r[1] == pytest.approx([-0.006, -0.006, 0.01 - 0.005 - 0.002]) and n[1] == 4
    # No level in reach: one position a day, kept through the second signal of day 2 and closed with the last bar.
    assert r[2] == pytest.approx([100 / 99.2 - 1.001, 99.5 / 99.2 - 1.001, 98.5 / 99.2 - 1.001]) and n[2] == 3
    assert n[3] == 0 and not r[3].any()


def test_hold_and_grid_by_hand():
    s = lambda *x: pd.Series(x)  # noqa: E731
    assert t.hold(s(0, 1, 0, 1, 0, 0, 1) > 0, s(1, 0, 0, 1, 0, 1, 0) > 0).to_list() == [0, 1, 1, 0, 0, 0, 1]
    # Slots of 10 %: 100 -> 90 buys one, 81 another, 90 sells one, 70 buys two, 200 sells everything.
    assert t.grid(s(100.0, 89.9, 80.9, 89.2, 70, 200), 0.10).to_list() == pytest.approx([0, 0.2, 0.4, 0.2, 0.6, 0])


def test_shuffled_keeps_the_size_of_every_bar(bars):
    x, day = bars.to_numpy()[:120], np.repeat(np.arange(4), 30)
    y = t.shuffled(x, day, 1)
    size = lambda z: np.sort(np.abs(np.log(z[:, 3] / z[:, 0])).reshape(4, 30), axis=1)  # noqa: E731
    assert size(x) == pytest.approx(size(y))
    assert (y[:, 1] >= y[:, [0, 3]].max(1) - 1e-9).all() and (y[:, 2] <= y[:, [0, 3]].min(1) + 1e-9).all()
    assert y[::30, 0] == pytest.approx(x[::30, 0])


def _files(tmp_path, spoil=None):
    """A 2x fund in the shape Yahoo delivers it: three price scales, an empty holiday row and a missing day."""
    days = pd.bdate_range("2012-06-01", "2024-07-12")
    rng = np.random.default_rng(2)
    n = 15000 * np.exp(np.cumsum(rng.normal(4e-4, 0.006, len(days))))  # stays above 1,000 円 before the split, as 1579 did
    idx = pd.DataFrame({k: n for k in t.OHLC}, days)
    fund = 50 * np.cumprod(np.r_[1, 1 + 2 * (n[1:] / n[:-1] - 1)])
    f = pd.DataFrame({k: fund for k in t.OHLC}, days).assign(Volume=1000)
    f.loc[f.index < "2024-06-28", t.OHLC] *= 100
    f.loc["2021-03-03":"2021-03-04", t.OHLC] /= 2
    f.loc["2024-07-01", t.OHLC] /= 100
    f.loc[pd.Timestamp("2017-08-11"), "Volume"] = 0
    f = f.drop(pd.Timestamp("2020-06-10"))
    if spoil:
        f.loc[spoil, t.OHLC] *= 3
    idx.rename_axis("Date").to_csv(tmp_path / "N225.csv")
    f.loc[t.LISTED:].rename_axis("Date").to_csv(tmp_path / "1579.csv")
    return pd.Series(fund, days)


def test_load_1579_repairs_yahoo(tmp_path):
    true = _files(tmp_path)
    d = t.load_1579(tmp_path)
    assert pd.Timestamp("2020-06-10") in d.index and pd.Timestamp("2017-08-11") in d.index  # both rebuilt from the Nikkei
    assert (d["Close"] / true.reindex(d.index)).between(0.999, 1.001).all()
    long = t.load_long(tmp_path)
    assert long.index[0] < d.index[0] and long["Close"].pct_change().abs().max() < 0.12


def test_load_1579_reports_an_unknown_jump(tmp_path):
    _files(tmp_path, spoil=slice("2022-05-10", None))
    with pytest.raises(ValueError, match=r"\['2022-05-10'\]"):
        t.load_1579(tmp_path)
