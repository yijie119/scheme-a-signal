"""Stress test of the best candidate (12-month momentum only) against the live rule."""
from __future__ import annotations

import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace as R
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from backtest import Params, load_market, run  # noqa: E402

B, C = Params(), Params(horizons=(252,))
START = "2002-03-01"
_m = {}


def mk(real=True):
    if real not in _m:
        _m[real] = load_market(real_etf=real)
    return _m[real]


def job(a):
    p, start, real, end = a
    r = run(mk(real), p, start, end)
    return r.cagr(), r.maxdd()


def many(ex, args):
    return list(ex.map(job, args, chunksize=4))


if __name__ == "__main__":
    pc = lambda x: f"{x * 100:5.1f}"  # noqa: E731
    with ProcessPoolExecutor(4) as ex:
        print("单一回看期（日）：税后年化 / 最大回撤，2002-03 起；选段到2013；验段2014起")
        hs = [147, 168, 189, 210, 231, 241, 252, 262, 273, 294, 315, 336]
        a = many(ex, [(R(B, horizons=(h,)), "2002-03-01", True, None) for h in hs])
        s = many(ex, [(R(B, horizons=(h,)), "2002-03-01", True, "2013-12-30") for h in hs])
        v = many(ex, [(R(B, horizons=(h,)), "2014-01-06", True, None) for h in hs])
        for h, x, y, z in zip(hs, a, s, v):
            print(f"  {h}: {pc(x[0])} {pc(x[1])} | {pc(y[0])} {pc(y[1])} | {pc(z[0])} {pc(z[1])}")

        pairs = [(d, d + 10) for d in range(1, 11)]
        x = many(ex, [(R(p, tranche_days=t), START, True, None) for p in (B, C) for t in pairs])
        b, c = np.array(x[:10]), np.array(x[10:])
        print("调仓日换成 (1,11)…(10,20)：现行", [pc(i) for i in b[:, 0]], "\n                        12个月", [pc(i) for i in c[:, 0]])
        print("  回撤 现行", [pc(i) for i in b[:, 1]], "\n     12个月", [pc(i) for i in c[:, 1]])

        ys = [f"{y}-03-01" for y in range(2002, 2025, 2)]
        x = many(ex, [(p, y, True, None) for p in (B, C) for y in ys])
        n = len(ys)
        print("不同起始年到今天：", {y[:4]: (pc(x[i][0]), pc(x[i + n][0])) for i, y in enumerate(ys)})
        x = many(ex, [(p, START, False, None) for p in (B, C)])
        print("全部用合成日经2倍：", [(pc(i), pc(j)) for i, j in x])

    # The tax-free curves isolate the signal; the taxed account values show what is kept.
    eb, ec = (run(mk(), p, START).equity for p in (B, C))
    yb, yc = (e.groupby(e.index.year).last() / e.groupby(e.index.year).first() - 1 for e in (eb, ec))
    d = (yc - yb) * 100
    print("逐年差（12个月 − 现行，百分点）：", d.round(1).to_dict(), f"胜 {int((d > 0.05).sum())} 负 {int((d < -0.05).sum())}")
    diff = (np.log(ec).diff() - np.log(eb).diff()).dropna().to_numpy()
    rng = np.random.default_rng(0)
    L, N = 120, len(diff)
    k = N // L + 1
    st = rng.integers(0, N - L, (5000, k))
    cs = np.concatenate([[0], np.cumsum(diff)])
    ann = (cs[st + L] - cs[st]).sum(1) / (k * L) * 245 * 100
    print(f"年化差 {diff.mean() * 245 * 100:.2f}pp，区块自助抽样 90% 区间 [{np.percentile(ann, 5):.2f}, {np.percentile(ann, 95):.2f}]，≤0 的比例 {np.mean(ann <= 0):.1%}")
