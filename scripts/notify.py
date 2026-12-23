"""Send one webhook message per event: rebalance day, blocked signal, or a new data warning."""
from __future__ import annotations

import argparse
import json
import os
import urllib.request
from pathlib import Path


def _tranche(sig: dict) -> str:
    return "切片A" if sig["calendar"]["is_tranche_a_day"] else "切片B"


def build_message(cur: dict, prev: dict | None, pages_url: str = "") -> str | None:
    """Text to send, or None when nothing new happened since the previously published signal."""
    p = cur["presets"]["A_1579"]
    rebal, blockers, warns = p["is_rebal_today"], p.get("blockers", []), cur["warnings"]
    if not (rebal or blockers or warns):
        return None

    def key(s):
        q = s["presets"]["A_1579"]
        return (q["is_rebal_today"] and s["asof_date"], q["target_weights"], q.get("blockers", []), s["warnings"])

    if prev is not None and key(prev) == key(cur):
        return None

    if rebal and blockers:
        lines = [f"【方案A {_tranche(cur)} 调仓日】{cur['asof_date']}", "⛔ 信号数据不完整，请先不要下单"]
    elif rebal:
        w = ", ".join(f"{k}:{v * 100:.1f}%" for k, v in p["target_weights"].items())
        lines = [f"【方案A {_tranche(cur)} 调仓日】{cur['asof_date']}", f"目标仓位: {w}, 现金:{p['target_cash'] * 100:.1f}%"]
    else:
        lines = [f"【方案A 数据提醒】{cur['asof_date']}（今天不是调仓日，无需下单）"]
    lines += [f"⛔ {b}" for b in blockers] + [f"⚠️ {w}" for w in warns]
    if pages_url:
        lines.append(f"打开手机计算器: {pages_url}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--current", required=True)
    ap.add_argument("--previous")
    a = ap.parse_args()
    cur = json.loads(Path(a.current).read_text(encoding="utf-8"))
    prev = None
    if a.previous and Path(a.previous).exists() and Path(a.previous).stat().st_size:
        prev = json.loads(Path(a.previous).read_text(encoding="utf-8"))
    msg = build_message(cur, prev, os.environ.get("PAGES_URL", ""))
    hook = os.environ.get("NOTIFY_WEBHOOK", "")
    if msg is None:
        print("Nothing new to notify.")
    elif not hook:
        print("::warning::NOTIFY_WEBHOOK 未设置，下面这条提醒没有发出去：" + msg.replace("\n", " / "))
    else:
        body = json.dumps({"content": msg, "text": msg, "msgtype": "text", "title": "方案A 提醒"}).encode()
        req = urllib.request.Request(hook, data=body, headers={"Content-Type": "application/json", "User-Agent": "scheme-a-signal"})
        urllib.request.urlopen(req, timeout=15)
        print("Notification sent.")


if __name__ == "__main__":
    main()
