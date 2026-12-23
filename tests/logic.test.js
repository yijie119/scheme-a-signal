const test = require("node:test");
const assert = require("node:assert/strict");
const L = require("../docs/logic.js");

const meta = { 1579: { lot: 10 }, 1545: { lot: 10 }, "314A": { lot: 10 }, 1458: { lot: 1 } };
const A = ["1579", "1545", "314A"];
const px = { 1579: 600, 1545: 220, "314A": 275 };
const plan = (tw, pos, avg, cash, o = {}) => L.planOrders(meta, A, tw, o.px || px, pos, avg, cash, !!o.init, 0.01, o.deposit || 0);

test("呼値", () => {
  assert.equal(L.roundTick(606.03, "up"), 606.1);
  assert.equal(L.roundTick(1000.2, "up"), 1000.5);
  assert.equal(L.roundTick(5001.2, "up"), 5002);
  assert.equal(L.roundTick(67661, "up", 1), 67670);
  assert.equal(L.roundTick(606.03, "up", 1), 607);
});

test("清仓、缓冲带、建仓", () => {
  const r = plan({ 1579: 0, 1545: 0.5, "314A": 0.3 }, { 1579: 500, 1545: 1800 }, { 1579: 500 }, 300000);
  assert.deepEqual(r.sellOrders.map((o) => [o.code, o.shares]), [["1579", 500]]);
  assert.ok(Math.abs(r.estTaxWithheld - 500 * 100 * 0.20315) < 1e-6);
  assert.ok(r.buyOrders.some((o) => o.code === "314A"));
  const hold = plan({ 1579: 0.5, 1545: 0.5 }, { 1579: 900, 1545: 2090 }, {}, 0);
  assert.equal(hold.sellOrders.length + hold.buyOrders.length, 0);
});

test("随机组合：买单不超过余力、整手、不卖空", () => {
  let seed = 7;
  const rnd = () => (seed = (seed * 48271) % 2147483647) / 2147483647;
  for (let i = 0; i < 5000; i++) {
    const w = A.map(() => (rnd() < 0.3 ? 0 : rnd()));
    const t = Math.max(1, w.reduce((a, b) => a + b, 0));
    const tw = Object.fromEntries(A.map((a, k) => [a, w[k] / t]));
    const pos = Object.fromEntries(A.map((a) => [a, rnd() < 0.4 ? 0 : 10 * Math.floor(rnd() * 400)]));
    const avg = Object.fromEntries(A.map((a) => [a, px[a] * (0.6 + rnd())]));
    const r = plan(tw, pos, avg, Math.floor(rnd() * 1e6), { deposit: rnd() < 0.2 ? 50000 : 0, init: rnd() < 0.1 });
    const lock = r.buyOrders.reduce((s, o) => s + o.lockCost, 0);
    assert.ok(lock <= r.estCashAfterSell + 1e-6);
    for (const o of [...r.sellOrders, ...r.buyOrders]) assert.ok(o.shares > 0 && o.shares % 10 === 0);
    for (const o of r.sellOrders) assert.ok(o.shares <= pos[o.code]);
    const both = r.sellOrders.filter((s) => r.buyOrders.some((b) => b.code === s.code));
    assert.equal(both.length, 0);
  }
});

const ms = (s) => Date.parse(s + ":00+09:00");
const signal = (asof, a, b) => ({
  asof_date: asof, calendar: {}, tse_closed_weekdays: ["2026-12-31", "2027-01-01", "2027-01-11"],
  rebal_schedule: [
    { date: "2026-12-01", tranche: "A", signal_date: "2026-11-30" },
    { date: "2026-12-15", tranche: "B", signal_date: "2026-12-14" },
    { date: "2027-01-04", tranche: "A", signal_date: "2026-12-30" },
    { date: "2027-01-19", tranche: "B", signal_date: "2027-01-18" },
  ],
  presets: {
    A_1579: { mode: "A", tranche_a: { signal_date: a }, tranche_b: { signal_date: b }, blockers: [] },
    C_1321: { mode: "C", tranche_a: { signal_date: a }, tranche_b: null, blockers: [] },
  },
});

test("调仓日当天信号没更新：显示调仓日但未就绪（2026-12-15 的实际情况）", () => {
  const s = L.tradingStatus(signal("2026-12-14", "2026-11-30", "2026-11-16"), "A_1579", ms("2026-12-15T09:15"));
  assert.equal(s.isRebal, true);
  assert.equal(s.signalReady, false);
});

test("信号更新后就绪；C 版不在第 11 交易日调仓", () => {
  const sig = signal("2026-12-15", "2026-11-30", "2026-12-14");
  assert.equal(L.tradingStatus(sig, "A_1579", ms("2026-12-15T09:15")).signalReady, true);
  assert.equal(L.tradingStatus(sig, "C_1321", ms("2026-12-15T09:15")).isRebal, false);
});

test("年末年始：下次调仓与剩余交易日", () => {
  const s = L.tradingStatus(signal("2026-12-23", "2026-11-30", "2026-12-14"), "A_1579", ms("2026-12-23T12:00"));
  assert.equal(s.next.date, "2027-01-04");
  assert.equal(s.daysUntilNext, 6);
  assert.equal(s.behind, 0);
  const ny = L.tradingStatus(signal("2026-12-30", "2026-11-30", "2026-12-14"), "A_1579", ms("2027-01-02T12:00"));
  assert.equal(ny.isOpen, false);
  assert.equal(ny.behind, 0);
});

test("调仓日之后信号仍是旧的", () => {
  const s = L.tradingStatus(signal("2026-12-30", "2026-11-30", "2026-12-14"), "A_1579", ms("2027-01-05T10:00"));
  assert.equal(s.lastReady, false);
  assert.equal(s.behind, 2);
});

test("00:30 JST 仍按日本日期判断", () => {
  assert.equal(L.jstNow(ms("2026-12-16T00:30")).date, "2026-12-16");
  assert.equal(L.jstNow(ms("2026-12-15T08:00")).date, "2026-12-15");
});

test("换版本后遗留的持仓会被发现", () => {
  assert.deepEqual(L.strayHoldings({ 1579: 100, 1458: 0 }, ["1458", "1545", "314A"]), ["1579"]);
});
