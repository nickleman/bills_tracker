const test = require("node:test");
const assert = require("node:assert/strict");
const f = require("../../app/static/js/payment-form.js");

const start = { account: "", method: "cash" };
const types = { chk: "bank", visa: "credit_card", mc: "credit_card" };
const untouched = { account: false, method: false };
const pick = (defaults, touched = untouched, current = start) =>
  f.forBill(defaults, current, touched, start, types);
const account = (id, method, touched = untouched) =>
  f.forAccount({ account: id, method }, touched, start, types);

test("a bill fills in its account and autopay method", () => {
  assert.deepEqual(pick({ account: "chk", method: "paypal_venmo" }), { account: "chk", method: "paypal_venmo" });
});

test("a card account selects Credit Card when the bill has no method", () => {
  assert.deepEqual(pick({ account: "visa", method: "" }), { account: "visa", method: "card" });
});

test("a bill without defaults goes back to the starting values", () => {
  const before = { account: "visa", method: "card" };
  assert.deepEqual(pick({ account: "", method: "" }, untouched, before), start);
  assert.deepEqual(pick(undefined, untouched, before), start);
});

test("never overwrites what the person picked", () => {
  const mine = { account: "mc", method: "other" };
  const defaults = { account: "chk", method: "check" };
  assert.deepEqual(pick(defaults, { account: true, method: true }, mine), mine);
  assert.deepEqual(pick(defaults, { account: true, method: false }, { account: "mc", method: "card" }),
    { account: "mc", method: "card" });
  assert.deepEqual(pick(defaults, { account: false, method: true }, mine), { account: "chk", method: "other" });
});

test("choosing an account adjusts only a method that doesn't fit", () => {
  assert.equal(account("visa", "cash"), "card");
  assert.equal(account("visa", "paypal_venmo"), "paypal_venmo");
  assert.equal(account("chk", "card"), "cash");
  assert.equal(account("chk", "check"), "check");
  assert.equal(account("", "card"), "card");
  assert.equal(account("visa", "check", { account: true, method: true }), "check");
});

const pickedMethod = { account: false, method: true };

test("a filled-in account gives way to a method the person picked", () => {
  const visa = { account: "visa", method: "" }, chk = { account: "chk", method: "" };
  assert.deepEqual(pick(chk, pickedMethod, { account: "", method: "card" }), { account: "", method: "card" });
  assert.equal(f.forMethod(chk, { account: "chk", method: "card" }, pickedMethod, start, types), "");
  assert.equal(f.forMethod(visa, { account: "visa", method: "check" }, pickedMethod, start, types), "");
});

test("the filled-in account comes back when the method fits again", () => {
  const chk = { account: "chk", method: "" };
  assert.equal(f.forMethod(chk, { account: "", method: "check" }, pickedMethod, start, types), "chk");
  assert.equal(f.forMethod(undefined, { account: "", method: "check" }, pickedMethod, start, types), "");
});

test("choosing a method never changes an account the person picked", () => {
  const both = { account: true, method: true };
  assert.equal(f.forMethod({ account: "visa" }, { account: "chk", method: "card" }, both, start, types), "chk");
});
