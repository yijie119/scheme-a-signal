"""Second batch, also fixed in advance: signal blend, and an untouched core (tax deferred) next to the momentum part."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import backtest as bt  # noqa: E402

W = bt.load_wide()
M = W.pick("JP2", "NDX", "AU")
SPANS = {"全": ("2002-03-01", None), "选": ("2002-03-01", "2013-12-30"), "验": ("2014-01-06", None), "2020起": ("2020-01-06", None)}
LIVE, SLOW = bt.Params(), bt.Params(horizons=(252,))


def blend(m, a, b):
    """Average the targets of the two signals before the 8 % band is applied."""
    base = bt.tranche_weights
    bt.tranche_weights = lambda c, i, p, lev: (base(c, i, LIVE, lev) + base(c, i, SLOW, lev)) / 2
    try:
        return bt.run(m, LIVE, a, b)
    finally:
        bt.tranche_weights = base


def hold(name, a, b):
    k = W.names.index(name)
    d = W.days
    i0, i1 = d.searchsorted(pd.Timestamp(a)), d.searchsorted(pd.Timestamp(b), side="right") if b else len(d)
    e = pd.Series(W.morning[i0:i1, k] / W.morning[i0, k], d[i0:i1])
    return e, e.iloc[-1] - bt.TAX * max(0.0, e.iloc[-1] - 1)


def line(e, final):
    r = bt.Result(e, final, 0, 0, pd.DataFrame())
    return f"{r.cagr() * 100:5.1f} {r.maxdd() * 100:6.1f} {r.sharpe():5.2f}"


if __name__ == "__main__":
    rows = {}
    for s, (a, b) in SPANS.items():
        r = {"现行 3/6/12月": bt.run(M, LIVE, a, b), "只看12月": bt.run(M, SLOW, a, b), "两种信号各半": blend(M, a, b)}
        for n, x in r.items():
            rows.setdefault(n, {})[s] = line(x.equity, x.final_after_tax)
        for core in ("SPX", "NDX"):
            e, f = hold(core, a, b)
            rows.setdefault(f"一直持有 {core}", {})[s] = line(e, f)
            for w in (0.3, 0.5):
                for n in ("现行 3/6/12月", "只看12月"):
                    x = r[n]
                    rows.setdefault(f"{w:.0%} {core}底仓 + {n}", {})[s] = line(w * e + (1 - w) * x.equity / 1e6, w * f + (1 - w) * x.final_after_tax / 1e6)
    print("每格：税后年化%  最大回撤%  夏普\n", pd.DataFrame(rows).T.to_string())
    print("\n换 10 组调仓日 (1,11)…(10,20)，全期税后年化 / 最大回撤 的平均与最差")
    from dataclasses import replace
    res = {"现行 3/6/12月": [], "只看12月": [], "两种信号各半": []}
    base = (LIVE, SLOW)
    for d in range(1, 11):
        LIVE, SLOW = (replace(p, tranche_days=(d, d + 10)) for p in base)
        for n, x in (("现行 3/6/12月", bt.run(M, LIVE, "2002-03-01")), ("只看12月", bt.run(M, SLOW, "2002-03-01")), ("两种信号各半", blend(M, "2002-03-01", None))):
            res[n].append((x.cagr() * 100, x.maxdd() * 100))
    for n, x in res.items():
        x = np.array(x)
        print(f"  {n}: 年化 平均 {x[:, 0].mean():.1f} 最低 {x[:, 0].min():.1f}；回撤 平均 {x[:, 1].mean():.1f} 最深 {x[:, 1].min():.1f}")
    LIVE, SLOW = base
    e0 = np.log(bt.run(M, LIVE, "2002-03-01").equity).diff().dropna()
    rng = np.random.default_rng(0)
    for n, x in (("只看12月", bt.run(M, SLOW, "2002-03-01")), ("两种信号各半", blend(M, "2002-03-01", None))):
        d = (np.log(x.equity).diff().dropna() - e0).to_numpy()
        cs, L = np.concatenate([[0], np.cumsum(d)]), 120
        st = rng.integers(0, len(d) - L, (5000, len(d) // L + 1))
        a = (cs[st + L] - cs[st]).sum(1) / (st.shape[1] * L) * 24500
        print(f"  {n} − 现行：{d.mean() * 24500:+.2f}pp，90% 区间 [{np.percentile(a, 5):.1f}, {np.percentile(a, 95):.1f}]，不优于现行的抽样 {np.mean(a <= 0):.0%}")
