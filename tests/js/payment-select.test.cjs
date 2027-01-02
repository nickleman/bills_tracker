const test = require("node:test");
const assert = require("node:assert");
const s = require("../../app/static/js/payment-select.js");

test("ticking and unticking keeps the other payments", () => {
  assert.deepEqual(s.change(["a"], ["b", "c"], true), ["a", "b", "c"]);
  assert.deepEqual(s.change(["a", "b"], ["b", "c"], true), ["a", "b", "c"]);
  assert.deepEqual(s.change(["a", "b", "c"], ["a", "c"], false), ["b"]);
});

test("the header box shows none, some or all of the page", () => {
  assert.equal(s.pageState(["z"], ["a", "b"]), "none");
  assert.equal(s.pageState(["a", "z"], ["a", "b"]), "some");
  assert.equal(s.pageState(["a", "b", "z"], ["a", "b"]), "all");
  assert.equal(s.pageState([], []), "none");
});

test("a selection belongs to one search and filter", () => {
  const saved = s.save("?q=ally", ["a"]);
  assert.deepEqual(s.load(saved, "?q=ally"), ["a"]);
  assert.deepEqual(s.load(saved, "?q=chase"), []);
  assert.deepEqual(s.load(saved, ""), []);
});

test("missing or damaged storage is an empty selection", () => {
  for (const bad of [null, "", "{", "null", "[]", '{"filter":"","ids":"x"}']) {
    assert.deepEqual(s.load(bad, ""), []);
  }
});
