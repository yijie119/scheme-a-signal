"""A4 流程图：每个版本一张，规则、算例与回测指标须与模型一致。"""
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
import generate_flowchart_a4 as g  # noqa: E402
import update_signal as u  # noqa: E402

RULES = [(k, r) for k, sc in g.SCHEMES.items() for r in sc["rules"]]


@pytest.fixture
def signal() -> dict:
    """The published file, with every version moved to a known state: 3/6/12 rule, two assets held."""
    s = json.loads((ROOT / "docs" / "signal_latest.json").read_text(encoding="utf-8"))
    s["warnings"] = []
    for key in s["presets"]:
        _set_rule(s, key, "3/6/12")
    return s


def _set_rule(s: dict, key: str, rule: str) -> None:
    p = s["presets"][key]
    jp = p["assets"][0]
    rng = np.random.default_rng(4)
    r = rng.normal([1.5e-3, 1.0e-3, -8e-4], [0.02, 0.012, 0.01], (320, 3))
    df = pd.DataFrame(100 * np.exp(r.cumsum(0)), index=pd.bdate_range("2025-01-01", periods=320), columns=p["assets"])
    a, b = (u.compute_single_tranche(df, i, jp, "1545", blend=rule == "blend") for i in (300, 310))
    tw = {c: (a["weights"][c] + b["weights"][c]) / 2 if p["mode"] == "A" else a["weights"][c] for c in p["assets"]}
    p.update(signal_rule=rule, tranche_a=a, tranche_b=b if p["mode"] == "A" else None, target_weights=tw,
             target_cash=max(0.0, 1 - sum(tw.values())), blockers=[], is_rebal_today=False)


def _text(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html.split("<body>")[1]).replace("&gt;", ">").replace("&amp;", "&")


def test_every_selectable_version_has_its_own_flowchart(signal):
    page = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    options = dict(re.findall(r'<option value="(\w+)">(.+?) \(', page))
    assert set(options) == set(signal["presets"]) == set(g.SCHEMES)
    for key, name in options.items():
        assert g.SCHEMES[key]["name"] == name == signal["presets"][key]["label"].split(" (")[0]
        assert g.out_png(key).exists(), f"缺少 {key} 的流程图，请运行 scripts/generate_flowchart_a4.py"


@pytest.mark.parametrize("key,rule", RULES)
def test_flowchart_rules_follow_the_model(signal, key, rule):
    _set_rule(signal, key, rule)
    preset, text = signal["presets"][key], _text(g.render_html(key, signal))
    assert g.SCHEMES[key]["name"] in text and signal["generated_at_jst"] in text
    assert ("③+ 两种信号合成" in text) == (rule == "blend")
    assert ("切片 B（占 50% 资金）" in text) == (preset["mode"] == "A")
    assert ("最多 50%，超出部分给另一只" in text) == u.ASSET_META[preset["assets"][0]]["is_lev"]
    assert ("源泉徴収あり" in text) == (key != "C_1321")
    for code, w in preset["target_weights"].items():
        assert code in text and f"{w * 100:.1f}%" in text


def test_every_live_rule_has_a_chart():
    """Scheme A switches rule on BLEND_FROM; the chart for the new rule must be ready before that day."""
    for key, sc in g.SCHEMES.items():
        assert set(sc["rules"]) == ({"3/6/12"} if key.startswith("C") else {"3/6/12", "blend"})


def test_first_build_orders_come_from_the_web_page_logic(signal):
    for key, sc in g.SCHEMES.items():
        preset = signal["presets"][key]
        plan, text = g.first_build_plan(preset, signal, sc["example_cash"]), _text(g.render_html(key, signal))
        assert plan["buyOrders"] and not plan["sellOrders"]
        for o in plan["buyOrders"]:
            assert o["shares"] % u.ASSET_META[o["code"]]["lot"] == 0
            assert f"买 {o['code']}：{o['shares']:,} 口" in text
        assert sum(o["lockCost"] for o in plan["buyOrders"]) <= sc["example_cash"]


def test_flowchart_withholds_orders_when_the_signal_is_blocked(signal):
    assert "暂勿按本图下单" not in g.render_html("A_1579", signal)
    signal["presets"]["A_1579"]["blockers"] = ["切片B 的信号日 2026-12-14 缺少 1579.T 收盘价"]
    html = g.render_html("A_1579", signal)
    assert "暂勿按本图下单" in html and "首次建仓</div>" not in html
    assert "暂勿按本图下单" not in g.render_html("A_1458", signal)


needs_data = pytest.mark.skipif(not (bt.DATA / "N225.csv").exists(), reason="先运行 research/fetch_data.py")


@needs_data
@pytest.mark.parametrize("key,rule", RULES)
def test_flowchart_metrics_match_engine(key, rule):
    """体检卡里的数字是写死的，这里用回测引擎重算，防止模型改了而图没改。"""
    sc = g.SCHEMES[key]["rules"][rule]
    m = bt.load_market(*g.SCHEMES[key]["market"])
    for span, start in (("full", g.FULL_START), ("recent", g.RECENT_START)):
        r = bt.run(m, sc["params"], start, g.METRICS_END)
        got = (r.cagr() * 100, r.maxdd() * 100, r.sharpe(), r.final_after_tax / 1e4)
        for value, want, tol in zip(got, sc[span], (0.05, 0.1, 0.01, 6)):
            assert value == pytest.approx(want, abs=tol), span
        if span == "full":
            ye = [r.equity.iloc[0], *r.equity.resample("YE").last()]
            assert len(ye) - 1 == 25
            assert sum(b > a for a, b in zip(ye, ye[1:])) == sc["positive_years"]
            assert str((r.equity / r.equity.cummax()).idxmin().date())[:7] == sc["worst"]
            assert r.orders / (len(r.equity) / 245) == pytest.approx(sc["trades"], abs=0.1)


@needs_data
@pytest.mark.parametrize("key,rule", [("A_1579", "3/6/12"), ("A_1579", "blend"), ("C_1321", "3/6/12")])
def test_rebalance_day_luck_matches_engine(key, rule):
    m, p = bt.load_market(*g.SCHEMES[key]["market"]), g.SCHEMES[key]["rules"][rule]["params"]
    days = {"single": [(d,) for d in range(1, 19)], "dual": [(d, d + 10) for d in range(1, 9)]}
    for kind, want in g.DAY_LUCK[key[0], rule].items():
        got = [bt.run(m, replace(p, tranche_days=d), g.FULL_START, g.METRICS_END).cagr() * 100 for d in days[kind]]
        assert (min(got), max(got)) == pytest.approx(want, abs=0.1)
