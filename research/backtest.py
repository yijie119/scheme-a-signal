"""Backtest of Scheme A in a 特定口座（源泉徴収あり）.

Timing. The signal of Tokyo day t uses Tokyo closes up to t-1 and US closes dated up to t-1 (known at
06:00 JST on t). Orders are filled on the morning of t:
  * 1545 / 314A follow NDX and gold in yen, so their morning price is the synthetic value after that
    same US close;
  * the Nikkei ETF is filled at the Nikkei's open of day t, i.e. after the overnight gap.
The account is valued at those same morning prices.

Tax. Moving-average cost, 20.315 % on the year's net realised gain, withheld at each sale and refunded
within the year when a later sale loses money. By default a net loss is NOT carried into later years,
because that needs a 確定申告; `carry=True` models the 3-year 繰越控除.

Fractional units, no dividends, no interest on cash.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from update_signal import _sanitize_etf_series, valid_closes  # noqa: E402

DATA = Path(__file__).parent / "data"
ASSETS = ("JP", "US", "AU")
TAX = 0.20315


@dataclass(frozen=True)
class Params:
    horizons: tuple = (63, 126, 252)
    blend: tuple = ()           # further horizon sets; their targets are averaged with the first
    rv_window: int = 60
    rv_floor: float = 0.05
    top: int = 2
    cap_jp: float = 0.50        # cap on each 2x ETF inside one tranche
    solo: float = 0.50          # weight when only one asset qualifies
    mode: str = "rank"          # "rank": top N by score; "each": every asset has its own 1/N slot
    tranche_days: tuple = (1, 11)
    band: float = 0.08
    vol_cap: float | None = None  # cap on the target portfolio's 60-day volatility
    cost: float = 0.0005        # per side
    tax: float = TAX
    carry: bool = False
    delay: int = 0              # execute this many Tokyo days late


@dataclass
class Market:
    days: pd.DatetimeIndex
    close: np.ndarray    # signal value at Tokyo day t (US legs: after the US close dated t)
    morning: np.ndarray  # tradable value on the morning of day t
    names: tuple = ASSETS
    lev: tuple = (True, False, False)

    def pick(self, *names: str) -> "Market":
        k = [self.names.index(n) for n in names]
        return Market(self.days, self.close[:, k], self.morning[:, k], names, tuple(self.lev[i] for i in k))


def load_market(jp: str = "1579", lev: float = 2.0, jp_fee: float = 0.0099, real_etf: bool = True, data: Path = DATA) -> Market:
    def rd(n):
        return pd.read_csv(data / f"{n}.csv", parse_dates=["Date"], index_col="Date").sort_index()

    n = rd("N225")
    nc = valid_closes(n["Close"])
    days = nc.index
    no = n["Open"].astype(float).reindex(days)
    no = no.where((no > 0) & ((no / nc.shift(1) - 1).abs() < 0.2), nc.shift(1))
    ser = {k: valid_closes(rd(k)["Close"]) for k in ("NDX", "GCF", "USDJPY")}
    days = days[days >= max(s.index[0] for s in ser.values())]
    nc, gap = nc.reindex(days), (no / nc.shift(1) - 1).reindex(days).fillna(0.0)
    r_jp = lev * nc.pct_change().fillna(0.0) - jp_fee / 245
    if real_etf and (data / f"{jp}.csv").exists():
        etf, _ = _sanitize_etf_series(jp, rd(jp))
        r_real = etf.reindex(days).pct_change(fill_method=None)
        good = r_real.notna() & ((r_real - r_jp).abs() < 0.06)
        r_jp = r_real.where(good, r_jp)
    al = {k: s.reindex(days, method="ffill") for k, s in ser.items()}
    r_us = (al["NDX"] * al["USDJPY"]).pct_change().fillna(0.0) - 0.0022 / 245
    r_au = (al["GCF"] * al["USDJPY"]).pct_change().fillna(0.0) - 0.0022 / 245
    close = np.column_stack([(1 + r).cumprod() for r in (r_jp, r_us, r_au)])
    morning = np.vstack([close[:1], close[:-1]])
    morning[:, 0] *= 1 + lev * gap.to_numpy()
    return Market(days, close, morning)


def tranche_weights(close: np.ndarray, i: int, p: Params, lev: tuple = (True, False, False)) -> np.ndarray:
    """Target weights of one tranche from closes up to and including row i."""
    if p.blend:
        return np.mean([tranche_weights(close, i, replace(p, horizons=h, blend=()), lev) for h in (p.horizons, *p.blend)], axis=0)
    n = close.shape[1]
    lev = np.asarray(lev)
    mom = np.mean([close[i] / close[i - h] - 1 for h in p.horizons], axis=0)
    win = close[i - p.rv_window:i + 1]
    rets = win[1:] / win[:-1] - 1
    rv = np.maximum(rets.std(axis=0, ddof=1) * np.sqrt(252), p.rv_floor)
    w = np.zeros(n)
    if p.mode == "each":
        sel = [a for a in range(n) if mom[a] > 0]
        gross = len(sel) / n
    else:
        sel = [a for a in np.argsort(-mom / rv, kind="stable")[: p.top] if mom[a] > 0]
        gross = p.solo if len(sel) == 1 else 1.0
    if sel:
        w[sel] = 1 / rv[sel]
        w *= gross / w.sum()
        over = lev & (w > p.cap_jp)
        if over.any():
            extra = (w[over] - p.cap_jp).sum()
            w[over] = p.cap_jp
            others = [a for a in sel if not lev[a]]
            if len(sel) > 1 and others:
                w[others] += extra * w[others] / w[others].sum()
    if p.vol_cap and w.sum() > 0:
        vol = float(np.sqrt(w @ np.cov(rets.T) @ w * 252))
        w *= min(1.0, p.vol_cap / vol)
    return w


def plan(target: np.ndarray, pos: np.ndarray, px: np.ndarray, cash: float, tax_of, band: float) -> tuple[np.ndarray, np.ndarray]:
    """Continuous version of planOrders in docs/logic.js: units to sell and units to buy."""
    val = pos * px
    eq = cash + val.sum()
    diff = target - val / eq
    sell = np.zeros(len(px))
    buy = []
    for a in range(len(px)):
        if target[a] <= 1e-9 and pos[a] > 0:
            sell[a] = pos[a]
        elif pos[a] == 0 and target[a] > 1e-6:
            buy.append(a)
        elif abs(diff[a]) >= band:
            if diff[a] < 0:
                sell[a] = (val[a] - target[a] * eq) / px[a]
            else:
                buy.append(a)
    cash2 = cash + (sell * px).sum() - tax_of(sell)
    left = (pos - sell) * px
    eq2 = cash2 + left.sum()
    tcash = max(0.0, 1 - target.sum())
    excess = max(0.0, cash2 - tcash * eq2)
    idle = []
    if excess / eq2 >= 0.03 and excess >= 20000:
        idle = [a for a in range(len(px)) if a not in buy and sell[a] == 0 and target[a] > 1e-6 and target[a] * eq2 > val[a]]
    cand = buy + idle
    want = np.zeros(len(px))
    want[cand] = np.maximum(0.0, target[cand] * eq2 - val[cand])
    if want.sum() <= 0 or cash2 <= 0:
        return sell, np.zeros(len(px))
    scale = min(1.0, cash2 / want.sum())
    if idle and len(idle) == len(cand) and tcash > 1e-6:
        scale = min(scale, excess / want.sum())
    return sell, want * scale / px


@dataclass
class Result:
    equity: pd.Series      # account value, tax already withheld deducted
    final_after_tax: float  # everything sold on the last day
    orders: int
    turnover: float
    targets: pd.DataFrame
    holdings: pd.DataFrame | None = None  # value of each asset and "cash" on every morning, after that day's trades

    def cagr(self) -> float:
        yrs = (self.equity.index[-1] - self.equity.index[0]).days / 365.25
        return (self.final_after_tax / self.equity.iloc[0]) ** (1 / yrs) - 1

    def maxdd(self) -> float:
        return float((self.equity / self.equity.cummax() - 1).min())

    def sharpe(self) -> float:
        r = self.equity.pct_change().dropna()
        return float(r.mean() / r.std() * np.sqrt(245))


def run(m: Market, p: Params, start: str, end: str | None = None, capital: float = 1e6) -> Result:
    ym = m.days.year * 12 + m.days.month
    i0 = int(m.days.searchsorted(pd.Timestamp(start)))
    i1 = int(m.days.searchsorted(pd.Timestamp(end), side="right")) if end else len(m.days)
    td = np.empty(len(m.days), int)
    k = 0
    for i in range(len(m.days)):
        k = k + 1 if i and ym[i] == ym[i - 1] else 1
        td[i] = k
    need = max(*p.horizons, *(h for b in p.blend for h in b), p.rv_window)
    # Latest signal of every tranche already in force at the start (as a new user would see).
    tw = {}
    for d in p.tranche_days:
        i = next(i for i in range(i0, need, -1) if td[i] == d)
        tw[d] = tranche_weights(m.close, i - 1, p, m.lev)

    n = m.close.shape[1]
    pos, cost, cash = np.zeros(n), np.zeros(n), capital
    year, ytd, paid, pool = m.days[i0].year, 0.0, 0.0, []
    eq = np.empty(i1 - i0)
    held = np.empty((i1 - i0, n + 1))
    orders, turn, pending, hist = 0, 0.0, [], []

    for i in range(i0, i1):
        px = m.morning[i]
        if m.days[i].year != year:
            if p.carry:
                if ytd < 0:
                    pool.append([year, -ytd])
                else:
                    for q in pool:
                        if year - q[0] <= 3 and ytd > 0:
                            u = min(ytd, q[1])
                            q[1] -= u
                            ytd -= u
                            cash += u * p.tax
            year, ytd, paid = m.days[i].year, 0.0, 0.0
        if td[i] in tw:
            tw[td[i]] = tranche_weights(m.close, i - 1, p, m.lev)
            pending.append(i + p.delay)
        if i == i0 or i in pending:
            target = np.mean(list(tw.values()), axis=0)
            hist.append((m.days[i], *target))
            sell_px = px * (1 - p.cost)

            def tax_of(sell):
                return p.tax * max(0.0, ytd + (sell * (sell_px - cost)).sum()) - paid

            sell, buy = plan(target, pos, px, cash, tax_of, p.band)
            if sell.any():
                t = tax_of(sell)
                ytd += float((sell * (sell_px - cost)).sum())
                paid += t
                cash += float((sell * sell_px).sum()) - t
                pos = np.maximum(pos - sell, 0.0)
                pos[pos * px < 1e-6] = 0.0
            if buy.any():
                spend = float((buy * px).sum()) * (1 + p.cost)
                if spend > cash:
                    buy = buy * cash / spend
                new = pos + buy
                cost = np.where(buy > 0, (pos * cost + buy * px * (1 + p.cost)) / np.where(new > 0, new, 1), cost)
                pos = new
                cash -= float((buy * px).sum()) * (1 + p.cost)
            orders += int((sell > 0).sum() + (buy > 0).sum())
            turn += float(((sell + buy) * px).sum()) / eq_now(cash, pos, px)
        eq[i - i0] = eq_now(cash, pos, px)
        held[i - i0] = [*(pos * px), cash]

    gain = float((pos * (px * (1 - p.cost) - cost)).sum())
    final = cash + float((pos * px).sum()) * (1 - p.cost) - (p.tax * max(0.0, ytd + gain) - paid)
    e = pd.Series(eq, index=m.days[i0:i1])
    return Result(e, final, orders, turn, pd.DataFrame(hist, columns=["day", *m.names]).set_index("day"),
                  pd.DataFrame(held, index=e.index, columns=[*m.names, "cash"]))


def eq_now(cash, pos, px):
    return float(cash + (pos * px).sum())


def load_wide(data: Path = DATA) -> Market:
    """The live three assets plus proxies with enough history for other liquid Tokyo ETFs."""
    m2, m1 = load_market(data=data), load_market("1321", 1.0, 0.0012, data=data)
    d = m2.days

    def rd(name):
        return pd.read_csv(data / f"{name}.csv", parse_dates=["Date"], index_col="Date").sort_index()

    def on_tokyo(x: pd.Series) -> pd.Series:
        return x.reindex(d.union(x.index)).ffill().reindex(d)

    def level(name, div=False):
        f = rd(name)
        c = valid_closes(f["Close"])
        if not div:
            return c
        # US withholding 10 % and Japanese 20.315 % are taken from every distribution.
        dv = f["Dividends"].reindex(c.index).fillna(0.0) * 0.9 * (1 - TAX)
        return ((c + dv) / c.shift(1)).fillna(1.0).cumprod()

    fx = on_tokyo(level("USDJPY"))
    rf = on_tokyo(level("IRX").clip(lower=0) / 100) / 245

    def yen(name, fee, div=False):
        return (on_tokyo(level(name, div)) * fx).pct_change().fillna(0.0) - fee / 245

    def hedged(name, k, fee, div=False):
        r = on_tokyo(level(name, div)).pct_change().fillna(0.0)
        return k * (r - rf) - fee / 245

    extra = {
        "SPX": (yen("VFINX", 0.0007, True), False), "SOX": (yen("SOX", 0.0041), False), "AG": (yen("SIF", 0.0054), False),
        "NDX2": (hedged("NDX", 2.0, 0.0088), True), "TLT": (hedged("VUSTX", 1.0, 0.0015, True), False),
    }
    cl = np.column_stack([(1 + r).cumprod() for r, _ in extra.values()])
    mo = np.vstack([cl[:1], cl[:-1]])
    return Market(d, np.hstack([m2.close, m1.close[:, :1], cl]), np.hstack([m2.morning, m1.morning[:, :1], mo]),
                  ("JP2", "NDX", "AU", "JP1", *extra), (True, False, False, False, *(v for _, v in extra.values())))


def summary(m: Market, p: Params, start: str, end: str | None = None) -> dict:
    r = run(m, p, start, end)
    pre = run(m, replace(p, tax=0.0), start, end)
    yrs = len(r.equity) / 245
    return {"税后年化": r.cagr(), "税前年化": pre.cagr(), "最大回撤": r.maxdd(), "夏普": r.sharpe(),
            "笔数/年": r.orders / yrs, "换手/年": r.turnover / yrs}


def buy_hold(m: Market, w: np.ndarray, start: str, tax: float = TAX) -> dict:
    i0 = int(m.days.searchsorted(pd.Timestamp(start)))
    e = pd.Series((m.morning[i0:] / m.morning[i0]) @ w + 1 - w.sum(), index=m.days[i0:])
    final = e.iloc[-1] - tax * max(0.0, e.iloc[-1] - 1)
    r = Result(e, final, 0, 0.0, pd.DataFrame())
    return {"税后年化": r.cagr(), "最大回撤": r.maxdd(), "夏普": r.sharpe()}
