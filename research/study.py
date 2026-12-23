"""Parameter robustness and pre-declared candidates. Selection uses 2001-2013, checking uses 2014 on."""
from __future__ import annotations

import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from backtest import Params, load_market, run  # noqa: E402

B = Params()
from dataclasses import replace as R  # noqa: E402

CASES: dict[str, tuple[str, Params]] = {"现行方案": ("2x", B)}
def add(name, mk="2x", **k): CASES[name] = (mk, R(B, **k))  # noqa: E302,E704

for b in (0.0, 0.05, 0.10, 0.12, 0.15): add(f"缓冲带 {b:.0%}", band=b)
for f in (0.08, 0.10, 0.15): add(f"波动率下限 {f:.0%}", rv_floor=f)
for w in (40, 90, 120): add(f"波动率窗口 {w}日", rv_window=w)
for h in ((126, 252), (63, 252), (252,), (126,), (42, 126, 252), (21, 63, 126, 252), (84, 168, 252), (50, 100, 200), (76, 151, 302)):
    add("动量 " + "/".join(map(str, h)), horizons=h)
for d in ((1,), (11,), (6, 16), (1, 6, 11, 16)): add("调仓日 " + "/".join(map(str, d)), tranche_days=d)
for c in (0.3, 0.4, 0.6): add(f"日股2倍上限 {c:.0%}", cap_jp=c)
for s in (0.35, 0.75, 1.0): add(f"单只入选时 {s:.0%}", solo=s, cap_jp=B.cap_jp)
for v in (0.12, 0.15, 0.18, 0.20): add(f"组合波动率上限 {v:.0%}", vol_cap=v)
add("Top3 全部入选", top=3); add("Top1", top=1, solo=1.0)
add("日股改用1倍", "1x", cap_jp=1.0)
add("晚1天成交", delay=1); add("晚2天成交", delay=2)
add("成本 0.01%", cost=1e-4); add("成本 0.15%", cost=15e-4)
add("亏损3年繰越控除", carry=True)

SPANS = {"全期": ("2002-03-01", None), "选": ("2002-03-01", "2013-12-30"), "验": ("2014-01-06", None)}
_mk = {}


def market(k):
    if k not in _mk:
        _mk[k] = load_market() if k == "2x" else load_market("1321", 1.0, 0.0012)
    return _mk[k]


def one(name):
    mk, p = CASES[name]
    row = {"方案": name}
    for s, (a, b) in SPANS.items():
        r = run(market(mk), p, a, b)
        row |= {f"{s}税后": r.cagr(), f"{s}回撤": r.maxdd(), f"{s}夏普": r.sharpe()}
        if s == "全期":
            row["笔/年"] = r.orders / (len(r.equity) / 245)
    return row


if __name__ == "__main__":
    with ProcessPoolExecutor(4) as ex:
        t = pd.DataFrame(ex.map(one, CASES, chunksize=3)).set_index("方案")
    pct = [c for c in t if "夏普" not in c and c != "笔/年"]
    print(t.assign(**{c: (t[c] * 100).round(1) for c in pct}).round(2).to_string())
