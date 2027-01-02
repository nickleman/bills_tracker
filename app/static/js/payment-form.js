// Fills in the account and payment method on the Record Payment form. The rules
// are pure functions: a browser global and a CommonJS module for `node --test`.
(function (root) {
  var CARD_METHODS = ["card", "paypal_venmo", "other"];

  // The method, changed only if it doesn't go with the account's type.
  function fit(type, method, start) {
    if (type === "credit_card") return CARD_METHODS.indexOf(method) >= 0 ? method : "card";
    return type && method === "card" ? start.method : method;
  }

  // Field values after choosing a bill. `touched` marks what the person picked.
  function forBill(defaults, current, touched, start, types) {
    defaults = defaults || {};
    var account = touched.account ? current.account : defaults.account || start.account;
    var method = touched.method ? current.method
      : fit(types[account], defaults.method || start.method, start);
    return { account: account, method: method };
  }

  // The method after choosing an account.
  function forAccount(current, touched, start, types) {
    return touched.method ? current.method : fit(types[current.account], current.method, start);
  }

  if (typeof module === "object" && module.exports) {
    module.exports = { forBill: forBill, forAccount: forAccount };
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
  method.addEventListener("change", function () { touched.method = true; });
  if (account) account.addEventListener("change", function () {
    touched.account = true;
    method.value = forAccount(current(), touched, start, types);
  });
  if (bill.value) applyBill();
})(this);
