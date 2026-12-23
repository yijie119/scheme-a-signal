import json
import sys
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import notify  # noqa: E402
import schedule_gate as gate  # noqa: E402
import update_signal as u  # noqa: E402

ASOF = date(2026, 12, 15)
T = pd.Timestamp


def jst(s):
    return datetime.fromisoformat(s).replace(tzinfo=u.JST)


@pytest.fixture
def raw(tmp_path):
    """Synthetic but complete price files up to 2026-12-31."""
    rng = np.random.default_rng(1)
    tse = pd.DatetimeIndex(u.tse_days_between(date(2024, 6, 3), date(2026, 12, 30)))
    wk = pd.bdate_range("2024-06-03", "2026-12-31")
    us = pd.DatetimeIndex([d for d in wk if u.last_nyse_day(d.date()) == d.date()])
    frames = {}
    for name, idx, p0 in [("N225", tse, 40000), ("NDX", us, 20000), ("GCF", us, 2500), ("USDJPY", wk, 150),
                          ("1579", tse, 300), ("1458", tse, 30000), ("1321", tse, 400), ("1545", tse, 150), ("314A", tse, 200)]:
        frames[name] = pd.DataFrame({"Close": p0 * np.exp(np.cumsum(rng.normal(5e-4, 0.008, len(idx))))}, index=idx)
    frames["1579"]["Close"] = 300 * (1 + 2 * frames["N225"]["Close"].pct_change().fillna(0)).cumprod()

    def build(asof=ASOF, now=None, edit=None):
        fr = {k: v.copy() for k, v in frames.items()}
        if edit:
            edit(fr)
        for k, v in fr.items():
            v.rename_axis("Date").to_csv(tmp_path / f"{k}.csv")
        return u.build_payload(asof, tmp_path, now or jst(f"{asof}T07:00"))

    build.frames = frames
    return build


def test_complete_data_is_clean(raw):
    p = raw()
    assert p["warnings"] == [] and p["presets"]["A_1579"]["blockers"] == []
    assert p["calendar"]["today_td_num"] == 11 and p["presets"]["A_1579"]["is_rebal_today"]
    assert p["presets"]["A_1579"]["tranche_b"]["signal_date"] == "2026-12-14"
    assert not p["presets"]["C_1321"]["is_rebal_today"]
    json.dumps(p, allow_nan=False)


def test_missing_rows_do_not_move_the_day_count(raw):
    """2026-12-23: Yahoo had no rows for 12-21 and 12-22; the count said 15 instead of 17."""
    def edit(fr):
        for c in ("1579", "1545"):
            fr[c].drop([T("2026-12-21"), T("2026-12-22")], inplace=True)
    p = raw(date(2026, 12, 23), edit=edit)
    assert p["calendar"]["today_td_num"] == 17 and p["last_tokyo_date"] == "2026-12-22"
    assert any("12-21、12-22" in w for w in p["warnings"])
    assert p["presets"]["A_1579"]["blockers"] == []  # neither day is a signal day


@pytest.mark.parametrize("how", ["row", "nan"])
def test_missing_signal_day_blocks(raw, how):
    def edit(fr):
        if how == "row":
            fr["1579"].drop(T("2026-12-14"), inplace=True)
        else:
            fr["1579"].loc[T("2026-12-14"), "Close"] = np.nan
    p = raw(edit=edit)
    assert p["presets"]["A_1579"]["tranche_b"]["signal_date"] == "2026-12-14"
    assert p["presets"]["A_1579"]["is_rebal_today"] and p["presets"]["A_1579"]["blockers"]
    assert p["presets"]["A_1458"]["blockers"] == []
    assert "不要下单" in notify.build_message(p, None)


def test_nan_us_close_keeps_the_return(raw):
    """A null close used to erase two daily returns from the synthetic series."""
    day = T("2026-10-14")
    a = raw()["presets"]["A_1579"]["tranche_a"]["metrics"]["1545"]

    def edit(fr):
        fr["NDX"].loc[day, "Close"] = np.nan
    b = raw(edit=edit)
    assert b["presets"]["A_1579"]["tranche_a"]["metrics"]["1545"]["r63"] == pytest.approx(a["r63"], abs=1e-5)


def test_unfinished_us_session_is_not_a_close(raw):
    p = raw(now=jst("2026-12-15T00:38"))
    assert p["last_us_date"] == "2026-12-11"
    assert any("NDX" in b for b in p["presets"]["A_1579"]["blockers"])
    assert raw(now=jst("2026-12-15T06:10"))["last_us_date"] == "2026-12-14"


def test_no_lookahead(raw):
    def edit(fr):
        for f in fr.values():
            f.loc[f.index >= T(ASOF), "Close"] *= 1.2
    a, b = raw(), raw(edit=edit)
    for k in a["presets"]:
        assert a["presets"][k]["target_weights"] == b["presets"][k]["target_weights"]


def test_blend_starts_on_its_date_and_only_for_scheme_a(raw):
    def later(fr):  # extend every file into January
        for k, f in fr.items():
            last = f.iloc[-1]
            for d in ("2027-01-04", "2027-01-05"):
                f.loc[T(d)] = last
    before, after = raw(date(2026, 12, 30), edit=later), raw(date(2027, 1, 4), edit=later)
    assert before["presets"]["A_1579"]["signal_rule"] == "3/6/12" and before["presets"]["A_1579"]["tranche_a"]["parts"] is None
    for k in ("A_1579", "A_1458"):
        p = after["presets"][k]
        assert p["signal_rule"] == "blend" and p["is_rebal_today"] and p["tranche_a"]["signal_date"] == "2026-12-30"
        for a in p["assets"]:
            want = sum(q["weights"][a] for tr in ("tranche_a", "tranche_b") for q in p[tr]["parts"]) / 4
            assert p["target_weights"][a] == pytest.approx(want, abs=3e-6)
    assert after["presets"]["C_1321"]["signal_rule"] == "3/6/12" and after["presets"]["C_1321"]["tranche_a"]["parts"] is None


def test_repair_uses_hourly_but_rejects_jumps():
    days = pd.DatetimeIndex(["2026-12-17", "2026-12-18", "2026-12-21", "2026-12-22"])
    s = pd.Series([600.0, 608.0], index=days[:2])
    s2, fixed, miss = u.repair_missing("1579", s.copy(), days, lambda c: pd.Series([615.0, 6.2], index=days[2:]))
    assert s2.loc[days[2]] == 615 and fixed == [days[2]] and miss == [days[3]]


def test_missing_us_day_is_reported(raw):
    """2026-12-23: Yahoo returned a null NDX close for 12-22 and nothing was said."""
    def edit(fr):
        fr["NDX"].loc[T("2026-12-22"), "Close"] = np.nan
    p = raw(date(2026, 12, 23), edit=edit)
    assert any("NDX" in w and "12-22" in w for w in p["warnings"]) and p["presets"]["A_1579"]["blockers"] == []


def test_us_hourly_close_needs_the_final_hour():
    def day(d, hours):
        return pd.Series(range(len(hours)), index=pd.DatetimeIndex([f"{d} {h}:30" for h in hours]).tz_localize("America/New_York"))
    s = u.last_us_bar(pd.concat([day("2026-12-22", [9, 14, 15]), day("2026-12-23", [9, 14]), day("2026-12-24", [9, 12]), day("2026-12-28", [14, 15, 19])]))
    assert {str(k.date()): v for k, v in s.items()} == {"2026-12-22": 2, "2026-12-24": 1, "2026-12-28": 1}


def test_schedule_and_calendars():
    ev = {e["date"]: e for e in u.rebalance_schedule(date(2026, 12, 23))}
    assert ev["2027-01-04"]["signal_date"] == "2026-12-30"
    assert ev["2027-01-19"] == {"date": "2027-01-19", "tranche": "B", "signal_date": "2027-01-18"}
    assert u.last_nyse_day(date(2026, 11, 26)) == date(2026, 11, 25)
    assert u.last_nyse_day(date(2026, 7, 3)) == date(2026, 7, 2)
    assert u.last_nyse_day(date(2026, 4, 3)) == date(2026, 4, 2)  # Good Friday


def test_gate():
    run, wait = gate.decide(jst("2027-01-04T01:30"))
    assert run and abs(wait - 282 * 60) < 60
    assert gate.decide(jst("2026-12-24T02:00")) == (False, 0)
    assert gate.decide(jst("2026-12-24T07:00")) == (True, 0)
    assert gate.decide(jst("2026-12-31T08:00")) == (False, 0)


def test_notify(raw):
    rebal = raw()
    assert "切片B 调仓日" in notify.build_message(rebal, None)
    assert notify.build_message(rebal, rebal) is None
    quiet = raw(date(2026, 12, 16))
    assert notify.build_message(quiet, rebal) is None
    warned = raw(date(2026, 12, 17), edit=lambda fr: fr["1545"].drop(T("2026-12-16"), inplace=True))
    msg = notify.build_message(warned, quiet)
    assert "调仓日】" not in msg and "不是调仓日" in msg
