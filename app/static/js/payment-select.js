// Remembers which payments are ticked while the list is sorted and paged. The
// rules are pure functions: a browser global and a CommonJS module for `node --test`.
(function (root) {
  var KEY = "payment-selection";

  // The selection after ticking or unticking some payments.
  function change(ids, changed, on) {
    var rest = ids.filter(function (id) { return changed.indexOf(id) < 0; });
    if (!on) return rest;
    return ids.concat(changed.filter(function (id) { return ids.indexOf(id) < 0; }));
  }

  // Whether none, some or all of the payments on the page are selected.
  function pageState(ids, page) {
    var n = page.filter(function (id) { return ids.indexOf(id) >= 0; }).length;
    return n === 0 ? "none" : n === page.length ? "all" : "some";
  }

  function save(filter, ids) { return JSON.stringify({ filter: filter, ids: ids }); }

  // A selection only counts for the search and filter it was made in.
  function load(text, filter) {
    try {
      var saved = JSON.parse(text);
      return saved && saved.filter === filter && Array.isArray(saved.ids) ? saved.ids : [];
    } catch (e) {
      return [];
    }
  }

  if (typeof module === "object" && module.exports) {
    module.exports = { change: change, pageState: pageState, save: save, load: load };
    return;
  }

  var table = document.getElementById("payment-table");
  if (!table) return;
  var filter = null;
  var ids = [];

  // Storage can be blocked; the selection then lasts until the page is left.
  function store() { try { sessionStorage.setItem(KEY, save(filter, ids)); } catch (e) { /* blocked */ } }
  function stored() { try { return sessionStorage.getItem(KEY); } catch (e) { return null; } }

  function rows() { return Array.from(table.querySelectorAll("[data-select]:not([data-select=page])")); }
  function idOf(box) { return box.dataset.select; }

  function render() {
    var boxes = rows();
    boxes.forEach(function (box) {
      box.checked = ids.indexOf(idOf(box)) >= 0;
      box.disabled = false;
    });
    var head = table.querySelector("[data-select=page]");
    if (head) {
      var state = pageState(ids, boxes.map(idOf));
      head.checked = state === "all";
      head.indeterminate = state === "some";
      head.disabled = false;
    }
    var tool = document.getElementById("set-account");
    if (!tool) return;
    tool.toggleAttribute("data-active", ids.length > 0);
    var label = tool.querySelector("[data-scope]");
    label.textContent = ids.length ? ids.length + " selected" : label.dataset.scope;
    tool.querySelector("[data-clear]").hidden = !ids.length;
    var form = tool.querySelector("form");
    form.method = ids.length ? "post" : "get";
    form.action = ids.length ? form.dataset.review : form.dataset.all;
    form.elements.ids.value = ids.join(",");
    form.elements.ids.disabled = !ids.length;
  }

  function set(next) { ids = next; store(); render(); }

  // After the list is loaded or replaced. No results means no marker, and so a new filter.
  function refresh() {
    var marker = table.querySelector("[data-filter]");
    var now = marker ? marker.dataset.filter : null;
    if (filter === null && now !== null) ids = load(stored(), now);
    else if (now !== filter) ids = [];
    filter = now;
    store();
    render();
  }

  table.addEventListener("change", function (e) {
    var which = e.target.dataset.select;
    if (!which) return;
    set(change(ids, which === "page" ? rows().map(idOf) : [which], e.target.checked));
  });
  table.addEventListener("click", function (e) {
    if (e.target.closest("[data-clear]")) set([]);
  });
  table.addEventListener("submit", function (e) {
    var id = e.target.dataset.delete;
    if (id && !e.defaultPrevented) set(change(ids, [id], false));
  });
  table.addEventListener("htmx:afterSwap", refresh);
  refresh();
})(this);
