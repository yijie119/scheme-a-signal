"""交互式回测图：持仓明细须与回测引擎一致，已提交的页面须与流程图上的数字一致。"""
import json
import re
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "research"), str(ROOT / "scripts")]
import backtest as bt  # noqa: E402
import generate_backtest_preview as gp  # noqa: E402
import generate_flowchart_a4 as g  # noqa: E402


@pytest.fixture(scope="module")
def page() -> dict:
    html = gp.OUT_HTML.read_text(encoding="utf-8")
    return json.loads(re.search(r'<script type="application/json" id="data">(.+?)</script>', html, re.S)[1])


@pytest.fixture(scope="module")
def market():
    rng = np.random.default_rng(8)
    days = pd.bdate_range("2010-01-04", "2016-12-30")
    close = np.exp(np.cumsum(rng.normal([6e-4, 6e-4, 3e-4], [0.02, 0.012, 0.009], (len(days), 3)), axis=0))
    return bt.Market(days, close, np.vstack([close[:1], close[:-1]]))


def _price_pnl(r: bt.Result, m: bt.Market) -> float:
    """What the page calls the profit of the three ETFs: yesterday's value times today's return."""
    px = pd.DataFrame(m.morning, index=m.days, columns=m.names).reindex(r.equity.index)
    return float((r.holdings[list(m.names)].shift(1) * px.pct_change()).sum().sum())


def test_holdings_explain_the_equity_curve(market):
    p = bt.Params()
    r = bt.run(market, p, "2012-01-04")
    assert np.allclose(r.holdings.sum(axis=1), r.equity)
    assert (r.holdings >= -1e-6).all().all()
    # Without cost and tax, price moves explain every yen; with them, the rest is a loss.
    free = bt.run(market, replace(p, tax=0.0, cost=0.0), "2012-01-04")
    assert _price_pnl(free, market) == pytest.approx(free.equity.iloc[-1] - free.equity.iloc[0], abs=1e-3)
    assert r.equity.iloc[-1] - r.equity.iloc[0] < _price_pnl(r, market)


def test_committed_page_matches_the_flowchart_numbers(page):
    assert page["dates"][0] == g.FULL_START and page["dates"][-1] == g.METRICS_END, "请重新运行 scripts/generate_backtest_preview.py"
    final = {r["key"]: r for r in page["final"]}
    for key, (scheme, rule) in gp.STRATEGIES.items():
        sc = g.SCHEMES[scheme]["rules"][rule]
        cagr, maxdd, _, value = sc["full"]
        assert final[key]["cagr"] * 100 == pytest.approx(cagr, abs=0.05)
        assert final[key]["maxdd"] * 100 == pytest.approx(maxdd, abs=0.1)
        assert final[key]["value"] / 1e4 == pytest.approx(value, abs=6)
        assert final[key]["trades"] == pytest.approx(sc["trades"], abs=0.1)
        assert final[key]["tax"] == (sc["params"].tax > 0)


def test_committed_page_data_is_complete(page):
    n = len(page["dates"])
    assert page["dates"] == sorted(set(page["dates"]))
    assert set(page["final"][i]["key"] for i in range(len(page["final"]))) == set(page["curves"])
    assert all(len(c) == n and min(c) > 0 for c in page["curves"].values())
    assert set(page["holdings"]) == set(gp.STRATEGIES)
    for key, h in page["holdings"].items():
        invested = np.array([h["jp"], h["us"], h["au"]])
        assert invested.shape == (3, n) and invested.min() >= 0
        assert (invested.sum(axis=0) <= np.array(page["curves"][key]) + 3).all()  # each value is rounded to a yen


def test_page_is_built_from_the_current_template(page):
    assert gp.render_html(page) == gp.OUT_HTML.read_text(encoding="utf-8"), "请重新运行 scripts/generate_backtest_preview.py"


def test_every_version_opens_its_own_holdings(page):
    """The phone page opens the chart with #<version>; each version needs a tab whose key starts with it."""
    index = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    assert "./backtest_preview.html#${activePresetKey()}" in index
    tabs = re.findall(r'\{ key: "(\w+)", tab:', gp.TEMPLATE.read_text(encoding="utf-8"))
    assert set(tabs) == set(page["holdings"])
    for version in g.SCHEMES:
        assert any(t.startswith(version) for t in tabs), version


@pytest.mark.skipif(not (bt.DATA / "SOX.csv").exists(), reason="先运行 research/fetch_data.py")
def test_committed_page_matches_engine(page):
    now = gp.build_payload()
    for key, c in now["curves"].items():
        assert np.allclose(c, page["curves"][key], rtol=0.01), key
