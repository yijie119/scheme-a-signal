import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "research"), str(ROOT / "scripts")]
import backtest as bt  # noqa: E402
import update_signal as u  # noqa: E402


@pytest.fixture(scope="module")
def market():
    rng = np.random.default_rng(3)
    days = pd.bdate_range("2010-01-04", "2019-12-30")
    r = rng.normal([6e-4, 6e-4, 3e-4], [0.02, 0.012, 0.009], (len(days), 3))
    close = np.exp(np.cumsum(r, axis=0))
    return bt.Market(days, close, np.vstack([close[:1], close[:-1]]))


def test_weights_match_live_script(market):
    df = pd.DataFrame(market.close, index=market.days, columns=["1579", "1545", "314A"])
    for i in range(300, len(df), 97):
        live = u.compute_single_tranche(df, i, "1579", "1545")["weights"]
        assert bt.tranche_weights(market.close, i, bt.Params()) == pytest.approx(list(live.values()), abs=2e-6)


def test_blend_matches_live_script(market):
    """The rule that goes live equals the rule that was backtested."""
    df = pd.DataFrame(market.close, index=market.days, columns=["1579", "1545", "314A"])
    p, moved = bt.Params(blend=((252,),)), 0
    for i in range(300, len(df), 41):
        t = u.compute_single_tranche(df, i, "1579", "1545", blend=True)
        assert bt.tranche_weights(market.close, i, p) == pytest.approx(list(t["weights"].values()), abs=2e-6)
        assert sum(t["weights"].values()) + t["cash_weight"] == pytest.approx(1, abs=2e-6)
        moved += t["parts"][0]["weights"] != t["parts"][1]["weights"]
    assert moved > 5


def test_no_lookahead(market):
    """Changing prices after day k must not change any target decided up to k."""
    a = bt.run(market, bt.Params(), "2012-01-04").targets
    k = 1500
    c = market.close.copy()
    c[k:] *= np.random.default_rng(0).uniform(0.5, 2, c[k:].shape)
    b = bt.run(bt.Market(market.days, c, np.vstack([c[:1], c[:-1]])), bt.Params(), "2012-01-04").targets
    upto = market.days[k]
    pd.testing.assert_frame_equal(a[a.index <= upto], b[b.index <= upto])
    assert not a[a.index > upto].equals(b[b.index > upto])


def test_orders_match_web_page():
    """The backtest's order rule and docs/logic.js give the same trades (up to lot and tick rounding)."""
    rng = np.random.default_rng(5)
    codes, px = ["1579", "1545", "314A"], np.array([600.0, 220.0, 275.0])
    cases, want = [], []
    for _ in range(1500):
        w = rng.random(3) * (rng.random(3) > 0.3)
        w = w / max(1.0, w.sum())
        h = rng.random(4) * (rng.random(4) > 0.3)
        h = h / h.sum() if h.sum() else np.array([0, 0, 0, 1.0])
        pos, cash = np.floor(1e10 * h[:3] / px / 10) * 10, round(1e10 * h[3])
        cases.append({"w": w.tolist(), "pos": pos.tolist(), "cash": cash})
        want.append(bt.plan(w, pos, px, cash, lambda s: 0.0, 0.08))
    js = """
      const L=require('./docs/logic.js');const codes=%s,px=%s;const meta=Object.fromEntries(codes.map(c=>[c,{lot:10}]));
      const o=a=>Object.fromEntries(codes.map((c,i)=>[c,a[i]]));
      const cs=JSON.parse(require('fs').readFileSync(0));
      console.log(JSON.stringify(cs.map(c=>{const r=L.planOrders(meta,codes,o(c.w),o(px),o(c.pos),{},c.cash,false,0,0);
        const f=l=>codes.map(k=>(l.find(x=>x.code===k)||{shares:0}).shares);return [f(r.sellOrders),f(r.buyOrders)]})));
    """ % (json.dumps(codes), json.dumps(px.tolist()))
    got = json.loads(subprocess.run(["node", "-e", js], input=json.dumps(cases), capture_output=True, text=True, cwd=ROOT, check=True).stdout)
    for g, (s, b) in zip(got, want):
        assert np.abs((np.array(g[0]) - s) * px).max() < 1e10 * 1e-5
        assert np.abs((np.array(g[1]) - b) * px).max() < 1e10 * 1e-3


def _one_asset(prices):
    """A market whose first asset follows `prices`; used to check the tax ledger by hand."""
    n = len(prices)
    c = np.column_stack([prices, np.ones(n), np.ones(n)])
    return c


def test_tax_ledger_by_hand(monkeypatch):
    days = pd.bdate_range("2015-01-01", periods=600)
    px = np.ones(600)
    m = bt.Market(days, _one_asset(px), _one_asset(px))
    i0 = 300
    events = [i for i in range(i0, 600) if days[i].month != days[i - 1].month]
    up, again, down = events[1], events[2], events[3]
    m.morning[up:, 0] = 2.0
    m.morning[down:, 0] = 1.0
    # Hold from the start, sell at 2.0, buy back at 2.0, sell at 1.0: all within one calendar year.
    hold = lambda i: i < up or again <= i < down  # noqa: E731
    monkeypatch.setattr(bt, "tranche_weights", lambda c, i, p, lev: np.array([1.0 if hold(i + 1) else 0.0, 0, 0]))
    r = bt.run(m, bt.Params(tranche_days=(1,), cost=0.0), str(days[i0].date()))
    after_sale = 1e6 + 1e6 * (1 - bt.TAX)
    assert r.equity.loc[days[up]] == pytest.approx(after_sale)
    loss = after_sale / 2
    assert r.final_after_tax == pytest.approx(1e6 + (1e6 - loss) * (1 - bt.TAX))  # part of the tax refunded


def test_zero_tax_and_cost_beats_taxed(market):
    p = bt.Params()
    assert bt.run(market, replace(p, tax=0.0), "2012-01-04").final_after_tax > bt.run(market, p, "2012-01-04").final_after_tax
    r = bt.run(market, p, "2012-01-04")
    assert bt.run(market, replace(p, carry=True), "2012-01-04").final_after_tax >= r.final_after_tax - 1e-6
    assert (r.targets.sum(axis=1) <= 1 + 1e-9).all()
