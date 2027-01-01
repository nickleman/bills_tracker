const test = require("node:test");
const assert = require("node:assert/strict");
const t = require("../../app/static/js/trend.js");

function round(v) {
  return Array.isArray(v) ? v.map(round) : v === null ? null : Math.round(v * 100) / 100;
}

test("linear fits a straight line", () => {
  const r = t.linear([100, 200, 300]);
  assert.equal(r.slope, 100);
  assert.deepEqual(round(r.points), [100, 200, 300]);
});

test("linear skips leading zero months", () => {
  const r = t.linear([0, 0, 100, 300]);
  assert.deepEqual(round(r.points), [null, null, 100, 300]);
  assert.equal(r.slope, 200);
});

test("linear keeps zero months after the first spend", () => {
  assert.equal(round(t.linear([300, 0, 300]).slope), 0);
});

test("linear needs two included months", () => {
  assert.equal(t.linear([0, 0, 50]), null);
  assert.equal(t.linear([0, 0, 0]), null);
  assert.equal(t.linear([]), null);
});

test("rolling trailing 3-month average", () => {
  assert.deepEqual(round(t.rolling([0, 30, 60, 90, 120], 3)), [null, null, null, 60, 90]);
});

test("rolling needs a full window", () => {
  assert.equal(t.rolling([0, 10, 20], 3), null);
  assert.equal(t.rolling([0, 0, 0, 0], 3), null);
});

test("monthValues total and by category", () => {
  const months = [
    { paid: 10, projected: 5, paid_by_category: { a: 4, b: 6 }, projected_by_category: { a: 5 } },
    { paid: 0, projected: 7, paid_by_category: {}, projected_by_category: { b: 7 } },
  ];
  assert.deepEqual(t.monthValues(months, null), [15, 7]);
  assert.deepEqual(t.monthValues(months, ["a"]), [9, 0]);
  assert.deepEqual(t.monthValues(months, ["a", "b"]), [15, 7]);
  assert.deepEqual(t.monthValues(months, []), [0, 0]);
});

test("mode defaults to straight", () => {
  assert.equal(t.mode("off"), "off");
  assert.equal(t.mode("rolling"), "rolling");
  assert.equal(t.mode("straight"), "straight");
  assert.equal(t.mode(null), "straight");
  assert.equal(t.mode("banana"), "straight");
});

test("slope label and aria phrase", () => {
  assert.equal(t.slopeLabel(42.4), "Trend +$42/mo");
  assert.equal(t.slopeLabel(-15.2), "Trend −$15/mo");
  assert.equal(t.slopeLabel(0.3), "Trend flat");
  assert.equal(t.slopeLabel(1234.6), "Trend +$1,235/mo");
  assert.equal(t.ariaPhrase(42.4), "trend rising about $42 per month");
  assert.equal(t.ariaPhrase(-15.2), "trend falling about $15 per month");
  assert.equal(t.ariaPhrase(-0.4), "trend flat");
});

test("line style keeps the thin line hoverable", () => {
  assert.equal(t.lineStyle.pointRadius, 0);
  assert.equal(t.lineStyle.borderWidth, 2);
  assert.equal(t.lineStyle.borderColor, "#334155");
  assert.ok(t.lineStyle.pointHitRadius >= 8);
});

test("projectedFlags marks months with projected spend", () => {
  const months = [
    { projected: 0, projected_by_category: {} },
    { projected: 7, projected_by_category: { b: 7 } },
    { projected: 5, projected_by_category: { a: 5 } },
  ];
  assert.deepEqual(t.projectedFlags(months, null), [false, true, true]);
  assert.deepEqual(t.projectedFlags(months, ["a"]), [false, false, true]);
  assert.deepEqual(t.projectedFlags(months, []), [false, false, false]);
});

test("negative months: refunds count after the first spend, not before", () => {
  assert.equal(round(t.linear([10, -10, 10]).slope), 0);
  assert.equal(t.linear([0, -10, 10]), null);
});

test("rolling with fewer months than the window", () => {
  assert.equal(t.rolling([5, 5], 3), null);
});

test("linear line stops at $0 but keeps the true slope", () => {
  const r = t.linear([1000, 0, 0, 0]);
  assert.ok(r.slope < 0);
  assert.ok(r.points.every((p) => p >= 0));
  assert.equal(r.points[3], 0);
});

const cardMonth = {
  paid: 500, projected: 20,
  paid_by_category: { credit_card: 380, utilities: 120 },
  paid_card_offsets: { utilities: 120 },
  projected_by_category: { credit_card: 0, utilities: 20 },
  projected_card_offsets: { utilities: 20 },
};

test("seriesValue puts a hidden category's bills back into credit card", () => {
  assert.equal(t.seriesValue(cardMonth, "paid", ["credit_card"], []), 380);
  assert.equal(t.seriesValue(cardMonth, "paid", ["credit_card"], ["utilities"]), 500);
  assert.equal(t.seriesValue(cardMonth, "projected", ["credit_card"], ["utilities"]), 20);
  assert.equal(t.seriesValue(cardMonth, "paid", ["utilities"], ["credit_card"]), 120);
});

test("seriesValue follows credit card when it is folded into Other", () => {
  assert.equal(t.seriesValue(cardMonth, "paid", ["other", "credit_card"], ["utilities"]), 500);
});

test("trend values and dashes count hidden categories' bills as credit card", () => {
  assert.deepEqual(t.monthValues([cardMonth], ["credit_card"], ["utilities"]), [520]);
  assert.deepEqual(t.projectedFlags([cardMonth], ["credit_card"], []), [false]);
  assert.deepEqual(t.projectedFlags([cardMonth], ["credit_card"], ["utilities"]), [true]);
});
