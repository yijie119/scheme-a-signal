"""Half of the money stays in 1579, the other half trades 1579 around it (做T). Does the trading add anything?

Each kind of trading is tested on the longest history that can decide it:
  limit   buy x % below the open, or sell part of the core x % above it, flat again at the close   daily bars, 2013 on
  scalp   768 combinations of trigger, target and stop, flat at the end of the day                 5-minute bars, last 60 days
  rules   95 textbook indicator rules, written down before the first run, filled at the next open  daily, hourly, 5-minute
          46 rules that sell the core first and buy it back lower, added after the first run       daily bars, 2014 on
  night   buy at the close, sell at the next open                                                  daily bars, 2013 on

A rule that is long part of the time earns money in a rising market without any skill. The rules are therefore compared with
holding their average position and never trading, and with the same rules shifted to random dates.

Account: the 特定口座 of backtest.py. Trades share one average cost with the core holding, and the purchases of a day are averaged in
before its sales are taxed. `apart=True` keeps the trades at a second broker, where they have a cost of their own.
Before 1579 was listed its prices are 2x the Nikkei's daily move minus the fee; the dividends a real fund earns are missing there.
Yahoo keeps 5-minute bars for 60 days only, so that part changes with the day the data is downloaded.
"""
from __future__ import annotations

import itertools
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import backtest as bt  # noqa: E402

DATA, TAX, COST = bt.DATA, bt.TAX, bt.Params().cost
OHLC = ["Open", "High", "Low", "Close"]
LISTED = pd.Timestamp("2013-05-09")  # first usable row of 1579 at Yahoo
END = pd.Timestamp("2026-12-24")     # last complete session behind RESULTS.md; move it forward with every new download
TICK = 0.000165                      # one step of 0.1 円 at about 600 円
MONEY = 5e5                          # the half that trades


# ---------------------------------------------------------------- prices
def read(name: str, data: Path = DATA) -> pd.DataFrame:
    return pd.read_csv(data / f"{name}.csv", parse_dates=["Date"], index_col="Date").sort_index().loc[:END]


def nikkei_moves(data: Path = DATA, fee: float = 0.0099) -> pd.DataFrame:
    """Open, high, low and close of a 2x fund on each day, relative to its own previous close."""
    n = read("N225", data)[OHLC].astype(float)
    n = n[n["Close"] > 0]
    return (1 + 2 * (n.div(n["Close"].shift(1), axis=0) - 1) - fee / 245).iloc[1:]


def load_1579(data: Path = DATA) -> pd.DataFrame:
    """Daily bars of 1579 on one price scale.

    Yahoo mixes price scales around the 2021 and 2024 splits, keeps empty rows for some holidays and lacks a few days.
    The missing days are filled with 2x the Nikkei.
    """
    d = read("1579", data)
    d = d.loc[(d.index >= LISTED) & (d["Volume"] > 0), OHLC].astype(float)
    k = pd.Series(np.where((d.index < "2024-06-28") & (d["Close"] > 1000), 0.01, 1.0), d.index)
    k["2021-03-03":"2021-03-04"] *= 2
    k["2024-07-01":"2024-07-01"] *= 100
    d, f = d.mul(k, axis=0), nikkei_moves(data)
    for day in f.index[(f.index > d.index[0]) & (f.index < d.index[-1])].difference(d.index):
        d.loc[day] = f.loc[day] * d["Close"][d.index < day].iloc[-1]
        d = d.sort_index()
    off = (d["Close"].pct_change() + 1 - f["Close"].reindex(d.index)).abs()
    if (off > 0.1).any():
        raise ValueError(f"1579 日线有无法解释的跳变，请检查拆股修正：{off.index[off > 0.1].strftime('%F').tolist()}")
    return d


def load_long(data: Path = DATA) -> pd.DataFrame:
    """1579 since its listing, the synthetic fund before."""
    real, f = load_1579(data), nikkei_moves(data)
    level = f["Close"].cumprod()
    syn = f.mul(level.shift(1).fillna(1.0), axis=0)
    syn = syn[syn.index < real.index[0]]
    return pd.concat([syn * (real["Open"].iloc[0] / f.loc[real.index[0], "Open"] / syn["Close"].iloc[-1]), real])


def load_bars(interval: str, data: Path = DATA) -> tuple[pd.DataFrame, np.ndarray]:
    """Intraday bars and the number of the day each belongs to. Yahoo's first bar often opens at the old close, so the
    opening price comes from the daily data."""
    x = pd.read_csv(data / f"1579_{interval}.csv")
    ts = pd.to_datetime(x["ts"], utc=True).dt.tz_convert("Asia/Tokyo")
    x = x.set_index(pd.DatetimeIndex(ts))[OHLC].astype(float).loc[:f"{END:%F}"]
    if x.empty:
        raise ValueError(f"{interval} 数据都在 END（{END:%F}）之后，请先把 END 改成最新的完整交易日。")
    date = x.index.tz_localize(None).normalize()
    first = np.r_[True, date[1:] != date[:-1]]
    o = load_1579(data)["Open"].reindex(date).to_numpy()
    fix = first & (np.abs(x["Open"].to_numpy() / np.where(o > 0, o, np.nan) - 1) < 0.25)
    x["Open"] = np.where(fix, o, x["Open"])
    x["High"], x["Low"] = x[["Open", "High", "Close"]].max(axis=1), x[["Open", "Low", "Close"]].min(axis=1)
    return x, np.cumsum(first) - 1


# ---------------------------------------------------------------- rules
def hold(buy: pd.Series, sell: pd.Series) -> pd.Series:
    """1 from a buy signal until the next sell signal, else 0."""
    out, on = np.zeros(len(buy)), False
    for i, (b, s) in enumerate(zip(buy.to_numpy(), sell.to_numpy())):
        on = not s if on else bool(b)
        out[i] = on
    return pd.Series(out, buy.index)


def rsi(c: pd.Series, n: int) -> pd.Series:
    d = c.diff()
    up, dn = (x.ewm(alpha=1 / n, adjust=False, min_periods=n).mean() for x in (d.clip(lower=0), -d.clip(upper=0)))
    return 100 * up / (up + dn).where(up + dn > 0)


def grid(c: pd.Series, step: float, slots: int = 5) -> pd.Series:
    """Buy one more slot on every fall of `step`, sell one on every rise of `step`."""
    ref, k, out = c.iloc[0], 0, []
    for p in c.to_numpy():
        while p <= ref * (1 - step) and k < slots:
            k, ref = k + 1, ref * (1 - step)
        while p >= ref * (1 + step):
            k, ref = max(0, k - 1), ref * (1 + step)
        out.append(k / slots)
    return pd.Series(out, c.index)


def signals(d: pd.DataFrame) -> dict[tuple[str, str], pd.Series]:
    """Share of the trading money each rule wants in 1579, known at the close of every bar."""
    c, h, lo = d["Close"], d["High"], d["Low"]
    ma = lambda n: c.rolling(n).mean()  # noqa: E731
    ema = lambda x, n: x.ewm(span=n, adjust=False).mean()  # noqa: E731
    s: dict[tuple[str, str], pd.Series] = {}
    dip, trend, both = (lambda name, x, kind=kind: s.__setitem__((kind, name), x) for kind in ("低吸高抛", "顺势", "趋势内低吸"))

    levels = {2: ((10, 50), (10, 70), (5, 70), (20, 70)), 3: ((10, 50), (20, 70)), 5: ((20, 50), (30, 60), (30, 70)),
              9: ((30, 50), (30, 70)), 14: ((30, 50), (30, 70), (40, 60))}
    for n, pairs in levels.items():
        r = rsi(c, n)
        for a, b in pairs:
            dip(f"RSI{n} <{a}买 >{b}卖", hold(r < a, r > b))
    for n, k in itertools.product((10, 20, 25), (1, 1.5, 2, 2.5)):
        m, sd = ma(n), c.rolling(n).std()
        dip(f"布林{n},{k} 下轨买 中轨卖", hold(c < m - k * sd, c > m))
        dip(f"布林{n},{k} 下轨买 上轨卖", hold(c < m - k * sd, c > m + k * sd))
    for n, xs in {5: (3, 5, 8), 10: (5, 8, 10), 25: (5, 10, 15)}.items():
        for x in xs:
            dip(f"乖離率{n} -{x}%买 0%卖", hold(c < ma(n) * (1 - x / 100), c > ma(n)))
    low9, high9 = lo.rolling(9).min(), h.rolling(9).max()
    k_ = (100 * (c - low9) / (high9 - low9).where(high9 > low9)).fillna(50).ewm(alpha=1 / 3, adjust=False).mean()
    d_ = k_.ewm(alpha=1 / 3, adjust=False).mean()
    j_ = 3 * k_ - 2 * d_
    dip("KDJ J<0买 J>100卖", hold(j_ < 0, j_ > 100))
    dip("KDJ K<20买 K>80卖", hold(k_ < 20, k_ > 80))
    dip("KDJ 低位金叉买 死叉卖", hold((k_ > d_) & (k_.shift(1) <= d_.shift(1)) & (k_ < 30), (k_ < d_) & (k_.shift(1) >= d_.shift(1))))
    down = (c < c.shift(1)).astype(int)
    streak = down.groupby((down == 0).cumsum()).cumsum()
    for k in (2, 3, 4):
        dip(f"连跌{k}根买 首个阳线卖", hold(streak >= k, c > c.shift(1)))
    ibs = ((c - lo) / (h - lo).where(h > lo)).fillna(0.5)
    for a, b in ((0.1, 0.5), (0.2, 0.8), (0.3, 0.7)):
        dip(f"收在当日区间{a:.0%}以下买 {b:.0%}以上卖", hold(ibs < a, ibs > b))
    top = c.rolling(20).max()
    for x in (5, 10, 15, 20):
        dip(f"距20高点跌{x}%买 回到高点卖", hold(c < top * (1 - x / 100), c >= top))
    for g in (2, 3, 5, 8, 10):
        s["网格", f"每格{g}% 共5格"] = grid(c, g / 100)

    for n in (5, 10, 20, 25, 50, 75, 100, 200):
        trend(f"站上{n}均线持有", (c > ma(n)).astype(float))
    for a, b in ((5, 20), (5, 25), (10, 30), (10, 50), (20, 60), (25, 75), (50, 200)):
        trend(f"均线{a}/{b}金叉持有", (ma(a) > ma(b)).astype(float))
    macd = ema(c, 12) - ema(c, 26)
    trend("MACD 金叉持有", (macd > ema(macd, 9)).astype(float))
    trend("MACD >0 持有", (macd > 0).astype(float))
    for a, b in ((10, 5), (20, 10), (55, 20)):
        trend(f"突破{a}高点买 跌破{b}低点卖", hold(c >= c.rolling(a).max(), c <= c.rolling(b).min()))
    for n in (10, 21, 63, 126, 252):
        trend(f"{n}动量>0持有", (c > c.shift(n)).astype(float))

    r2, r14, up = rsi(c, 2), rsi(c, 14), c > ma(200)
    both("200均线上 RSI2 <10买 >70卖", hold(up & (r2 < 10), r2 > 70))
    both("200均线上 RSI14 <40买 >60卖", hold(up & (r14 < 40), r14 > 60))
    both("100均线上 布林20,1.5 下轨买 中轨卖", hold((c > ma(100)) & (c < ma(20) - 1.5 * c.rolling(20).std()), c > ma(20)))
    both("200均线上 连跌3根买 首个阳线卖", hold(up & (streak >= 3), c > c.shift(1)))
    both("200均线上 收在20%以下买 80%以上卖", hold(up & (ibs < 0.2), ibs > 0.8))
    return s


def sell_first(d: pd.DataFrame) -> dict[str, pd.Series]:
    """1 while the core is held, 0 between selling it into strength and buying it back."""
    c, s = d["Close"], {}
    ma = lambda n: c.rolling(n).mean()  # noqa: E731
    away = lambda sell, back: 1 - hold(sell, back)  # noqa: E731
    for n, pairs in {2: ((90, 50), (95, 50), (80, 30)), 5: ((80, 50), (70, 40)), 9: ((70, 50), (80, 50)), 14: ((70, 50), (65, 50), (70, 40))}.items():
        r = rsi(c, n)
        for a, b in pairs:
            s[f"RSI{n} >{a}卖 <{b}买回"] = away(r > a, r < b)
    for n, k in itertools.product((10, 20, 25), (1, 1.5, 2, 2.5)):
        sd = c.rolling(n).std()
        s[f"布林{n},{k} 上轨卖 中轨买回"] = away(c > ma(n) + k * sd, c < ma(n))
        s[f"布林{n},{k} 上轨卖 下轨买回"] = away(c > ma(n) + k * sd, c < ma(n) - k * sd)
    for n, xs in {5: (3, 5, 8), 10: (5, 8, 10), 25: (5, 10, 15)}.items():
        for x in xs:
            s[f"乖離率{n} +{x}%卖 0%买回"] = away(c > ma(n) * (1 + x / 100), c < ma(n))
    up = (c > c.shift(1)).astype(int)
    streak = up.groupby((up == 0).cumsum()).cumsum()
    for k in (2, 3, 4):
        s[f"连涨{k}根卖 首个阴线买回"] = away(streak >= k, c < c.shift(1))
    return s


def timing(pos: np.ndarray, r: np.ndarray) -> np.ndarray:
    """t value of the covariance between each rule's position and the return that follows; exposure alone scores zero."""
    x = (pos - pos.mean(1, keepdims=True)) * (r - r.mean())
    return x.mean(1) / x.std(1) * len(r) ** 0.5


def luck(pos: np.ndarray, r: np.ndarray, n: int = 500) -> np.ndarray:
    """Best t value among all rules after shifting them together to a random date, n times."""
    rng, m = np.random.default_rng(0), len(r)
    return np.array([timing(np.roll(pos, rng.integers(m // 10, m - m // 10), axis=1), r).max() for _ in range(n)])


# ---------------------------------------------------------------- account and trades
def ledger(o, c, year, at_open, at_close=None, cost=COST, core=0.5, tax=TAX, apart=False, cap=1e6):
    """Account with `core` of the money in 1579 for good and the rest trading it.

    at_open[i] and at_close[i] are the share of the trading money that sits in 1579 after the open and the close of day i;
    an order is sent only when that share changes. Returns the account and the trading money on every morning after the
    orders at the open, the end value with everything sold and taxed, and the number of orders.
    """
    o, c, at_open = (np.asarray(x, float).tolist() for x in (o, c, at_open))
    at_close = at_open if at_close is None else np.asarray(at_close, float).tolist()
    b = cap * core / (o[0] * (1 + cost))
    core_avg = avg = o[0] * (1 + cost)  # `avg` belongs to the trades alone when they are kept apart
    q, cash, now, ytd, paid, orders, eq, mine = 0.0, cap * (1 - core), 0.0, 0.0, 0.0, 0, [], []
    for i in range(len(o)):
        if i and year[i] != year[i - 1]:
            ytd = paid = 0.0
        before, bought, spent, sold = q + (0.0 if apart else b), 0.0, 0.0, []
        for p, want in ((o[i], at_open[i]), (c[i], at_close[i])):
            if want != now:
                x = want * (cash + q * p) / p - q
                if x > 0:
                    x = min(x, max(0.0, cash) / (p * (1 + cost)))
                    bought, spent, cash = bought + x, spent + x * p * (1 + cost), cash - x * p * (1 + cost)
                else:
                    cash -= x * p * (1 - cost)
                    sold.append((-x, p * (1 - cost)))
                q, now, orders = q + x, want, orders + 1
            if len(eq) == i:
                mine.append(q * p + cash)
                eq.append(b * p + mine[-1])
        if before + bought > 0:
            avg = (before * avg + spent) / (before + bought)
        if sold:
            ytd += sum(x * (p - avg) for x, p in sold)
            due = tax * max(0.0, ytd) - paid
            paid, cash = paid + due, cash - due
    p = c[-1] * (1 - cost)
    gain = b * (p - (core_avg if apart else avg)) + q * (p - avg)
    return np.array(eq), np.array(mine), (b + q) * p + cash - (tax * max(0.0, ytd + gain) - paid), orders


def limit_trades(d: pd.DataFrame, x: float, side: int) -> pd.Series:
    """side=1: buy x below the open and sell at the close; side=-1: sell x above the open and buy back at the close.
    Return of every filled order before costs. Touching the limit counts as filled, which flatters the result."""
    lim = d["Open"] * (1 - side * x)
    fill = d["Low"] <= lim if side > 0 else d["High"] >= lim
    return (side * (d["Close"] / lim - 1))[fill]


GRID = np.array(list(itertools.product((3, 6, 12), (0.002, 0.004, 0.006, 0.01), (0.002, 0.003, 0.005, 0.01),
                                       (0.002, 0.003, 0.005, 0.01), (1, -1), (-1, 1))))


def scalp(x: np.ndarray, day: np.ndarray, combos: np.ndarray, cost: float) -> tuple[np.ndarray, np.ndarray]:
    """Daily result and number of trades of every row (bars looked back, trigger, target, stop, side, follow).

    side 1 buys first, -1 sells the core first; follow 1 trades with the move, -1 against it. A signal at the close of a bar is
    filled at the next open. If a bar reaches both the target and the stop, the stop counts.
    """
    look, trig, tp, sl, side, follow = combos.T
    look = look.astype(int)
    o, h, lo, c = x.T
    res, count = np.zeros((len(combos), day[-1] + 1)), np.zeros(len(combos))
    on, entry = np.zeros(len(combos), bool), np.ones(len(combos))
    for i in range(len(c)):
        last = i == len(c) - 1 or day[i + 1] != day[i]
        if on.any():
            up, dn = h[i] / entry - 1, lo[i] / entry - 1
            worst, best = np.where(side > 0, dn, -up), np.where(side > 0, up, -dn)
            r = np.where(worst <= -sl, np.minimum(-sl, side * (o[i] / entry - 1)),
                         np.where(best >= tp, tp, side * (c[i] / entry - 1) if last else np.nan))
            out = on & ~np.isnan(r)
            res[out, day[i]] += r[out] - cost
            count += out
            on &= ~out
        if not last:
            j = i - look
            ok = (j >= 0) & (day[j] == day[i])
            go = ~on & ok & (follow * side * (c[i] / c[j] - 1) >= trig)
            entry[go] = o[i + 1]
            on |= go
    return res, count


def shuffled(x: np.ndarray, day: np.ndarray, seed: int) -> np.ndarray:
    """The same bars in random order and with random signs inside each day: same volatility, nothing to predict."""
    rng, out = np.random.default_rng(seed), np.empty_like(x)
    for k in range(day[-1] + 1):
        ix = np.nonzero(day == k)[0]
        move = np.log(x[ix][:, 1:] / x[ix][:, :1])[rng.permutation(len(ix))]
        flip = rng.random(len(ix)) < 0.5
        move[flip] = -move[flip][:, [1, 0, 2]]
        start = np.log(x[ix[0], 0]) + np.r_[0, np.cumsum(move[:-1, 2])]
        out[ix] = np.exp(np.column_stack([start, start[:, None] + move]))
    return out


# ---------------------------------------------------------------- report
def tstat(x) -> str:
    return f"{x.mean() * 1e4:6.1f} ({x.mean() / x.std() * len(x) ** 0.5:5.2f})"


def part_split() -> str:
    out = ["【隔夜与日内】每天平均 bp（t 值）"]
    n = read("N225")
    for code in ("1579", "1570", "1458", "1321"):
        z = load_1579() if code == "1579" else read(code).query("Volume > 0")
        for a, b in (("2013-05-10", "2019-12-30"), ("2020-01-06", None)):
            night, day = (z["Open"] / z["Close"].shift(1) - 1).loc[a:b], (z["Close"] / z["Open"] - 1).loc[a:b]
            ok = (night.abs() < 0.3) & (day.abs() < 0.3)
            out.append(f"  {code} {a[:4]}～{(b or '今')[:4]}：隔夜 {tstat(night[ok])}  日内 {tstat(day[ok])}")
    night, day = 2 * (n["Open"] / n["Close"].shift(1) - 1), 2 * (n["Close"] / n["Open"] - 1)
    out.append(f"  日経平均×2 1996～2012：隔夜 {tstat(night.loc[:'2012'].dropna())}  日内 {tstat(day.loc[:'2012'].dropna())}（指数开盘价有滞后，仅供参考）")
    return "\n".join(out)


def part_limit() -> str:
    d, xs = load_1579(), (0.005, 0.01, 0.015, 0.02, 0.03)
    out = ["\n【日内挂单做T】开盘价 ±x 挂单、收盘平仓，零成本时每笔 bp（t 值）", "  " + " " * 24 + "".join(f"{x:>16.1%}" for x in xs)]
    for a, b in (("2013", None), ("2013", "2019"), ("2020", None)):
        for side, nm in ((1, "跌 x 买，收盘卖"), (-1, "涨 x 卖，收盘买回")):
            out.append(f"  {a}～{b or '今'} {nm}  " + "".join(f"{tstat(limit_trades(d.loc[a:b], x, side)):>16}" for x in xs))
    return "\n".join(out)


def _placebo(seeds) -> list[tuple[float, float]]:
    x, day = load_bars("5m")
    rows = []
    for s in seeds:
        r, n = scalp(shuffled(x.to_numpy(), day, s), day, GRID, 2 * TICK)
        rows.append(_score(r, n))
    return rows


def _score(r, n) -> tuple[float, float]:
    ok = n >= 20
    return float((r[ok].sum(1) > 0).mean()), float((r[ok].mean(1) / r[ok].std(1)).max() * 245 ** 0.5)


def part_scalp() -> str:
    x, day = load_bars("5m")
    out = [f"\n【剥头皮】5 分钟线 {day[-1] + 1} 天（{x.index[0]:%F}～{x.index[-1]:%F}），{len(GRID)} 种触发×止盈×止损×方向"]
    for k in (0, 1, 2, 3):
        r, n = scalp(x.to_numpy(), day, GRID, k * TICK)
        ok = n >= 20
        out.append(f"  往返成本 {k} 个呼値（{k * TICK * 1e4:.1f}bp）：盈利组合 {(r[ok].sum(1) > 0).mean():.0%}，每笔平均 {r[ok].sum() / n[ok].sum() * 1e4:+.1f}bp，"
                   f"每天 {n[ok].mean() / (day[-1] + 1):.1f} 笔，50 万円每年约 {r[ok].sum(1).mean() / (day[-1] + 1) * 245 * MONEY / 1e4:+.0f} 万円")
    return "\n".join(out)


def part_bars() -> str:
    out = ["\n【指标规则放到日内】下一根开盘成交，每边 1 个呼値，50 万円"]
    for itv, flat, nm in (("5m", True, "5 分钟线，当天平仓"), ("1h", True, "1 小时线，当天平仓"), ("1h", False, "1 小时线，可隔夜")):
        x, day = load_bars(itv)
        o, c, last = x["Open"].to_numpy(), x["Close"].to_numpy(), np.r_[day[1:] != day[:-1], True]
        pos = np.array([s.to_numpy() for s in signals(x).values()])[:, :-2]
        r = o[2:] / o[1:-1] - 1  # signal at the close of bar k, held from the open of k+1 to the open of k+2
        if flat:
            r, pos = np.where(last[1:-1], c[1:-1] / o[1:-1] - 1, r), np.where(last[:-2], 0.0, pos)
        turn = np.abs(np.diff(pos, axis=1, prepend=0)).sum(1)
        pos, turn = pos[turn >= 20], turn[turn >= 20]
        net, t, best = (pos * r).sum(1) - turn * TICK, timing(pos, r), luck(pos, r)
        yrs = (day[-1] + 1) / 245
        out.append(f"  {nm} {day[-1] + 1} 天：{len(pos)} 条规则，盈利 {(net > 0).mean():.0%}，中位每年 {np.median(net) / yrs * MONEY / 1e4:+.1f} 万円；"
                   f"择时 t 最好 {t.max():.2f}，随机日期的最好值中位 {np.median(best):.2f}（p={np.mean(best >= t.max()):.2f}）")
    return "\n".join(out)


def book(d, a, b=None, at_open=None, at_close=None, **k) -> bt.Result:
    w = d.loc[a:b]
    zero = np.zeros(len(w))
    e, _, fin, n = ledger(w["Open"], w["Close"], w.index.year, zero if at_open is None else at_open, at_close, **k)
    return bt.Result(pd.Series(e, w.index), fin, n, 0.0, pd.DataFrame())


def show(r: bt.Result) -> str:
    return f"{r.cagr():6.1%} {r.maxdd():7.1%} {r.sharpe():5.2f} {r.final_after_tax / 1e4:6.0f}"


def rule_books(d, a, b=None, **k) -> pd.DataFrame:
    """After-tax result of every rule, and of its average position bought on the first day and never traded."""
    w = d.loc[a:b]
    idle, full = book(d, a, b, **k).final_after_tax, book(d, a, b, core=1.0, **k).final_after_tax
    rows = []
    for (kind, name), s in signals(d).items():
        f = s.shift(1).loc[a:b].fillna(0).to_numpy()
        e, mine, fin, n = ledger(w["Open"], w["Close"], w.index.year, f, **k)
        r = bt.Result(pd.Series(e, w.index), fin, n, 0.0, pd.DataFrame())
        rows.append({"类": kind, "规则": name, "年化": r.cagr(), "回撤": r.maxdd(), "夏普": r.sharpe(), "期末": fin / 1e4, "平均仓位": f.mean(),
                     "笔/年": n / len(w) * 245, "同仓位不交易": (idle + f.mean() * (full - idle)) / 1e4, "做T资金最低剩": mine.min() / MONEY})
    return pd.DataFrame(rows)


def part_rules() -> str:
    d = load_1579()
    a = "2014-01-06"
    t, free, w = rule_books(d, a), rule_books(d, a, cost=0.0, apart=True), d.loc[a:]
    pos = np.array([s.shift(1).loc[a:].fillna(0).to_numpy()[:-1] for s in signals(d).values()])
    r = (w["Open"].shift(-1) / w["Open"] - 1).to_numpy()[:-1]
    ts, best, idle = timing(pos, r), luck(pos, r), book(d, a)
    q = lambda c: " / ".join(f"{v:.1%}" for v in t[c].quantile([0.1, 0.5, 0.9]))  # noqa: E731
    out = [f"\n【指标波段做T】日线 {a} 起，次日开盘成交，单边 {COST:.2%}，税后；{len(t)} 条规则",
           f"  年化 10%/50%/90% 分位 {q('年化')}；回撤中位 {t['回撤'].median():.1%}；期末中位 {t['期末'].median():.0f} 万円",
           f"  期末多于「另一半闲置」的 {(t['期末'] > idle.final_after_tax / 1e4).mean():.0%}；多于「同样平均仓位、不交易」的 {(t['期末'] > t['同仓位不交易']).mean():.0%}（零成本且分账户时 {(free['期末'] > free['同仓位不交易']).mean():.0%}）",
           f"  择时 t：最好 {ts.max():.2f}（{t.loc[ts.argmax(), '规则']}），t>2 有 {(ts > 2).sum()} 条；随机日期的最好值中位 {np.median(best):.2f}（p={np.mean(best >= ts.max()):.2f}）"]
    back = {n: s.shift(1).loc[a:].fillna(1).to_numpy() for n, s in sell_first(d).items()}
    alone = lambda f: ledger(w["Open"], w["Close"], w.index.year, f, core=0.0, cap=MONEY)[2] / 1e4  # noqa: E731
    keep, fin = alone(np.ones(len(w))), np.array([alone(f) for f in back.values()])
    tb = np.array([f[:-1] for f in back.values()])
    out.append(f"  先卖底仓、回落买回（{len(back)} 条，只看底仓那 50 万円）：一直拿着期末 {keep:.0f}，规则中位 {np.median(fin):.0f} 万円，胜过一直拿着的 {(fin > keep).mean():.0%}；"
               f"择时 t 最好 {timing(tb, r).max():.2f}（p={np.mean(luck(tb, r) >= timing(tb, r).max()):.2f}）")
    g = t.groupby("类", sort=False)[["年化", "回撤", "平均仓位", "笔/年", "期末", "同仓位不交易"]].mean()
    return "\n".join(out) + "\n" + g.assign(**{c: (g[c] * 100).round(1) for c in ("年化", "回撤", "平均仓位")}).round(1).to_string()


def part_bear() -> str:
    d, out = load_long(), ["\n【熊市】合成 2 倍日経，100 万円期末剩多少（税后万円）；「做T资金最低剩」是那 50 万円最惨时的比例"]
    for nm, a, b in (("2000-04～2003-04", "2000-04-03", "2003-04-28"), ("2007-07～2009-03", "2007-07-02", "2009-03-10")):
        t = rule_books(d, a, b)
        g = t.groupby("类", sort=False)[["期末", "做T资金最低剩"]].mean()
        out.append(f"  {nm}：另一半闲置 {book(d, a, b).final_after_tax / 1e4:.0f}，全买 1579 {book(d, a, b, core=1.0).final_after_tax / 1e4:.0f}；"
                   + "，".join(f"{k} {v['期末']:.0f}（最低剩 {v['做T资金最低剩']:.0%}）" for k, v in g.iterrows()))
    return "\n".join(out)


def part_night() -> str:
    d = load_1579()
    out = ["\n【隔夜T】每天收盘买、次日开盘卖，税后：年化 / 最大回撤 / 夏普 / 期末万円"]
    for a, b in (("2014-01-06", None), ("2014-01-06", "2019-12-30"), ("2020-01-06", None)):
        n = len(d.loc[a:b])
        go = lambda cost, apart: book(d, a, b, np.zeros(n), np.ones(n), cost=cost, apart=apart)  # noqa: E731
        idle, full = book(d, a, b), book(d, a, b, core=1.0)
        w = d.loc[a:b]
        night, day = (w["Open"].shift(-1) / w["Close"] - 1).iloc[:-1], (w["Open"].shift(-1) / w["Open"] - 1).iloc[:-1]
        beta = night.cov(day) / day.var()
        same = idle.final_after_tax + beta * (full.final_after_tax - idle.final_after_tax)
        lo, hi = 0.0, 0.002
        for _ in range(12):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if go(mid, True).final_after_tax > same else (lo, mid)
        res = night - beta * day
        out += [f"  {a}～{b or '今'}  另一半闲置 {show(idle)} ｜ 全买 1579 {show(full)}"]
        out += [f"    单边 {k * 1e4:.0f}bp：底仓在另一家券商 {show(go(k, True))} ｜ 同一账户 {show(go(k, False))}" for k in (0.0, 0.0001, 0.0002, 0.0005)]
        out += [f"    扣掉敞口（beta {beta:.2f}）后每晚 {tstat(res)}bp；单边成本高于 {lo * 1e4:.1f}bp（约 {lo / TICK:.1f} 个呼値）就不如同敞口一直拿着；最差一晚 {night.min():.1%}（{night.idxmin():%F} 收盘买入）"]
    c, o, h, lo = (load_long()[k] for k in ("Close", "Open", "High", "Low"))
    ibs, avg, nxt = ((c - lo) / (h - lo).where(h > lo)).fillna(0.5), c.rolling(200).mean(), o.shift(-1) / c - 1
    cuts = {"收在低位": ibs < 0.3, "中间": ibs.between(0.3, 0.7), "收在高位": ibs > 0.7, "当天跌": c < o, "当天涨": c > o, "200日线上": c > avg, "200日线下": c < avg}
    for a, b in (("1997-01-06", "2012-12-28"), ("2014-01-06", "2019-12-30"), ("2020-01-06", None)):  # before 2013: index opens, only a rough guide
        out.append(f"  按收盘时状态筛选 {a[:4]}～{(b or '今')[:4]}，每晚 bp（t 值）：" + "，".join(f"{k} {tstat(nxt[m].loc[a:b].dropna()).strip()}" for k, m in cuts.items()))
    return "\n".join(out)


def part_other() -> str:
    d, m = load_long(), bt.load_market()
    end = f"{END:%F}"
    out = ["\n【另一半的其他用法】税后：年化 / 最大回撤 / 夏普 / 期末万円"]
    for a in ("2014-01-06", "2002-03-01"):
        t = rule_books(d, a)
        out += [f"  {a} 起", f"    半仓 1579，另一半闲置       {show(book(d, a))}", f"    全买 1579                 {show(book(d, a, core=1.0))}",
                f"    半仓 1579 + 指标做T（中位）  {t['年化'].median():6.1%} {t['回撤'].median():7.1%} {t['夏普'].median():5.2f} {t['期末'].median():6.0f}"]
        out += [f"    {nm} {show(bt.run(m, p, a, end))}" for nm, p in (("方案A 现行                ", bt.Params()), ("方案A 两种信号各半          ", bt.Params(blend=((252,),))))]
    return "\n".join(out)


PARTS = (part_split, part_limit, part_scalp, part_bars, part_rules, part_night, part_bear, part_other)

if __name__ == "__main__":
    with ProcessPoolExecutor(4) as ex:
        jobs = [ex.submit(p) for p in PARTS]
        fake = [ex.submit(_placebo, range(k, 60, 6)) for k in range(6)]
        for p, j in zip(PARTS, jobs):
            print(j.result())
            if p is part_scalp:
                z = np.array([row for f in fake for row in f.result()])
                xb, dd = load_bars("5m")
                real = _score(*scalp(xb.to_numpy(), dd, GRID, 2 * TICK))
                print(f"  2 个呼値时：真实行情盈利组合 {real[0]:.0%}、最好夏普 {real[1]:.1f}；打乱顺序的随机行情（60 次）盈利组合平均 {z[:, 0].mean():.0%}、最好夏普中位 {np.median(z[:, 1]):.1f}")
