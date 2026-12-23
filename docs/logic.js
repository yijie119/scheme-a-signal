// Pure calculations used by index.html. No DOM and no network, so tests can run them in Node.
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.SchemeA = api;
})(typeof self !== "undefined" ? self : this, function () {
  const TAX_RATE = 0.20315;
  const DRIFT_BAND = 0.08;

  const fmtSignedPct = (v, d = 1) => `${v >= 0 ? "+" : ""}${(v * 100).toFixed(d)}%`;

  // 呼値の単位. ETFs traded in units of 10口 or more use the TOPIX500 table; since 2025-05-07 ETFs
  // traded in units of 1口 never go below 1円.
  function jpxEtfTick(price, lot = 10) {
    if (lot !== 1 && price <= 1000) return 0.1;
    if (lot !== 1 && price <= 3000) return 0.5;
    if (price <= 10000) return 1;
    if (price <= 30000) return 5;
    if (price <= 100000) return 10;
    if (price <= 300000) return 50;
    return 100;
  }

  function roundTick(price, dir = "up", lot = 10) {
    const tick = jpxEtfTick(price, lot);
    let val;
    if (dir === "up") val = Math.ceil(price / tick - 1e-9) * tick;
    else if (dir === "down") val = Math.floor(price / tick + 1e-9) * tick;
    else val = Math.round(price / tick) * tick;
    return tick < 1 ? Number(val.toFixed(1)) : Math.round(val);
  }

  function jstNow(ms = Date.now()) {
    const iso = new Date(ms + 9 * 3600 * 1000).toISOString();
    return { date: iso.slice(0, 10), minutes: Number(iso.slice(11, 13)) * 60 + Number(iso.slice(14, 16)) };
  }

  function addDays(date, n) {
    return new Date(Date.parse(date + "T00:00:00Z") + n * 86400000).toISOString().slice(0, 10);
  }

  // What today means, decided from the phone's clock and the published calendar rather than from
  // the day the signal file happened to be generated.
  function tradingStatus(signal, presetKey, ms = Date.now()) {
    const p = signal.presets[presetKey];
    const { date: today, minutes } = jstNow(ms);
    if (!signal.rebal_schedule) {
      // Signal file from before schema 2: only valid on the day it was made.
      const fresh = signal.asof_date === today;
      return { today, isOpen: signal.calendar.is_tse_open_today, isRebal: fresh && p.is_rebal_today, legacy: true,
        tranche: signal.calendar.is_tranche_a_day ? "A" : "B", signalReady: fresh, blockers: [], next: null, last: null, lastReady: true, behind: fresh ? 0 : 2 };
    }
    const closed = new Set(signal.tse_closed_weekdays);
    const isTradingDay = (d) => {
      const wd = new Date(d + "T00:00:00Z").getUTCDay();
      return wd !== 0 && wd !== 6 && !closed.has(d);
    };
    const events = signal.rebal_schedule.filter((e) => p.mode === "A" || e.tranche === "A");
    const has = (e) => {
      const tr = e.tranche === "A" ? p.tranche_a : p.tranche_b;
      return !!tr && tr.signal_date === e.signal_date && signal.asof_date >= e.date;
    };
    const todayEvent = events.find((e) => e.date === today) || null;
    const past = events.filter((e) => e.date <= today);
    const last = past.length ? past[past.length - 1] : null;
    const next = events.find((e) => e.date > today) || null;
    let daysUntilNext = 0;
    if (next) for (let d = addDays(today, 1); d <= next.date; d = addDays(d, 1)) if (isTradingDay(d)) daysUntilNext += 1;
    let latest = today; // latest session whose signal should be published by now
    if (minutes < 9 * 60) latest = addDays(latest, -1);
    while (!isTradingDay(latest)) latest = addDays(latest, -1);
    let behind = 0; // published sessions the file is missing
    for (let d = addDays(signal.asof_date, 1); d <= latest; d = addDays(d, 1)) if (isTradingDay(d)) behind += 1;
    return {
      today,
      isOpen: isTradingDay(today),
      isRebal: !!todayEvent,
      tranche: todayEvent ? todayEvent.tranche : null,
      signalReady: todayEvent ? has(todayEvent) : true,
      last,
      lastReady: last ? has(last) : true,
      next,
      daysUntilNext,
      blockers: p.blockers || [],
      behind,
      calendarEnded: !next,
    };
  }

  // Positions in codes the selected preset does not trade. They are not part of its equity.
  function strayHoldings(positions, assets) {
    return Object.keys(positions).filter((c) => positions[c] > 0 && !assets.includes(c));
  }

  // Turn target weights into sell and buy orders. `meta` is asset_meta from signal_latest.json.
  function planOrders(meta, assets, targetW, prices, positions, avgCosts, cash, isInit, limitPct, deposit) {
    const mktVal = {};
    let sumVal = 0;
    for (const a of assets) {
      mktVal[a] = (positions[a] || 0) * prices[a];
      sumVal += mktVal[a];
    }
    const totalEq = cash + sumVal;
    const curW = {};
    let sumTw = 0;
    for (const a of assets) {
      curW[a] = totalEq > 0 ? mktVal[a] / totalEq : 0;
      sumTw += targetW[a] || 0;
    }
    const targetCash = Math.max(0, 1 - sumTw);

    const sellOrders = [];
    const buyCandidates = [];
    const idleBuySet = new Set();
    let holdNotes = [];

    let estSellProceeds = 0;
    let estTaxWithheld = 0;
    let taxEstimated = false;

    for (const a of assets) {
      const lot = meta[a].lot;
      const curQ = Math.round(positions[a] || 0);
      const tw = targetW[a] || 0;
      const cw = curW[a];
      const diffW = tw - cw;

      if (isInit) {
        if (tw > 1e-6) buyCandidates.push(a);
        continue;
      }

      let sellQ = 0;
      let reason = "";
      if (tw <= 1e-9 && curQ > 0) {
        sellQ = curQ;
        reason = "目标归零 → 强制清仓";
      } else if (curQ === 0 && tw > 1e-6) {
        buyCandidates.push(a);
        continue;
      } else if (Math.abs(diffW) >= DRIFT_BAND) {
        if (diffW < 0) {
          const sellVal = curQ * prices[a] - tw * totalEq;
          sellQ = Math.min(curQ, Math.floor(sellVal / prices[a] / lot) * lot);
          reason = `偏离 ${fmtSignedPct(diffW)} (≥8%) → 减仓`;
        } else {
          buyCandidates.push(a);
          continue;
        }
      } else {
        holdNotes.push({ code: a, cw, tw, reason: `偏离 ${fmtSignedPct(diffW)} (<8% 防税损缓冲) → 不动` });
        continue;
      }

      if (sellQ > 0) {
        const gross = sellQ * prices[a];
        estSellProceeds += gross;
        let taxHere = 0;
        const avg = avgCosts[a] || 0;
        if (avg > 0) {
          taxEstimated = true;
          const pnl = sellQ * (prices[a] - avg);
          if (pnl > 0) {
            taxHere = pnl * TAX_RATE;
            estTaxWithheld += taxHere;
          }
        }
        sellOrders.push({
          code: a,
          shares: sellQ,
          lots: Math.round(sellQ / lot),
          lotUnit: lot,
          refPx: prices[a],
          limitPx: roundTick(prices[a] * 0.995, "down", lot),
          estGross: gross,
          estTax: taxHere,
          reason,
        });
      } else {
        holdNotes.push({ code: a, cw, tw, reason: "差额不足 1 手 → 不动" });
      }
    }

    const estCashAfterSell = cash + estSellProceeds - estTaxWithheld;
    const soldMap = {};
    for (const o of sellOrders) soldMap[o.code] = o.shares;
    let remVal = 0;
    for (const a of assets) remVal += ((positions[a] || 0) - (soldMap[a] || 0)) * prices[a];
    const eqAfterSell = estCashAfterSell + remVal;

    // Smart Idle-Cash / Flexible Deposit Top-Up (BUY-ONLY, never sells winners)
    const excessCash = Math.max(0, estCashAfterSell - targetCash * eqAfterSell);
    const excessCashW = eqAfterSell > 0 ? excessCash / eqAfterSell : 0;
    const deployIdle = !isInit && (
      (deposit > 0 && excessCash >= 10000) ||
      (excessCashW >= 0.03 && excessCash >= 20000)
    );
    if (deployIdle) {
      const promoted = new Set();
      for (const a of assets) {
        if (buyCandidates.includes(a) || soldMap[a]) continue;
        if ((targetW[a] || 0) > 1e-6 && ((targetW[a] || 0) * eqAfterSell - (positions[a] || 0) * prices[a]) > 0) {
          buyCandidates.push(a);
          idleBuySet.add(a);
          promoted.add(a);
        }
      }
      if (promoted.size > 0) holdNotes = holdNotes.filter((h) => !promoted.has(h.code));
    }

    const buyOrders = [];
    if (buyCandidates.length > 0 && estCashAfterSell > 0) {
      const desired = [];
      for (const a of buyCandidates) {
        const curVal = (positions[a] || 0) * prices[a];
        const want = Math.max(0, (targetW[a] || 0) * eqAfterSell - curVal);
        if (want > 0) desired.push({ code: a, want });
      }

      const pureIdleMode = idleBuySet.size > 0 && idleBuySet.size === buyCandidates.length && targetCash > 1e-6;
      const totWant = desired.reduce((s, d) => s + d.want, 0);
      const totLockNeeded = desired.reduce((s, d) => s + d.want * (1 + limitPct), 0);
      let scale = totLockNeeded > 0 ? Math.min(1, estCashAfterSell / totLockNeeded) : 0;
      if (pureIdleMode && totWant > 0) scale = Math.min(scale, excessCash / totWant);

      let remCash = estCashAfterSell;
      desired.sort((x, y) => meta[y.code].lot * prices[y.code] - meta[x.code].lot * prices[x.code]);

      for (const { code: a, want } of desired) {
        const lot = meta[a].lot;
        const buyLimit = roundTick(prices[a] * (1 + limitPct), "up", lot);
        let buyQ;
        if (pureIdleMode) {
          const maxByWant = Math.floor((want * scale) / (prices[a] * lot)) * lot;
          const maxByLock = Math.floor(remCash / (buyLimit * lot)) * lot;
          buyQ = Math.min(maxByWant, maxByLock);
        } else {
          const allocBudget = Math.min(want * scale, remCash);
          buyQ = Math.floor(allocBudget / (buyLimit * lot)) * lot;
        }
        if (buyQ > 0) {
          const estCost = buyQ * prices[a];
          const lockCost = buyQ * buyLimit;
          remCash -= lockCost;
          let reason;
          if (isInit) reason = "首次建仓";
          else if ((positions[a] || 0) === 0) reason = "新入选 → 建仓";
          else if (idleBuySet.has(a)) reason = "新入金/超额现金顺买（不卖旧仓省税）";
          else reason = `偏离 ${fmtSignedPct((targetW[a] || 0) - curW[a])} (≥8%) → 加仓`;

          buyOrders.push({
            code: a,
            shares: buyQ,
            lots: Math.round(buyQ / lot),
            lotUnit: lot,
            refPx: prices[a],
            limitPx: buyLimit,
            estCost,
            lockCost,
            reason,
          });
        } else {
          holdNotes.push({ code: a, cw: curW[a], tw: targetW[a] || 0, reason: "可用资金或差额不足 1 手 → 暂不买" });
        }
      }
    }

    const projPos = {};
    for (const a of assets) projPos[a] = Math.round(positions[a] || 0);
    for (const o of sellOrders) projPos[o.code] -= o.shares;
    for (const o of buyOrders) projPos[o.code] += o.shares;
    const projCash = estCashAfterSell - buyOrders.reduce((s, o) => s + o.estCost, 0);
    let projEq = projCash;
    for (const a of assets) projEq += projPos[a] * prices[a];
    const projW = {};
    for (const a of assets) projW[a] = projEq > 0 ? (projPos[a] * prices[a]) / projEq : 0;

    return {
      totalEq,
      curW,
      targetCash,
      sellOrders,
      buyOrders,
      holdNotes,
      estCashAfterSell,
      estTaxWithheld,
      taxEstimated,
      projCash,
      projEq,
      projW,
      projPos,
    };
  }

  return { TAX_RATE, DRIFT_BAND, fmtSignedPct, jpxEtfTick, roundTick, jstNow, tradingStatus, strayHoldings, planOrders };
});
