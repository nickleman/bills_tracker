// Fills in the account and payment method on the Record Payment form. The rules
// are pure functions: a browser global and a CommonJS module for `node --test`.
(function (root) {
  var CARD_METHODS = ["card", "paypal_venmo", "other"];

  // Whether a method goes with an account's type; no account goes with any.
  function goes(type, method) {
    if (type === "credit_card") return CARD_METHODS.indexOf(method) >= 0;
    return !type || method !== "card";
  }

  // The method, changed only if it doesn't go with the account's type.
  function fit(type, method, start) {
    if (goes(type, method)) return method;
    return type === "credit_card" ? "card" : start.method;
  }

  // Field values after choosing a bill. `touched` marks what the person picked.
  function forBill(defaults, current, touched, start, types) {
    defaults = defaults || {};
    var account = touched.account ? current.account : defaults.account || start.account;
    if (touched.method) {
      return { account: forMethod(defaults, current, touched, start, types), method: current.method };
    }
    return { account: account, method: fit(types[account], defaults.method || start.method, start) };
  }

  // The account after choosing a method: one that was only filled in gives way
  // to a method it doesn't go with, and comes back when they fit again.
  function forMethod(defaults, current, touched, start, types) {
    if (touched.account) return current.account;
    var account = (defaults && defaults.account) || start.account;
    return goes(types[account], current.method) ? account : start.account;
  }

  // The method after choosing an account.
  function forAccount(current, touched, start, types) {
    return touched.method ? current.method : fit(types[current.account], current.method, start);
  }

  if (typeof module === "object" && module.exports) {
    module.exports = { forBill: forBill, forMethod: forMethod, forAccount: forAccount };
    return;
  }

  var bill = document.getElementById("bill_id");
  var account = document.getElementById("account_id");
  var method = document.getElementById("payment_method");
  var source = document.getElementById("bill-defaults");
  if (!bill || !method || !source) return;
  var defaults = JSON.parse(source.textContent);
  var types = {};
  if (account) Array.from(account.options).forEach(function (o) { types[o.value] = o.dataset.type; });
  var start = { account: "", method: method.options[0].value };
  // A form shown again after an error holds the person's own choices.
  var kept = source.dataset.keep === "true";
  var touched = { account: kept, method: kept };

  function current() { return { account: account ? account.value : "", method: method.value }; }
  function applyBill() {
    var next = forBill(defaults[bill.value], current(), touched, start, types);
    if (account) account.value = next.account;
    method.value = next.method;
  }
  bill.addEventListener("change", applyBill);
  method.addEventListener("change", function () {
    touched.method = true;
    if (account) account.value = forMethod(defaults[bill.value], current(), touched, start, types);
  });
  if (account) account.addEventListener("change", function () {
    touched.account = true;
    method.value = forAccount(current(), touched, start, types);
  });
  if (bill.value) applyBill();
})(this);
