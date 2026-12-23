"""Product re-selection: asset pools x rules, chosen on 2002-2013 and checked on 2014 onwards.

Rule fixed before looking at results: among combinations whose 2002-2013 drawdown is no deeper than the
live scheme's, take the highest after-tax return of 2002-2013.
"""
from __future__ import annotations

import itertools
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from backtest import Params, load_wide, run  # noqa: E402

POOLS = {
    "现行 日2x/纳/金": ("JP2", "NDX", "AU"),
    "日2x/纳2x/金": ("JP2", "NDX2", "AU"),
    "日2x/标普/金": ("JP2", "SPX", "AU"),
    "日1x/纳/金": ("JP1", "NDX", "AU"),
    "日1x/标普/金": ("JP1", "SPX", "AU"),
    "日2x/纳/金+标普": ("JP2", "NDX", "AU", "SPX"),
    "日2x/纳/金+美债": ("JP2", "NDX", "AU", "TLT"),
    "日2x/纳2x/金+美债": ("JP2", "NDX2", "AU", "TLT"),
    "日2x/纳/金+半导体": ("JP2", "NDX", "AU", "SOX"),
    "日2x/纳/金+白银": ("JP2", "NDX", "AU", "AG"),
    "日2x/标普/金+美债": ("JP2", "SPX", "AU", "TLT"),
    "七只": ("JP2", "NDX", "AU", "SPX", "SOX", "AG", "TLT"),
}
RULES = {f"{hn}·{mn}{vn}": dict(horizons=h, vol_cap=v, **k)
         for (hn, h), (mn, k), (vn, v) in itertools.product(
             {"3/6/12月": (63, 126, 252), "12月": (252,)}.items(),
             {"前2名": dict(top=2), "前3名": dict(top=3), "各自独立": dict(mode="each")}.items(),
             {"": None, "·波动≤20%": 0.20}.items())}
LIVE = ("现行 日2x/纳/金", "3/6/12月·前2名")
START, SPLIT = "2002-03-01", "2014-01-06"
_w = None


def one(key):
    global _w
    _w = _w or load_wide()
    m, p = _w.pick(*POOLS[key[0]]), Params(**RULES[key[1]])
    a, b = run(m, p, START, "2013-12-30"), run(m, p, SPLIT)
    f = run(m, p, START)
    row = {"选年化": a.cagr(), "选回撤": a.maxdd(), "选夏普": a.sharpe(), "验年化": b.cagr(), "验回撤": b.maxdd(), "验夏普": b.sharpe(),
           "全年化": f.cagr(), "全回撤": f.maxdd(), "全夏普": f.sharpe(), "笔/年": f.orders / len(f.equity) * 245}
    return key, row, np.log(f.equity).diff().dropna()


def cscv(ret: pd.DataFrame, blocks: int = 12) -> tuple[float, float]:
    """How often the in-sample best (by Sharpe) ranks below the median out of sample, over all half splits."""
    parts = np.array_split(ret.to_numpy(), blocks)
    s1, s2, n = (np.array([f(x) for x in parts]) for f in (lambda x: x.sum(0), lambda x: (x ** 2).sum(0), len))

    def sharpe(ix):
        ix = list(ix)
        k = n[ix].sum()
        mu = s1[ix].sum(0) / k
        return mu / np.sqrt(s2[ix].sum(0) / k - mu ** 2)

    live = ret.columns.get_loc(LIVE)
    rank, beat = [], []
    for ins in itertools.combinations(range(blocks), blocks // 2):
        out = [i for i in range(blocks) if i not in ins]
        best, o = int(np.argmax(sharpe(ins))), sharpe(out)
        rank.append((o < o[best]).mean())
        beat.append(o[best] > o[live])
    return float(np.mean(np.array(rank) < 0.5)), float(np.mean(beat))


if __name__ == "__main__":
    keys = list(itertools.product(POOLS, RULES))
    with ProcessPoolExecutor(4) as ex:
        out = list(ex.map(one, keys, chunksize=6))
    t = pd.DataFrame({k: r for k, r, _ in out}).T.astype(float)
    ret = pd.concat({k: e for k, _, e in out}, axis=1)
    show = lambda d: d.assign(**{c: (d[c] * 100).round(1) for c in d if "年化" in c or "回撤" in c}).round(2).to_string()  # noqa: E731
    print("现行方案\n", show(t.loc[[LIVE]]))
    ok = t[t["选回撤"] >= t.loc[LIVE, "选回撤"]].sort_values("选年化", ascending=False)
    print(f"\n{len(t)} 个组合，{len(ok)} 个满足回撤条件；前半段排名前 12：\n", show(ok.head(12)))
    print("\n各资产池平均\n", show(t.groupby(level=0, sort=False).mean()))
    print("\n各规则平均\n", show(t.groupby(level=1, sort=False).mean()))
    print("\n前后半段排名相关：年化 %.2f 夏普 %.2f" % tuple(t[f"选{c}"].rank().corr(t[f"验{c}"].rank()) for c in ("年化", "夏普")))
    print("后半段好于现行方案的比例：年化 %.0f%% 夏普 %.0f%%" % tuple(100 * (t[f"验{c}"] > t.loc[LIVE, f"验{c}"]).mean() for c in ("年化", "夏普")))
    print("过拟合概率 %.0f%%；样本内第一名在样本外好于现行方案的比例 %.0f%%" % tuple(100 * x for x in cscv(ret)))
