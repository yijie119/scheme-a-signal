#!/usr/bin/env python3
"""
按版本生成 A4 高清「算法逻辑与实盘操作全流程图」PNG（1654 x 2339 px，200 DPI 竖版），每个版本一张：
docs/scheme_a_logic_flowchart_a4_<版本键>.png，版本键与 signal_latest.json 的 presets、手机页下拉框一致。

规则参数取自 research/backtest.py 的 Params（测试保证它与线上脚本、docs/logic.js 相同），
右侧算例取自 docs/signal_latest.json，建仓清单由 docs/logic.js 计算；
所以模型或信号变化后重新运行即可同步，GitHub Actions 每次部署前都会运行一次。

运行：python scripts/generate_flowchart_a4.py
（需要 Chrome/Chromium、Node、Noto Sans CJK 字体和 Pillow）
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "research")]

from backtest import Params  # noqa: E402
from update_signal import BLEND_FROM  # noqa: E402

DOCS_DIR = ROOT / "docs"
SIGNAL_JSON = DOCS_DIR / "signal_latest.json"
LIMIT_PCT = 0.01  # 手机页默认的买单指値幅度

FULL_START, RECENT_START, METRICS_END = "2002-03-01", "2014-01-06", "2026-12-23"
_A = Params()
_A_BLEND = replace(_A, blend=((252,),))

# market：research/backtest.py 的 load_market 参数（日股 ETF、倍数、信託報酬）。
# rules 的键就是信号文件里的 signal_rule。体检卡数字由 tests/test_flowchart.py 用回测引擎逐项核对：
# (年化%, 最大回撤%, 夏普, 100万期末(万))，full 自 2002-03，recent 自 2014-01；positive_years 共 25 个自然年。
SCHEMES = {
    "A_1579": {
        "name": "方案 A · 标准版",
        "market": ("1579", 2.0, 0.0099),
        "example_cash": 1_000_000,
        "rules": {
            "3/6/12": {"params": _A, "full": (10.27, -33.1, 0.63, 1131.1), "recent": (13.84, -31.8, 0.78, 536.0),
                       "positive_years": 17, "worst": "2016-11", "trades": 18.5},
            "blend": {"params": _A_BLEND, "full": (11.22, -30.9, 0.68, 1399.0), "recent": (14.29, -28.8, 0.81, 564.6),
                      "positive_years": 19, "worst": "2016-08", "trades": 21.4},
        },
    },
    "A_1458": {
        "name": "方案 A · 300万+版",
        "market": ("1458", 2.0, 0.0088),
        "example_cash": 3_000_000,
        "rules": {
            "3/6/12": {"params": _A, "full": (10.18, -32.3, 0.62, 1108.0), "recent": (13.58, -30.7, 0.77, 520.9),
                       "positive_years": 17, "worst": "2009-10", "trades": 18.8},
            "blend": {"params": _A_BLEND, "full": (11.08, -28.8, 0.68, 1356.5), "recent": (13.81, -27.9, 0.78, 534.4),
                      "positive_years": 18, "worst": "2016-08", "trades": 21.7},
        },
    },
    "C_1321": {
        "name": "方案 C · NISA零杠杆",
        "market": ("1321", 1.0, 0.0012),
        "example_cash": 1_000_000,
        "rules": {
            "3/6/12": {"params": replace(_A, tranche_days=(1,), cap_jp=1.0, tax=0.0),
                       "full": (10.39, -25.2, 0.72, 1162.7), "recent": (13.63, -21.7, 0.89, 523.4),
                       "positive_years": 19, "worst": "2009-07", "trades": 10.1},
        },
    },
}
# 换调仓日时全期年化的范围（%），同样由测试核对。single：每月只选一天，试第 1～18 交易日；
# dual：双切片，试 (1,11)～(8,18) 共 8 组。方案 A 的两个版本共用 1579 版的结果。
DAY_LUCK = {
    ("A", "3/6/12"): {"single": (7.6, 12.2), "dual": (9.1, 10.7)},
    ("A", "blend"): {"single": (8.7, 11.8), "dual": (10.0, 11.2)},
    ("C", "3/6/12"): {"single": (8.1, 12.2)},
}

ARROW = (
    '<div class="arrow-down"><svg width="16" height="11"><path d="M8 0 L8 8 M4 5 L8 9 L12 5" '
    'stroke="#1d4ed8" stroke-width="1.6" fill="none"/></svg></div>'
)

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body {
    width: 827px;
    height: 1170px;
    overflow: hidden;
    background: #f8fafc;
    font-family: "Noto Sans CJK SC", "Microsoft YaHei", "PingFang SC", -apple-system, sans-serif;
    color: #0f172a;
    -webkit-font-smoothing: antialiased;
  }
  /* 高度由文末脚本按 A4 比例定死；内容变长时整页等比例缩小，不会被裁掉 */
  .page {
    width: 827px;
    padding: 11px 16px 10px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    gap: 8px;
    background: #f8fafc;
  }

  /* HEADER BANNER */
  .banner {
    background: linear-gradient(135deg, #0f172a 0%, #172554 55%, #1d4ed8 100%);
    color: #fff;
    border-radius: 10px;
    padding: 10px 14px 9px;
    box-shadow: 0 4px 12px rgba(15,23,42,0.14);
  }
  .banner-top {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    margin-bottom: 7px;
  }
  .banner h1 {
    font-size: 20px;
    font-weight: 900;
    letter-spacing: 0.4px;
    line-height: 1.2;
  }
  .banner .sub {
    font-size: 9px;
    color: #cbd5e1;
    margin-top: 2.5px;
  }
  .banner-badge {
    background: rgba(255,255,255,0.12);
    border: 1px solid rgba(255,255,255,0.24);
    border-radius: 7px;
    padding: 4px 9px;
    text-align: right;
    font-size: 8.5px;
    line-height: 1.35;
    flex-shrink: 0;
  }
  .banner-badge strong { font-size: 9.2px; color: #fff; display: block; }
  .banner-chips {
    display: grid;
    grid-template-columns: 1.18fr 1.24fr 1.12fr 1.06fr;
    gap: 5px;
  }
  .bchip {
    background: rgba(255,255,255,0.11);
    border: 1px solid rgba(255,255,255,0.18);
    border-radius: 6px;
    padding: 3px 6px;
    font-size: 7.75px;
    color: #e2e8f0;
    white-space: nowrap;
  }
  .bchip b { color: #fff; }

  /* SECTION HEADERS */
  .sec-hd {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 5px;
  }
  .sec-hd-l {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .sec-num {
    width: 17px;
    height: 17px;
    border-radius: 50%;
    background: #1d4ed8;
    color: #fff;
    font-size: 10px;
    font-weight: 900;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }
  .sec-num.red { background: #dc2626; }
  .sec-num.purple { background: #6d28d9; }
  .sec-title { font-size: 11.8px; font-weight: 900; color: #0f172a; }
  .sec-note { font-size: 8px; color: #64748b; }

  /* SECTION 1: 4 STEP CARDS */
  .step-grid {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 7px;
  }
  .scard {
    background: #fff;
    border-radius: 8px;
    padding: 7px 8px;
    border: 1px solid #cbd5e1;
    border-top-width: 3px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }
  .scard.blue { border-top-color: #2563eb; background: #f8fbff; }
  .scard.green { border-top-color: #059669; background: #f5fdf9; }
  .scard.amber { border-top-color: #d97706; background: #fffcf3; }
  .scard.purple { border-top-color: #7c3aed; background: #faf7ff; }
  .stag {
    display: inline-block;
    font-size: 7.4px;
    font-weight: 800;
    color: #fff;
    padding: 1.5px 5px;
    border-radius: 4px;
    margin-right: 4px;
  }
  .scard.blue .stag { background: #2563eb; }
  .scard.green .stag { background: #059669; }
  .scard.amber .stag { background: #d97706; }
  .scard.purple .stag { background: #7c3aed; }
  .stitle { font-size: 9.2px; font-weight: 800; color: #0f172a; }
  .sbody { font-size: 7.7px; color: #334155; line-height: 1.42; margin-top: 4px; }
  .sbody b { color: #0f172a; }
  .sprune {
    margin-top: 5px;
    padding-top: 4px;
    border-top: 1px dashed #cbd5e1;
    font-size: 7.3px;
    color: #b91c1c;
    line-height: 1.35;
  }

  /* SECTION 2: MAIN FLOWCHART + DARK SIDEBAR */
  .s2-wrap {
    display: grid;
    grid-template-columns: 1fr 242px;
    gap: 8px;
    align-items: stretch;
  }
  .flow-col {
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    gap: 0;
  }
  .arrow-down {
    height: 9px;
    display: flex;
    justify-content: center;
    align-items: center;
  }
  .fbox {
    background: #fff;
    border: 1.2px solid #cbd5e1;
    border-radius: 8px;
    padding: 5.5px 8.5px;
  }
  .fbox.navy { border-color: #94a3b8; background: #f8fafc; }
  .fbox.blue { border-color: #93c5fd; background: #f0f7ff; }
  .fbox.teal { border-color: #5eead4; background: #f0fdfa; }
  .fbox.amber { border-color: #fcd34d; background: #fffbeb; }
  .fbox.purple { border-color: #c4b5fd; background: #f5f3ff; }
  .fbox.rose { border-color: #fda4af; background: #fff1f2; }

  .fbox-hd {
    display: flex;
    align-items: center;
    gap: 6px;
    margin-bottom: 4px;
  }
  .fpill {
    background: #1e293b;
    color: #fff;
    font-size: 7.8px;
    font-weight: 800;
    padding: 1.5px 6px;
    border-radius: 4px;
    flex-shrink: 0;
  }
  .fpill.blue { background: #1d4ed8; }
  .fpill.teal { background: #0f766e; }
  .fpill.amber { background: #b45309; }
  .fpill.purple { background: #6d28d9; }
  .fpill.rose { background: #be123c; }
  .fsub { font-size: 7.9px; color: #334155; font-weight: 600; }
  .fsub b { color: #0f172a; }

  .asset-chips {
    display: flex;
    gap: 4px;
    flex-wrap: nowrap;
  }
  .achip {
    flex: 1;
    font-size: 7.3px;
    font-weight: 700;
    padding: 2.5px 4px;
    border-radius: 4px;
    text-align: center;
    border: 1px solid #cbd5e1;
    background: #fff;
    color: #1e293b;
    white-space: nowrap;
  }
  .achip.c1 { border-color: #fca5a5; background: #fef2f2; color: #991b1b; }
  .achip.c2 { border-color: #6ee7b7; background: #ecfdf5; color: #065f46; }
  .achip.c3 { border-color: #fcd34d; background: #fffbeb; color: #92400e; }

  .formula-row {
    display: grid;
    grid-template-columns: 1.1fr 1.05fr 1fr;
    gap: 5px;
  }
  .fcard {
    background: #fff;
    border: 1px solid #bfdbfe;
    border-radius: 5px;
    padding: 4px 6px;
    font-size: 7.4px;
    line-height: 1.35;
  }
  .fcard strong { color: #1e3a8a; display: block; font-size: 7.8px; }
  .fcard.hi { background: #eff6ff; border-color: #3b82f6; }

  /* Step 3 branching */
  .s3-grid {
    display: grid;
    grid-template-columns: 102px 66px 1fr;
    gap: 6px;
    align-items: center;
  }
  .rank-box {
    background: #fff;
    border: 1px solid #99f6e4;
    border-radius: 6px;
    padding: 5px 6px;
    font-size: 7.4px;
    line-height: 1.38;
  }
  .rank-box strong { color: #0f766e; display: block; margin-bottom: 2px; font-size: 7.8px; }
  .diamond-wrap {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
  }
  .diamond {
    width: 62px;
    height: 48px;
    background: #fef3c7;
    border: 1.5px solid #d97706;
    clip-path: polygon(50% 0%, 100% 50%, 50% 100%, 0% 50%);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 7px;
    font-weight: 800;
    color: #92400e;
    line-height: 1.15;
    padding: 6px;
  }
  .branches {
    display: flex;
    flex-direction: column;
    gap: 3.5px;
  }
  .br {
    border-radius: 5px;
    padding: 3.5px 6px;
    font-size: 7.4px;
    display: flex;
    align-items: center;
    gap: 5px;
    border: 1px solid;
  }
  .br.g { background: #ecfdf5; border-color: #34d399; color: #065f46; }
  .br.y { background: #fffbeb; border-color: #fbbf24; color: #92400e; }
  .br.r { background: #fef2f2; border-color: #f87171; color: #991b1b; }
  .br-tag {
    font-weight: 900;
    padding: 1px 4px;
    border-radius: 3px;
    color: #fff;
    font-size: 7.2px;
    flex-shrink: 0;
  }
  .br.g .br-tag { background: #059669; }
  .br.y .br-tag { background: #d97706; }
  .br.r .br-tag { background: #dc2626; }

  /* Step 4 dual slice */
  .dual-row {
    display: grid;
    grid-template-columns: 1fr 14px 1fr 14px 1.15fr;
    align-items: center;
    gap: 3px;
  }
  .dcard {
    background: #fff;
    border: 1px solid #fcd34d;
    border-radius: 5px;
    padding: 4px 6px;
    font-size: 7.4px;
    line-height: 1.35;
  }
  .dcard strong { color: #92400e; font-size: 7.8px; display: block; }
  .dcard.res { background: #fef3c7; border-color: #d97706; }
  .fbox.rose .dcard { border-color: #fda4af; }
  .fbox.rose .dcard strong { color: #9f1239; }
  .fbox.rose .dcard.res { background: #ffe4e6; border-color: #e11d48; }
  .fbox.rose .dop { color: #be123c; }
  .dop { text-align: center; font-weight: 900; font-size: 11px; color: #b45309; }

  /* Step 5 gateway */
  .s5-grid {
    display: grid;
    grid-template-columns: 118px 1fr;
    gap: 7px;
    align-items: center;
  }
  .gate-l {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .gate-q {
    background: #ede9fe;
    border: 1.3px solid #7c3aed;
    border-radius: 6px;
    padding: 5px 6px;
    text-align: center;
    font-size: 7.4px;
    font-weight: 800;
    color: #4c1d95;
    line-height: 1.3;
  }
  .gate-no {
    background: #f1f5f9;
    border: 1px dashed #94a3b8;
    border-radius: 5px;
    padding: 3.5px 5px;
    text-align: center;
    font-size: 7.1px;
    color: #475569;
  }
  .rules-r {
    display: flex;
    flex-direction: column;
    gap: 3.5px;
  }
  .rline {
    background: #fff;
    border: 1px solid #ddd6fe;
    border-radius: 5px;
    padding: 3.2px 6px;
    font-size: 7.35px;
    color: #1e293b;
    display: flex;
    align-items: center;
    gap: 5px;
  }
  .rbadge {
    font-size: 7px;
    font-weight: 800;
    color: #fff;
    padding: 1px 4.5px;
    border-radius: 3px;
    flex-shrink: 0;
  }
  .rbadge.r1 { background: #dc2626; }
  .rbadge.r2 { background: #2563eb; }
  .rbadge.r3 { background: #059669; }

  /* Step 6 execution engine */
  .s6-body {
    font-size: 7.5px;
    color: #1e293b;
    line-height: 1.45;
  }
  .s6-body b { color: #0f172a; }

  /* RIGHT DARK SIDEBAR: WORKED EXAMPLE */
  .example-panel {
    background: linear-gradient(180deg, #0f172a 0%, #172554 100%);
    color: #e2e8f0;
    border-radius: 9px;
    padding: 9px 10px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    box-shadow: 0 4px 12px rgba(15,23,42,0.16);
  }
  .ex-pill {
    display: inline-block;
    background: #1d4ed8;
    color: #fff;
    font-size: 7.4px;
    font-weight: 800;
    padding: 2px 7px;
    border-radius: 99px;
    margin-bottom: 4px;
  }
  .ex-title { font-size: 11px; font-weight: 900; color: #fff; }
  .ex-sub { font-size: 7.4px; color: #94a3b8; margin-top: 2px; margin-bottom: 6px; }
  .ex-card {
    background: rgba(255,255,255,0.06);
    border: 1px solid rgba(148,163,184,0.22);
    border-radius: 6px;
    padding: 6px 7px;
    margin-bottom: 5.5px;
  }
  .ex-card:last-child { margin-bottom: 0; }
  .ex-card.green { background: rgba(16,185,129,0.12); border-color: rgba(52,211,153,0.45); }
  .ex-chd { font-size: 8px; font-weight: 800; color: #93c5fd; margin-bottom: 4px; }
  .ex-card.green .ex-chd { color: #6ee7b7; }
  .ex-tbl {
    width: 100%;
    border-collapse: collapse;
    font-size: 7.2px;
    font-variant-numeric: tabular-nums;
  }
  .ex-tbl th {
    color: #94a3b8;
    font-weight: 600;
    text-align: right;
    padding-bottom: 2px;
    border-bottom: 1px solid rgba(148,163,184,0.2);
  }
  .ex-tbl th:first-child, .ex-tbl td:first-child { text-align: left; }
  .ex-tbl td { padding: 2px 0; text-align: right; color: #f1f5f9; }
  .ex-tbl .ok { color: #34d399; font-weight: 800; }
  .ex-tbl .no { color: #f87171; font-weight: 800; }
  .ex-res {
    margin-top: 4px;
    padding-top: 3.5px;
    border-top: 1px dashed rgba(148,163,184,0.25);
    font-size: 7.4px;
    color: #fde68a;
    font-weight: 700;
  }
  .ex-list {
    font-size: 7.4px;
    line-height: 1.48;
    font-variant-numeric: tabular-nums;
  }
  .ex-list b { color: #fff; }
  .ex-card.warn { background: rgba(245,158,11,0.16); border-color: rgba(251,191,36,0.6); }
  .ex-card.warn .ex-chd { color: #fcd34d; }
  .ex-next {
    margin-top: 4px;
    padding-top: 4px;
    border-top: 1px solid rgba(52,211,153,0.3);
    font-size: 7.3px;
    color: #a7f3d0;
    font-weight: 700;
  }

  /* SECTION 3: 5-STEP PHONE WORKFLOW + 3-TIER PRIVACY */
  .wf-grid {
    display: grid;
    grid-template-columns: repeat(5, 1fr);
    gap: 6px;
    margin-bottom: 6px;
  }
  .wfcard {
    background: #fff;
    border: 1px solid #cbd5e1;
    border-radius: 7px;
    padding: 6px 7px;
    font-size: 7.4px;
    line-height: 1.38;
  }
  .wf-time {
    display: inline-block;
    font-size: 7.2px;
    font-weight: 800;
    color: #fff;
    padding: 1px 5px;
    border-radius: 3px;
    margin-bottom: 3px;
  }
  .wfcard.t1 { border-top: 2.5px solid #2563eb; } .wfcard.t1 .wf-time { background: #2563eb; }
  .wfcard.t2 { border-top: 2.5px solid #0284c7; } .wfcard.t2 .wf-time { background: #0284c7; }
  .wfcard.t3 { border-top: 2.5px solid #7c3aed; } .wfcard.t3 .wf-time { background: #7c3aed; }
  .wfcard.t4 { border-top: 2.5px solid #059669; } .wfcard.t4 .wf-time { background: #059669; }
  .wfcard.t5 { border-top: 2.5px solid #d97706; } .wfcard.t5 .wf-time { background: #d97706; }
  .wfcard strong { display: block; font-size: 8.3px; color: #0f172a; margin-bottom: 2px; }

  .arch-box {
    background: #fff;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 6px 9px;
  }
  .arch-hd { font-size: 8.4px; font-weight: 800; color: #0f172a; margin-bottom: 4.5px; }
  .arch-grid {
    display: grid;
    grid-template-columns: 1fr 48px 1fr 48px 1fr;
    align-items: center;
    gap: 4px;
  }
  .azone {
    border-radius: 6px;
    padding: 5px 7px;
    font-size: 7.2px;
    line-height: 1.4;
    border: 1px solid;
  }
  .azone.z1 { background: #eff6ff; border-color: #93c5fd; }
  .azone.z2 { background: #ecfdf5; border-color: #6ee7b7; }
  .azone.z3 { background: #f5f3ff; border-color: #c4b5fd; }
  .azone strong { display: block; font-size: 7.8px; margin-bottom: 2px; }
  .azone.z1 strong { color: #1d4ed8; }
  .azone.z2 strong { color: #047857; }
  .azone.z3 strong { color: #6d28d9; }
  .aarrow {
    text-align: center;
    font-size: 7px;
    font-weight: 800;
    color: #475569;
    line-height: 1.2;
  }
  .aarrow span { display: block; font-size: 11px; color: #1d4ed8; }

  /* SECTION 4: 4 IRON RULES + EXPECTATION ANCHORS */
  .s4-grid {
    display: grid;
    grid-template-columns: 1.28fr 1fr;
    gap: 8px;
  }
  .red-card {
    background: #fff8f8;
    border: 1.2px solid #fca5a5;
    border-radius: 8px;
    padding: 7px 9px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }
  .red-card h4 { font-size: 9px; font-weight: 900; color: #b91c1c; margin-bottom: 5px; }
  .rrow {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    font-size: 8.2px;
    line-height: 1.45;
    margin-bottom: 4px;
    color: #334155;
  }
  .rrow:last-child { margin-bottom: 0; }
  .rpill {
    background: #dc2626;
    color: #fff;
    font-size: 7.6px;
    font-weight: 800;
    padding: 1px 5px;
    border-radius: 3px;
    flex-shrink: 0;
    margin-top: 1px;
  }
  .rrow b { color: #0f172a; }

  .metric-card {
    background: #f8fbff;
    border: 1.2px solid #93c5fd;
    border-radius: 8px;
    padding: 7px 9px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }
  .metric-card h4 { font-size: 9px; font-weight: 900; color: #1e3a8a; margin-bottom: 4px; }
  .mrow {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 4px 0;
    border-bottom: 1px dashed #cbd5e1;
    font-size: 7.6px;
  }
  .mrow:last-child { border-bottom: none; padding-bottom: 0; }
  .mrow .ml b { display: block; color: #0f172a; font-size: 8px; }
  .mrow .ml span { font-size: 7px; color: #64748b; }
  .mrow .mv { font-size: 10.5px; font-weight: 900; font-variant-numeric: tabular-nums; text-align: right; }
  .mv.blue { color: #1d4ed8; }
  .mv.green { color: #059669; }
  .mv.red { color: #dc2626; }
  .mv.purple { color: #6d28d9; }

  .mnote { font-size: 7.3px; color: #475569; line-height: 1.4; padding-top: 4px; }

  /* FOOTER */
  .footer {
    border-top: 1px solid #cbd5e1;
    padding-top: 4px;
    display: flex;
    justify-content: space-between;
    font-size: 7px;
    color: #64748b;
  }
</style>
</head>
<body>
<div class="page">

  <!-- TOP BANNER -->
  <div class="banner">
    <div class="banner-top">
      <div>
        <h1>@@NAME@@ · 算法逻辑与实盘操作全流程图</h1>
        <div class="sub">从「原始行情」到「手机下单 &amp; 记账」的完整决策链条 · @@CODES_PLUS@@ · 只用前一日收盘价，不用未来数据</div>
      </div>
      <div class="banner-badge">
        <strong>算法架构速查 · A4</strong>
        信号更新 @@GENERATED_AT@@
      </div>
    </div>
    <div class="banner-chips">
      <div class="bchip"><b>标的:</b> @@CODES_PLUS@@</div>
      <div class="bchip"><b>核心信号:</b> M / max(RV60, @@FLOOR@@) · 取 Top@@TOP@@ 且 M&gt;0</div>
      <div class="bchip"><b>调仓节奏:</b> @@RHYTHM@@</div>
      <div class="bchip"><b>现金底仓:</b> SBI ハイパー預金</div>
    </div>
  </div>

  <!-- SECTION 1 -->
  <div>
    <div class="sec-hd">
      <div class="sec-hd-l"><div class="sec-num">1</div><div class="sec-title">逻辑是怎么形成的？—— 4 块积木</div></div>
      <div class="sec-note">检验过程和数字见仓库的 research/RESULTS.md（以 1579 版的回测为主）</div>
    </div>
    <div class="step-grid">
      <div class="scard blue">
        <div>
          <div><span class="stag">STEP A</span><span class="stitle">确立 3+1 极简资产池</span></div>
          <div class="sbody">
            <b>保留：</b>@@POOL_TEXT@@ + 日元现金。<br/>
            @@POOL_NOTE@@
          </div>
        </div>
        <div class="sprune">没有采用：标普500、纳指2倍、半导体、白银、美国超长债（试过 144 个组合，没有换产品的依据）</div>
      </div>
      <div class="scard green">
        <div>
          <div><span class="stag">STEP B</span><span class="stitle">确立「风险调整」排名</span></div>
          <div class="sbody">
            <b>保留：</b>Score = 动量 M ÷ max(RV60, @@FLOOR@@)，取前 @@TOP@@ 名，按 1/RV60 倒波动率加权。<br/>
            @@STEP_B@@
          </div>
        </div>
        <div class="sprune">没有采用：只买第 1 名、三只全买（年化都更低）</div>
      </div>
      <div class="scard amber">
        <div>
          <div><span class="stag">STEP C</span><span class="stitle">@@STEP_C_TITLE@@</span></div>
          <div class="sbody">
            @@STEP_C@@
          </div>
        </div>
        <div class="sprune">@@STEP_C_NOTE@@</div>
      </div>
      <div class="scard purple">
        <div>
          <div><span class="stag">STEP D</span><span class="stitle">确立「极简铁律」执行层</span></div>
          <div class="sbody">
            <b>保留：</b>M≤0 切到日元现金@@CAP_SHORT@@、偏离不到 @@BAND@@ 不动、新入金只买不卖。<br/>
            闲置日元直接留在 SBI ハイパー預金。
          </div>
        </div>
        <div class="sprune">没有采用：组合波动率上限 12%（回撤变浅，但年化降到 7.1%）；信用取引</div>
      </div>
    </div>
  </div>

  <!-- SECTION 2 -->
  <div>
    <div class="sec-hd">
      <div class="sec-hd-l"><div class="sec-num">2</div><div class="sec-title">核心算法决策流程图（从行情输入 → 权重生成 → 实盘下单过滤）</div></div>
      <div class="sec-note">左侧看通用规则，右侧对照 @@ASOF@@ 的实际数字</div>
    </div>
    <div class="s2-wrap">
      <!-- LEFT FLOWCHART -->
      <div class="flow-col">
        <!-- Box 1 -->
        <div class="fbox navy">
          <div class="fbox-hd">
            <span class="fpill">① 数据输入</span>
            <span class="fsub">东证交易日早上，美股收盘后自动拉取<b>前一日收盘价</b>（1545、314A 的信号用 NDX、COMEX 黄金 × 美元日元计算）</span>
          </div>
          <div class="asset-chips">
            @@ASSET_CHIPS@@
          </div>
        </div>

        @@ARROW@@

        <!-- Box 2 -->
        <div class="fbox blue">
          <div class="fbox-hd">
            <span class="fpill blue">② 信号打分</span>
            <span class="fsub">对 3 只 ETF 分别计算趋势强度与风险水平（均基于<b>信号日收盘价</b>）</span>
          </div>
          <div class="formula-row">
            @@MOM_CARD@@
            <div class="fcard"><strong>年化波动率 RV60 = 近60日标准差×√252</strong>衡量近期震荡剧烈程度（下限 @@FLOOR@@）</div>
            <div class="fcard hi"><strong>风险调整分 Score = M ÷ max(RV60, @@FLOOR@@)</strong>@@SCORE_NOTE@@</div>
          </div>
        </div>

        @@ARROW@@

        <!-- Box 3 -->
        <div class="fbox teal">
          <div class="fbox-hd">
            <span class="fpill teal">③ 选股与风控</span>
            <span class="fsub">双动量精髓：先「相对排座次」挑最强的 @@TOP@@ 只，再「绝对看正负」防熊市</span>
          </div>
          <div class="s3-grid">
            <div class="rank-box">
              <strong>第 1 关：相对排名</strong>
              按 Score 降序排列：<br/>
              • #1、#2 → 入选<br/>
              • #3 → 淘汰 (0%)
            </div>
            <div class="diamond-wrap">
              <div class="diamond">第2关 熔断<br/>入选者中<br/>几个 M&gt;0?</div>
            </div>
            <div class="branches">
              <div class="br g"><span class="br-tag">2个 &gt; 0</span><span><b>满仓 100%</b>：按 1/max(RV60, @@FLOOR@@) 配权，波动越低占比越高@@CAP_LONG@@</span></div>
              <div class="br y"><span class="br-tag">仅1个 &gt; 0</span><span><b>半仓防御 @@SOLO@@</b>：唯一达标者固定占 @@SOLO@@，其余留日元现金</span></div>
              <div class="br r"><span class="br-tag">0个 &gt; 0</span><span><b>空仓熔断 0%</b>：100% 撤回 SBI ハイパー預金</span></div>
            </div>
          </div>
        </div>

        @@ARROW@@

        @@BLEND_BOX@@

        <!-- Box 4 -->
        <div class="fbox amber">
          <div class="fbox-hd">
            <span class="fpill amber">@@MIX_PILL@@</span>
            <span class="fsub">@@MIX_SUB@@</span>
          </div>
          <div class="dual-row">
            @@MIX_CARDS@@
          </div>
        </div>

        @@ARROW@@

        <!-- Box 5 -->
        <div class="fbox purple">
          <div class="fbox-hd">
            <span class="fpill purple">⑤ 下单过滤网关 (planOrders)</span>
            <span class="fsub">把「理论目标比例」翻译成「可挂单的口数与指値」，同时减少不必要的交易</span>
          </div>
          <div class="s5-grid">
            <div class="gate-l">
              <div class="gate-q">今天是@@REBAL_DAYS@@<br/>或首次建仓 / 新入金？</div>
              <div class="gate-no"><b>NO → 休战日</b>：无需任何操作<br/>关掉券商 App，严禁手痒</div>
            </div>
            <div class="rules-r">
              <div class="rline"><span class="rbadge r1">规则1 · 直通门</span><span>目标=0% 且仍有持仓 → 无条件全卖；目标&gt;0% 且空仓 → 直接建仓（绕开 @@BAND@@ 限制）</span></div>
              <div class="rline"><span class="rbadge r2">规则2 · @@BAND@@ 防抖</span><span>已持有且 |目标% − 当前%| &lt; @@BAND@@ → 不动；偏离 ≥ @@BAND@@ 才调仓</span></div>
              <div class="rline"><span class="rbadge r3">规则3 · 增量补买</span><span>有新入金且多余现金 ≥1 万円，或多余现金 ≥3%（且 ≥2 万円）→ 只补买低配 ETF，不卖旧仓</span></div>
            </div>
          </div>
        </div>

        @@ARROW@@

        <!-- Box 6 -->
        <div class="fbox navy">
          <div class="fbox-hd">
            <span class="fpill">⑥ 精准下单输出（自动对齐东证交易规则）</span>
          </div>
          <div class="s6-body">
            <b>① 顺序：</b>先卖后买，卖单全部成交、買付余力更新后再挂买单；<b>② 数量：</b>按整手向下取整（@@LOTS@@），不会超出余力；<br/>
            <b>③ 价格：</b>按东证呼値取整，卖单挂「参考价 −0.5%」，买单默认挂「参考价 +1.0%」（可选 +0.5% / +1.5%）的指値。
          </div>
        </div>
      </div>

      <!-- RIGHT DARK EXAMPLE PANEL -->
      <div class="example-panel">
        <div>
          <span class="ex-pill">实战演练 · 实时算例</span>
@@EXAMPLE@@
      </div>
    </div>
  </div>

  <!-- SECTION 3 -->
  <div>
    <div class="sec-hd">
      <div class="sec-hd-l"><div class="sec-num purple">3</div><div class="sec-title">调仓日 3 分钟手机实盘操作流 &amp; 三端同步架构</div></div>
      <div class="sec-note">平时 0 操作，仅每月@@REBAL_DAYS@@走完这 5 步</div>
    </div>
    <div class="wf-grid">
      <div class="wfcard t1">
        <span class="wf-time">06:17–07:27 JST</span>
        <strong>自动算好信号</strong>
        美股收盘后 GitHub Actions 自动更新网页。启动可能晚点；没更新时网页会提示，也不给下单清单。
      </div>
      <div class="wfcard t2">
        <span class="wf-time">09:15 JST 起</span>
        <strong>开盘核对板价</strong>
        打开手机 PWA，填入券商的实时板价和買付余力；有新入金就填入「本次追加本金」。
      </div>
      <div class="wfcard t3">
        <span class="wf-time">第一步 · 先卖</span>
        <strong>現物売・指値</strong>
        清单里有卖单就先下卖单，等全部成交、買付余力更新后再继续。
      </div>
      <div class="wfcard t4">
        <span class="wf-time">第二步 · 再买</span>
        <strong>現物買・指値</strong>
        点「卖完切买单」，填入更新后的買付余力，再按清单挂买单。不用成行。
      </div>
      <div class="wfcard t5">
        <span class="wf-time">成交后 · 记账</span>
        <strong>更新持仓 &amp; 同步</strong>
        点「确认成交并记账」，自动更新口数和平均取得単価；绑定过 Gist 会自动上传。
      </div>
    </div>

    <div class="arch-box">
      <div class="arch-hd">三端数据隔离架构（公开信号与个人持仓分开存放）</div>
      <div class="arch-grid">
        <div class="azone z1">
          <strong>公开区 · GitHub Pages (yijie119/scheme-a-signal)</strong>
          • 仅存算法脚本、静态网页、公开目标比例<br/>
          • 东证交易日早上自动更新部署<br/>
          • 零持仓、零金额、零密码
        </div>
        <div class="aarrow">单向拉取<br/>公开信号<span>━━▶</span></div>
        <div class="azone z2">
          <strong>执行区 · 手机 / Mac / Win 本地浏览器</strong>
          • 持仓、现金、平均取得単価全存本机<br/>
          • 网页在本地结合公开信号算出专属订单<br/>
          • 不同步时，数据不离开本机
        </div>
        <div class="aarrow">自愿开启<br/>双向同步<span>◀━━▶</span></div>
        <div class="azone z3">
          <strong>私密区 · Secret Gist + 券商</strong>
          • Secret Gist 存持仓与流水（不公开列出，但未加密）<br/>
          • @@ACCOUNT_LINE@@<br/>
          • 闲置日元留在 SBI ハイパー預金计息
        </div>
      </div>
    </div>
  </div>

  <!-- SECTION 4 -->
  <div>
    <div class="sec-hd">
      <div class="sec-hd-l"><div class="sec-num red">4</div><div class="sec-title">长期执行的 4 条铁律 &amp; 心理预期锚点</div></div>
      <div class="sec-note">把这张图存手机/贴桌边：大跌怀疑人生时对照核查</div>
    </div>
    <div class="s4-grid">
      <div class="red-card">
        <h4>不可逾越的 4 条实盘红线（破任何一条都可能让回测失效）</h4>
        <div class="rrow"><span class="rpill">红线 1</span><span>@@RED_1@@</span></div>
        <div class="rrow"><span class="rpill">红线 2</span><span><b>机械服从信号，禁止主观猜顶抄底：</b>不因「涨太多不敢买」跳过进场，也不因新闻恐慌提前清仓。</span></div>
        <div class="rrow"><span class="rpill">红线 3</span><span><b>避开 09:00 开盘竞价，09:15–11:00 挂指値：</b>此时点差较小；绝不用成行，同一天不对同一只做 卖→买→卖（差金決済）。</span></div>
        <div class="rrow"><span class="rpill">红线 4</span><span><b>空仓就留日元，不买债券 ETF：</b>闲置与防御资金直接留在 SBI ハイパー預金，随时可作買付余力。</span></div>
      </div>

      <div class="metric-card">
        <h4>体检卡 · @@TAX_LABEL@@回测预期锚点（100 万円起）</h4>
@@METRIC_ROWS@@
      </div>
    </div>
  </div>

  <div class="footer">
    <span>实盘手机工具：https://yijie119.github.io/scheme-a-signal/ &nbsp;|&nbsp; 右侧算例为 @@GENERATED_AT@@ 快照，下单以手机页实时清单为准</span>
    <span>回测截至 @@METRICS_END@@，ETF 上市前用指数合成，不构成未来收益保证</span>
  </div>
</div>
<script>
  // 从原尺寸开始逐级缩小，直到全部内容放进一张 A4
  const page = document.querySelector(".page");
  for (let k = 1; k >= 0.7; k -= 0.01) {
    page.style.zoom = k;
    page.style.width = 827 / k + "px";
    page.style.height = "auto";
    const fits = page.offsetHeight <= 1170 / k;
    page.style.height = 1170 / k + "px";
    if (fits) break;
  }
</script>
</body>
</html>
"""


def out_png(key: str, out_dir: Path = DOCS_DIR) -> Path:
    return out_dir / f"scheme_a_logic_flowchart_a4_{key}.png"


def _pct(v: float, d: int = 1) -> str:
    return f"{v * 100:.{d}f}%"


def _weights_text(weights: dict[str, float]) -> str:
    parts = [f"{c} = {_pct(w)}" for c, w in sorted(weights.items(), key=lambda x: -x[1]) if w >= 0.0005]
    cash = 1.0 - sum(weights.values())
    if cash >= 0.0005:
        parts.append(f"现金 = {_pct(cash)}")
    return " | ".join(parts)


def _row(cards: tuple) -> str:
    """一行卡片：字符串是卡片之间的运算符，最后一张卡片高亮。"""
    cells = []
    for i, c in enumerate(cards):
        if isinstance(c, str):
            cells.append(f'<div class="dop">{c}</div>')
        else:
            cls = "dcard res" if i == len(cards) - 1 else "dcard"
            cells.append(f'<div class="{cls}"><strong>{c[0]}</strong>{c[1]}</div>')
    return "".join(cells)


def _blend_box() -> str:
    cards = (
        ("信号 1：3/6/12 个月动量", "单独走一遍步骤②③，得到一组权重"),
        "+",
        ("信号 2：12 个月动量", "单独走一遍步骤②③，得到另一组权重"),
        "=",
        ("单切片权重 = 0.5×信号1 + 0.5×信号2", "只有一种信号看好时，仓位自动减半"),
    )
    return (
        '<div class="fbox rose"><div class="fbox-hd"><span class="fpill rose">③+ 两种信号合成</span>'
        f'<span class="fsub">{BLEND_FROM} 起采用：两种动量各算一遍，再各取一半</span></div>'
        f'<div class="dual-row">{_row(cards)}</div></div>\n\n        {ARROW}'
    )


def _tranche_result(tr: dict, p: Params, lev_code: str | None) -> str:
    """单切片算例的结论行：先说明走了哪条分支，再给出权重。"""
    final = _weights_text(tr["weights"])
    if tr["parts"]:
        lines = [f"{q['name'].replace('个月', ' 个月')}：{_weights_text(q['weights'])}" for q in tr["parts"]]
        return "<br/>".join(lines) + f"<br/>→ 各半：{final}"
    n_pos = len(tr["positive"])
    if n_pos == 2:
        why = "前 2 名 M 均 &gt; 0，按 1/RV60 配权"
        inv = {c: 1 / max(tr["metrics"][c]["rv60"], p.rv_floor) for c in tr["positive"]}
        if lev_code in inv and inv[lev_code] / sum(inv.values()) > p.cap_jp:
            why += f"（{lev_code} 截到 {p.cap_jp:.0%}）"
    elif n_pos == 1:
        why = f"前 2 名仅 1 只 M&gt;0，固定 {p.solo:.0%}"
    else:
        why = "前 2 名 M 都 ≤ 0，触发空仓熔断"
    return f"{why}：<br/>→ {final}"


def _tranche_card(title: str, tr: dict, p: Params, meta: dict, lev_code: str | None) -> str:
    rows = []
    for i, code in enumerate(tr["ranked"], 1):
        m, ok = tr["metrics"][code], code in tr["positive"]
        name = f"{code} {meta[code]['short'].replace(' ', '')}"
        if tr["parts"]:
            cells = (f"{m['mom'] * 100:+.1f}%", f"{m['r252'] * 100:+.1f}%", _pct(m["rv60"]))
            state = _pct(tr["weights"][code])
        else:
            cells = (f"{m['mom'] * 100:+.1f}%", _pct(m["rv60"]), f"{m['score']:+.2f}")
            state = f"#{i} ✓" if ok else f"#{i} M≤0" if code in tr["top2"] else f"#{i} 淘汰"
        tds = "".join(f"<td>{c}</td>" for c in cells)
        rows.append(f'<tr><td>{name}</td>{tds}<td class="{"ok" if ok else "no"}">{state}</td></tr>')
    head = ("标的", "3/6/12M", "12M", "RV60", "占比") if tr["parts"] else ("标的", "动量M", "RV60", "Score", "状态")
    return (
        f'<div class="ex-card"><div class="ex-chd">{title}</div><table class="ex-tbl"><thead><tr>'
        f'{"".join(f"<th>{h}</th>" for h in head)}</tr></thead><tbody>{"".join(rows)}</tbody></table>'
        f'<div class="ex-res">{_tranche_result(tr, p, lev_code)}</div></div>'
    )


def first_build_plan(preset: dict, signal: dict, cash: int) -> dict:
    """用手机页同一份 docs/logic.js 计算首次建仓清单。"""
    assets = preset["assets"]
    prices = {a: signal["latest_prices"][a]["price"] for a in assets}
    args = [signal["asset_meta"], assets, preset["target_weights"], prices, {}, {}, cash, True, LIMIT_PCT, 0]
    js = "const L=require(process.argv[1]);process.stdout.write(JSON.stringify(L.planOrders(...JSON.parse(require('fs').readFileSync(0)))))"
    res = subprocess.run(["node", "-e", js, str(DOCS_DIR / "logic.js")], input=json.dumps(args), capture_output=True, text=True, check=True, timeout=30)
    return json.loads(res.stdout)


def _order_card(no: int, key: str, preset: dict, signal: dict, dual: bool) -> str:
    nr, cal, cash = preset["next_rebal"], signal["calendar"], SCHEMES[key]["example_cash"]
    next_line = f"▸ 下次调仓：{nr['next_rebal_date']}（{nr['next_rebal_weekday']}）· {nr['next_rebal_label'].split('（')[0]}"
    if preset["is_rebal_today"]:
        slot = ("切片 A" if cal["is_tranche_a_day"] else "切片 B") if dual else "月度调仓"
        next_line = f"▸ {signal['asof_date']} 就是调仓日（{slot}）<br/>{next_line}"
    if preset["blockers"]:
        return (
            f'<div class="ex-card warn"><div class="ex-chd">{no}) 暂勿按本图下单</div><div class="ex-list">{"<br/>".join(preset["blockers"])}。'
            f'<br/>请以手机页刷新后的清单为准。</div><div class="ex-next">{next_line}</div></div>'
        )
    plan = first_build_plan(preset, signal, cash)
    lines = [f"• 买 <b>{o['code']}</b>：<b>{o['shares']:,} 口</b>（{o['lots']:,} 手）指値 {o['limitPx']:,} 円" for o in plan["buyOrders"]]
    if not lines:
        lines.append("• 目标是 100% 现金：<b>现在不买任何 ETF</b>" if preset["target_cash"] > 0.9995 else "• 目标金额不足 1 手：暂不买")
    lines.append(f"• 留日元现金：约 <b>{plan['projCash']:,.0f} 円</b>")
    if plan["buyOrders"]:
        lines.append("• 按图中参考价计算，下单前请换成实时板价")
    if signal["warnings"]:
        lines.append("• ⚠️ 行情数据有提醒，详情见手机页顶部")
    return (
        f'<div class="ex-card green"><div class="ex-chd">{no}) 若现在用 {cash // 10000} 万円首次建仓</div>'
        f'<div class="ex-list">{"<br/>".join(lines)}</div><div class="ex-next">{next_line}</div></div>'
    )


def _example_panel(key: str, signal: dict, p: Params) -> str:
    preset, meta = signal["presets"][key], signal["asset_meta"]
    tr_a, tr_b, tw = preset["tranche_a"], preset["tranche_b"], preset["target_weights"]
    jp = preset["assets"][0]
    lev_code = jp if meta[jp]["is_lev"] else None
    if tr_b:
        cards = [
            _tranche_card(f"{no}) 切片 {name}（{tr['signal_date']} 收盘，占 50%）", tr, p, meta, lev_code)
            for no, name, tr in ((1, "A", tr_a), (2, "B", tr_b))
        ]
        mix = [
            f"• {c} {meta[c]['short']}: 0.5×{tr_a['weights'][c] * 100:.1f} + 0.5×{tr_b['weights'][c] * 100:.1f} = <b>{_pct(tw[c])}</b>"
            for c in preset["assets"]
        ]
        title = "50/50 合成 = 当前目标仓位"
    else:
        cards = [_tranche_card(f"1) 月度信号（{tr_a['signal_date']} 收盘）", tr_a, p, meta, lev_code)]
        mix = [f"• {c} {meta[c]['short']} = <b>{_pct(tw[c])}</b>" for c in preset["assets"]]
        title = "当前目标仓位"
    mix.append(f"• 日元现金 = <b>{_pct(preset['target_cash'])}</b>")
    cards.append(f'<div class="ex-card"><div class="ex-chd">{len(cards) + 1}) {title}</div><div class="ex-list">{"<br/>".join(mix)}</div></div>')
    cards.append(_order_card(len(cards) + 1, key, preset, signal, bool(tr_b)))
    return (
        f'          <div class="ex-title">{signal["asof_date"]} 信号生成过程</div>\n'
        '          <div class="ex-sub">对照左侧算法一步步推演</div>\n          '
        + "\n          ".join(cards)
        + "\n        </div>"
    )


def _metric_rows(key: str, rule: str) -> str:
    sc = SCHEMES[key]["rules"][rule]
    tax = "税后" if sc["params"].tax else "免税"
    cagr, mdd, sharpe, end = sc["full"]
    r_cagr, r_mdd, r_sharpe, r_end = sc["recent"]
    rows = (
        (f"长期{tax}年化（2002-03 起）", f"100万→{end:,.0f}万 · {sc['positive_years']}/25 正收益年 · 夏普 {sharpe:.2f}", "blue", f"{cagr:+.1f}%/年"),
        ("必须扛住的最大回撤", f"最低点在 {sc['worst']}", "red", f"{mdd:.1f}%"),
        ("2014 年以来：年化 / 最大回撤", f"100万→{r_end:,.0f}万 · 夏普 {r_sharpe:.2f}", "green", f"{r_cagr:+.1f}% / {r_mdd:.1f}%"),
        ("交易次数", "买卖分开计，已扣单边 0.05% 成本", "purple", f"约 {sc['trades']:.1f} 笔/年"),
    )
    html = "\n".join(
        f'        <div class="mrow"><div class="ml"><b>{t}</b><span>{s}</span></div><div class="mv {c}">{v}</div></div>' for t, s, c, v in rows
    )
    if key == "C_1321":
        note = "按 NISA 免税计算，没有模拟每年的投资上限；日股不加杠杆，回撤比方案 A 浅。"
    elif rule == "blend":
        note = "两种信号各半比旧规则更好的证据不算强：自助抽样中约 13% 的情况并不优于旧规则。"
    else:
        new = SCHEMES[key]["rules"]["blend"]["full"]
        note = f"从 {BLEND_FROM} 的调仓日起改用「3/6/12 个月」和「12 个月」两种信号各半，回测年化 {new[0]:+.1f}%、最大回撤 {new[1]:.1f}%。"
    return f'{html}\n        <div class="mnote"><b>说明：</b>{note}</div>'


def render_html(key: str, signal: dict) -> str:
    """把一个版本的规则、算例与回测指标填入模板。"""
    preset, meta = signal["presets"][key], signal["asset_meta"]
    rule, assets = preset["signal_rule"], preset["assets"]
    p: Params = SCHEMES[key]["rules"][rule]["params"]
    jp, dual, blend = assets[0], preset["mode"] == "A", rule == "blend"
    is_lev = meta[jp]["is_lev"]
    days = [f"第 {d}" for d in p.tranche_days]
    lots: dict[int, list[str]] = {}
    for c in assets:
        lots.setdefault(meta[c]["lot"], []).append(c)

    if blend:
        mom_card = '<div class="fcard"><strong>两种动量 M，分别计算</strong>信号 1 = (3M+6M+12M) ÷ 3；信号 2 = 12M 涨幅（63 / 126 / 252 个交易日）</div>'
        step_b = "动量 M 用两种算法：3/6/12 个月平均、只看 12 个月，各占一半。"
    else:
        mom_card = '<div class="fcard"><strong>复合动量 M = (3M+6M+12M) ÷ 3</strong>对应 63 / 126 / 252 个交易日涨幅的均值，衡量中长期趋势</div>'
        step_b = "动量 M 是 3、6、12 个月涨幅的平均，兼顾快慢趋势。"

    luck = {k: f"{lo:.1f}%～{hi:.1f}%" for k, (lo, hi) in DAY_LUCK[preset["mode"], rule].items()}
    if dual:
        step_c_title = "确立「双切片」错峰节奏"
        step_c = (
            "<b>保留：</b>每月第 1 交易日(50%) + 第 11 交易日(50%)，两份独立的月度策略拼合。<br/>"
            f"降低调仓日的运气成分：换不同的调仓日，年化只在 {luck['dual']} 之间变动。"
        )
        step_c_note = f"没有采用：每月只调一次（换调仓日，年化 {luck['single']}）；每月调 4 次（交易更多，年化更低）"
        mix_pill, mix_sub = "④ 双切片错峰合成", f"把账户拆成 A/B 两半，每月错开半个月各执行{'步骤②～③+' if blend else '步骤②③'}，减轻「撞上单日大跌」的运气成分"
        mix = (
            ("切片 A（占 50% 资金）", "每月第 1 交易日 按上月末收盘刷新"),
            "+",
            ("切片 B（占 50% 资金）", "每月第 11 交易日 按第 10 日收盘刷新"),
            "=",
            ("最终目标权重 = 0.5×A + 0.5×B", "现金目标 = 100% − Σ(3 只 ETF 目标权重)"),
        )
    else:
        step_c_title = "确立「每月一次」节奏"
        step_c = (
            "<b>保留：</b>只在每月第 1 交易日调仓，每年约 10 笔，少占用 NISA 额度。<br/>"
            "NISA 卖出后，用掉的额度要到第二年才恢复。"
        )
        step_c_note = f"代价：结果更看运气。换不同的调仓日，回测年化在 {luck['single']} 之间变动"
        mix_pill, mix_sub = "④ 月度目标", "不分切片：整个账户每月只按一次信号调整"
        mix = (
            ("信号日", "上月最后一个交易日的收盘价"),
            "→",
            ("执行日", "每月第 1 交易日 09:15 以后"),
            "→",
            ("最终目标权重 = 步骤③的结果", "现金目标 = 100% − Σ(3 只 ETF 目标权重)"),
        )

    cap = f"{p.cap_jp:.0%}"
    prices = signal["latest_prices"]
    values = {
        "NAME": SCHEMES[key]["name"],
        "GENERATED_AT": signal["generated_at_jst"],
        "ASOF": signal["asof_date"],
        "METRICS_END": METRICS_END,
        "FLOOR": f"{p.rv_floor:.0%}",
        "TOP": str(p.top),
        "SOLO": f"{p.solo:.0%}",
        "BAND": f"{p.band:.0%}",
        "CODES_PLUS": " + ".join(assets),
        "RHYTHM": "双切片错峰 (第 1 &amp; 第 11 交易日)" if dual else "每月一次 (第 1 交易日)",
        "REBAL_DAYS": " / ".join(days) + " 交易日",
        "POOL_TEXT": " + ".join(f"{c}({meta[c]['short']})" for c in assets),
        "POOL_NOTE": (
            "三只都是东证 ETF，用券商特定口座就能买卖。" if is_lev else "NISA 不能买杠杆型 ETF，所以日股用 1 倍的 1321。"
        ),
        "STEP_B": step_b,
        "STEP_C_TITLE": step_c_title,
        "STEP_C": step_c,
        "STEP_C_NOTE": step_c_note,
        "CAP_SHORT": f"、2 倍 ETF 上限 {cap}" if is_lev else "",
        "CAP_LONG": f"；{jp} 最多 {cap}，超出部分给另一只" if is_lev else "",
        "ASSET_CHIPS": "\n            ".join(
            f'<div class="achip c{i}">{c}.T {meta[c]["short"]}（{meta[c]["lot"]}口≈{prices[c]["price"] * meta[c]["lot"]:,.0f}円）</div>'
            for i, c in enumerate(assets, 1)
        ),
        "MOM_CARD": mom_card,
        "SCORE_NOTE": "两种动量各算一个分数，各排一次名" if blend else "单位风险的收益效率 · 避免 2 倍 ETF 天然霸榜" if is_lev else "单位风险的收益效率",
        "BLEND_BOX": _blend_box() if blend else "",
        "MIX_PILL": mix_pill,
        "MIX_SUB": mix_sub,
        "MIX_CARDS": _row(mix),
        "LOTS": "，".join(f"{'/'.join(cs)} 每手 {lot} 口" for lot, cs in lots.items()),
        "EXAMPLE": _example_panel(key, signal, p),
        "ACCOUNT_LINE": "特定口座（源泉徴収あり）由券商自动代扣税" if p.tax else "NISA 口座，卖出收益免税",
        "RED_1": (
            f"<b>只做現物，绝不做信用取引：</b>2 倍杠杆已在 {jp} 内部，单切片又限制在 {cap} 以内，不再叠加融资，避免追証和利息。"
            if is_lev
            else "<b>只做現物，不加杠杆：</b>日股保持 1 倍的 1321，不换成 2 倍 ETF，也不另外做信用取引。"
        ),
        "TAX_LABEL": "税后" if p.tax else "NISA 免税",
        "METRIC_ROWS": _metric_rows(key, rule),
        "ARROW": ARROW,
    }
    html = HTML_TEMPLATE
    for name, value in values.items():
        html = html.replace(f"@@{name}@@", value)
    if "@@" in html:
        raise RuntimeError(f"模板仍有未填充的占位符：{html[html.index('@@'):][:40]}")
    return html


def render_png(chrome: str, html: str, dest: Path) -> None:
    from PIL import Image

    with tempfile.TemporaryDirectory() as td:
        html_path, shot = Path(td) / "flowchart_a4.html", Path(td) / "shot.png"
        html_path.write_text(html, encoding="utf-8")
        # 窗口留出余量再裁切：新版 headless 的窗口高度会扣掉浏览器边框，按 1170 开窗可能截不全页脚
        cmd = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--hide-scrollbars",
            "--force-device-scale-factor=2",
            "--window-size=827,1400",
            f"--user-data-dir={td}/profile",
            f"--screenshot={shot}",
            html_path.as_uri(),
        ]
        subprocess.run(cmd, check=True, timeout=120, capture_output=True)
        im = Image.open(shot).convert("RGB")
        if im.width < 1654 or im.height < 2339:
            raise RuntimeError(f"截图尺寸不足：{im.size}")
        im.crop((0, 0, 1654, 2339)).save(dest, dpi=(200, 200), optimize=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="按版本生成 A4 高清算法与操作全流程图")
    parser.add_argument("--signal", type=Path, default=SIGNAL_JSON, help="信号 JSON 路径")
    parser.add_argument("--out-dir", type=Path, default=DOCS_DIR, help="PNG 输出目录")
    args = parser.parse_args()

    chrome = next(filter(None, map(shutil.which, ("google-chrome", "chromium", "chromium-browser"))), None)
    if not chrome:
        raise RuntimeError("未找到 google-chrome / chromium，无法渲染高清 A4 PNG。")

    signal = json.loads(args.signal.read_text(encoding="utf-8"))
    args.out_dir.mkdir(parents=True, exist_ok=True)
    pages = {key: render_html(key, signal) for key in signal["presets"]}
    for key, html in pages.items():
        dest = out_png(key, args.out_dir)
        render_png(chrome, html, dest)
        print(f"[OK] {dest} ({dest.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
