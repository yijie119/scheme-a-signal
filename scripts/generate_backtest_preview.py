#!/usr/bin/env python3
"""
生成交互式净值与持仓回测图 docs/backtest_preview.html（单个文件，离线可看，手机页「打开交互式净值与持仓回测图」打开的就是它）。

方案、参数和起止日期取自 generate_flowchart_a4.py 的 SCHEMES / FULL_START / METRICS_END，
所以图上的数字和流程图体检卡、research/RESULTS.md 是同一次回测。页面里只有换算成 100 万円的曲线，不含原始行情。

运行：python research/fetch_data.py && python scripts/generate_backtest_preview.py
不随每日信号更新；改了模型或 METRICS_END 之后重新运行一次（tests/test_backtest_preview.py 会提醒）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "research")]

import backtest as bt  # noqa: E402
from generate_flowchart_a4 import FULL_START, METRICS_END, SCHEMES  # noqa: E402
from update_signal import _sanitize_etf_series  # noqa: E402

TEMPLATE = Path(__file__).with_name("backtest_preview_template.html")
OUT_HTML = ROOT / "docs" / "backtest_preview.html"
CAPITAL = 1e6

# 页面里的键 → (版本, 规则)
STRATEGIES = {
    "A_1579_blend": ("A_1579", "blend"),
    "A_1579_base": ("A_1579", "3/6/12"),
    "A_1458_blend": ("A_1458", "blend"),
    "C_1321_base": ("C_1321", "3/6/12"),
}
SYNTHETIC = {
    "1579": "用 2 倍日经平均合成",
    "1458": "用 2 倍日经平均合成",
    "1321": "用日经平均合成",
    "1545": "NASDAQ100 × 美元日元合成",
    "314A": "黄金期货 × 美元日元合成",
}


def _yen(s: pd.Series) -> list[int]:
    return [int(x) for x in s.round()]


def _etf_close(code: str) -> pd.Series:
    df = pd.read_csv(bt.DATA / f"{code}.csv", parse_dates=["Date"], index_col="Date").sort_index()
    return _sanitize_etf_series(code, df)[0].loc[:METRICS_END]


def _hold(m: bt.Market, name: str) -> pd.Series:
    """100 万円 bought on the first day and never sold."""
    s = pd.Series(m.morning[:, m.names.index(name)], index=m.days).loc[FULL_START:METRICS_END]
    return s / s.iloc[0] * CAPITAL


def build_payload() -> dict:
    curves, holdings, etfs, final = {}, {}, {}, []
    markets = {k: bt.load_market(*sc["market"]) for k, sc in SCHEMES.items()}
    for key, (scheme, rule) in STRATEGIES.items():
        p = SCHEMES[scheme]["rules"][rule]["params"]
        r = bt.run(markets[scheme], p, FULL_START, METRICS_END, CAPITAL)
        curves[key] = r.equity
        holdings[key] = {name.lower(): _yen(r.holdings[name]) for name in bt.ASSETS}
        final.append({"key": key, "cagr": r.cagr(), "maxdd": r.maxdd(), "value": r.final_after_tax,
                      "trades": r.orders / (len(r.equity) / 245), "tax": p.tax > 0})

    for scheme, m in markets.items():
        code, close = SCHEMES[scheme]["market"][0], _etf_close(SCHEMES[scheme]["market"][0])
        curves[code] = _hold(m, "JP")
        # The last morning value in yen per unit: the actual close, moved back to that morning.
        i = m.days.get_loc(curves[code].index[-1])
        etfs[code] = {"price": float(close.iloc[-1] * m.morning[i, 0] / m.close[i, 0]), "real_from": str(close.index[1].date())}
    for code, name in (("1545", "US"), ("314A", "AU")):
        curves[code] = _hold(markets["A_1579"], name)
        etfs[code] = {"price": float(_etf_close(code).iloc[-1]), "real_from": None}
    for code, e in etfs.items():
        e["synthetic"] = SYNTHETIC[code]
    curves["SPX"] = _hold(bt.load_wide(), "SPX")

    for key in ("1321", "SPX", "1579", "1458", "1545", "314A"):
        s = curves[key]
        value = s.iloc[-1] - bt.TAX * max(0.0, s.iloc[-1] - CAPITAL)
        r = bt.Result(s, value, 0, 0.0, pd.DataFrame())
        final.append({"key": key, "cagr": r.cagr(), "maxdd": r.maxdd(), "value": value, "trades": None, "tax": True})

    dates = curves["A_1579_blend"].index
    assert all(s.index.equals(dates) for s in curves.values())
    return {
        "dates": [str(d.date()) for d in dates],
        "curves": {k: _yen(s) for k, s in curves.items()},
        "holdings": holdings,
        "etfs": etfs,
        "final": [{k: round(v, 5) if isinstance(v, float) else v for k, v in row.items()} for row in final],
    }


def render_html(payload: dict) -> str:
    return TEMPLATE.read_text(encoding="utf-8").replace("__DATA_JSON__", json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


def main() -> None:
    payload = build_payload()
    OUT_HTML.write_text(render_html(payload), encoding="utf-8")
    print(f"[OK] {OUT_HTML} | {payload['dates'][0]} .. {payload['dates'][-1]} | {len(payload['dates'])} days | {OUT_HTML.stat().st_size / 1024:.0f} KB")
    for r in payload["final"]:
        print(f"     {r['key']:<13} {r['cagr'] * 100:6.2f}%  {r['maxdd'] * 100:6.1f}%  {r['value'] / 1e4:8.1f}万円")


if __name__ == "__main__":
    main()
