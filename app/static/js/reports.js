// Draws every <canvas data-chart="<kind>" data-source="<json script id>">.
// To add a chart kind, add a builder to `builders` (returns a Chart.js config).
window.reportCharts = window.reportCharts || {};

(function () {
  var PAID = "#15803d";
  var PROJECTED = "rgba(21, 128, 61, 0.45)";
  var METHOD = "#64748b";
  var INK = "#475569";
  var GRID = "#e2e8f0";

  function hexAlpha(hex, a) {
    var n = parseInt(hex.slice(1), 16);
    return "rgba(" + (n >> 16) + ", " + ((n >> 8) & 255) + ", " + (n & 255) + ", " + a + ")";
  }
  function dollars(v) {
    return "$" + Number(v).toLocaleString("en-US", { maximumFractionDigits: 0 });
  }
  function money(v) {
    return "$" + Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function baseOptions(horizontal, valueFmt) {
    var valueAxis = { beginAtZero: true, grid: { color: GRID }, border: { display: false },
                      ticks: { color: INK, callback: valueFmt } };
    var labelAxis = { grid: { display: false }, ticks: { color: INK } };
    return {
      indexAxis: horizontal ? "y" : "x",
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: function (c) {
          return " " + (c.dataset.label ? c.dataset.label + ": " : "") + valueFmt(c.parsed[horizontal ? "x" : "y"]);
        } } },
      },
      scales: horizontal ? { x: valueAxis, y: labelAxis } : { x: labelAxis, y: valueAxis },
    };
  }

  // Pixels across the chart per label: how much room each bar or point has.
  function slot(c) {
    var area = c.chart.chartArea;
    return area ? (area.right - area.left) / Math.max(1, c.chart.data.labels.length) : Infinity;
  }
  // The white gap around bars, thinner when a long range leaves them little room.
  function barGap(c) { return Math.min(2, slot(c) / 12); }

  function bars(horizontal, labels, values, colors, valueFmt) {
    return {
      type: "bar",
      data: { labels: labels, datasets: [{
        data: values, backgroundColor: colors, borderRadius: 4, borderSkipped: false,
        maxBarThickness: 28,
      }] },
      options: baseOptions(horizontal, valueFmt),
    };
  }

  // Chart.js bars ignore borderDash, so datasets flagged `dashedOutline: true`
  // get a dashed rectangle stroked around each non-empty bar. Pass in `plugins`.
  var dashedOutlinePlugin = {
    id: "dashedOutline",
    afterDatasetsDraw: function (chart) {
      var ctx = chart.ctx;
      chart.data.datasets.forEach(function (ds, i) {
        if (!ds.dashedOutline || !chart.isDatasetVisible(i)) return;
        chart.getDatasetMeta(i).data.forEach(function (bar) {
          var p = bar.getProps(["x", "y", "base", "width"], true);
          var h = p.base - p.y;
          if (Math.abs(h) < 1) return;
          ctx.save();
          ctx.setLineDash([4, 3]);
          ctx.lineWidth = 1.5;
          ctx.strokeStyle = ds.outlineColor || PAID;
          ctx.strokeRect(p.x - p.width / 2, p.y, p.width, h);
          ctx.restore();
        });
      });
    },
  };

  var TREND_KEY = "reports_trend";

  // Line dataset for the trend; its data is filled by refreshTrend. Its own
  // stack keeps it off the stacked bars, and order -1 draws it on top.
  // `dashed` (one flag per month) is refreshed with the data by refreshTrend.
  function trendDataset() {
    var ds = Object.assign({
      type: "line", label: "Trend", trend: true, data: [], dashed: [], stack: "trend", order: -1,
      spanGaps: false,
    }, window.reportTrend.lineStyle);
    ds.segment = { borderDash: function (c) { return ds.dashed[c.p1DataIndex] ? [6, 4] : undefined; } };
    return ds;
  }

  var builders = {
    "monthly-total": function (data) {
      var months = data.months;
      var top = { topLeft: 4, topRight: 4, bottomLeft: 0, bottomRight: 0 };
      var flat = { topLeft: 0, topRight: 0, bottomLeft: 0, bottomRight: 0 };
      var cfg = {
        type: "bar",
        data: {
          labels: months.map(function (m) { return m.label; }),
          datasets: [
            { label: "Paid", data: months.map(function (m) { return m.paid; }),
              backgroundColor: PAID, borderColor: "#fff", borderWidth: barGap, borderSkipped: false,
              // Only the topmost non-zero segment gets rounded corners.
              borderRadius: function (c) { return months[c.dataIndex].projected > 0 ? flat : top; } },
            { label: "Projected", data: months.map(function (m) { return m.projected; }),
              backgroundColor: PROJECTED, borderWidth: 0, borderRadius: top, borderSkipped: false,
              dashedOutline: true },
            trendDataset(),
          ],
        },
        options: baseOptions(false, dollars),
        plugins: [dashedOutlinePlugin],
        trendKeys: "total",
      };
      cfg.options.scales.x.stacked = true;
      cfg.options.scales.y.stacked = true;
      cfg.options.plugins.tooltip.filter = function (item) { return item.parsed.y !== 0; };
      cfg.options.plugins.tooltip.callbacks.label = function (c) {
        return " " + c.dataset.label + ": " + money(c.parsed.y);
      };
      return cfg;
    },
    "monthly-category": function (data) {
      var months = data.months;
      var datasets = [];
      function values(kind, keys) {
        return months.map(function (m) { return window.reportTrend.seriesValue(m, kind, keys, []); });
      }
      data.category_meta.forEach(function (c) {
        var key = c.category;
        datasets.push({ label: c.label, data: values("paid", c.keys), keys: c.keys, kind: "paid",
          backgroundColor: c.color, borderColor: "#fff", borderWidth: barGap, borderSkipped: false, stack: "s", categoryKey: key });
        datasets.push({ label: c.label + " (projected)",
          data: values("projected", c.keys), keys: c.keys, kind: "projected",
          backgroundColor: hexAlpha(c.color, 0.45), borderWidth: 0, borderSkipped: false, stack: "s",
          dashedOutline: true, outlineColor: c.color, categoryKey: key });
      });
      datasets.push(trendDataset());
      var cfg = {
        type: "bar",
        data: { labels: months.map(function (m) { return m.label; }), datasets: datasets },
        options: baseOptions(false, dollars),
        plugins: [dashedOutlinePlugin],
        trendKeys: "category",
      };
      cfg.options.scales.x.stacked = true;
      cfg.options.scales.y.stacked = true;
      cfg.options.plugins.tooltip.filter = function (item) { return item.parsed.y !== 0; };
      cfg.options.plugins.tooltip.callbacks.label = function (c) {
        return " " + c.dataset.label + ": " + money(c.parsed.y);
      };
      return cfg;
    },
    "bill-line": function (data) {
      var months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
      var labels = data.points.map(function (p) {
        var d = p.date.split("-");
        return months[Number(d[1]) - 1] + " " + Number(d[2]) + ", " + d[0];
      });
      var datasets = [{
        label: "Paid", data: data.points.map(function (p) { return p.amount; }),
        borderColor: PAID, backgroundColor: PAID, borderWidth: 2, pointHoverRadius: 9, pointBorderColor: "#fff",
        pointRadius: function (c) { return Math.max(2, Math.min(8, slot(c) / 2)); },
        pointBorderWidth: function (c) { return slot(c) < 8 ? 0 : 2; }, tension: 0,
      }];
      if (data.average !== null && data.points.length > 1) {
        datasets.push({
          label: "Average", data: data.points.map(function () { return data.average; }),
          borderColor: METHOD, borderWidth: 1.5, borderDash: [4, 4], pointRadius: 0, pointHoverRadius: 0,
        });
      }
      var cfg = {
        type: "line",
        data: { labels: labels, datasets: datasets },
        options: baseOptions(false, dollars),
      };
      cfg.options.interaction = { mode: "nearest", intersect: false, axis: "x" };
      cfg.options.plugins.tooltip.callbacks.label = function (c) {
        return " " + c.dataset.label + ": " + money(c.parsed.y);
      };
      return cfg;
    },
    "category-bars": function (data) {
      var rows = data.category_totals;
      return bars(true, rows.map(function (r) { return r.name; }),
        rows.map(function (r) { return r.amount; }),
        rows.map(function (r) { return r.color; }), dollars);
    },
    "weekly": function (data) {
      return bars(false, data.weekly.map(function (w) { return w.label; }),
        data.weekly.map(function (w) { return w.total; }), PAID, dollars);
    },
    "methods": function (data) {
      return bars(true, data.methods.map(function (m) { return m.name; }),
        data.methods.map(function (m) { return m.count; }), METHOD,
        function (v) { return Number(v).toLocaleString("en-US"); });
    },
  };

  // Charts with a trend line: canvas id -> { keys: "total"|"category", monthly }.
  var trendInfo = {};

  function draw(canvas) {
    var build = builders[canvas.dataset.chart];
    var source = document.getElementById(canvas.dataset.source);
    if (!build || !source || window.reportCharts[canvas.id]) return;
    var data = JSON.parse(source.textContent);
    var cfg = build(data);
    if (cfg.trendKeys) trendInfo[canvas.id] = { keys: cfg.trendKeys, monthly: data };
    var scroller = canvas.closest("[data-chart-scroll]");
    var scrolls = scroller && scroller.scrollWidth > scroller.clientWidth;
    // A scrolling chart opens on the latest months, so put the dollar axis there.
    if (scrolls) cfg.options.scales.y.position = "right";
    window.reportCharts[canvas.id] = new Chart(canvas, cfg);
    if (scrolls) {
      scroller.scrollLeft = scroller.scrollWidth;
      var hint = scroller.parentElement.querySelector("[data-chart-scroll-hint]");
      if (hint) hint.hidden = false;
    }
  }

  document.querySelectorAll("canvas[data-chart]").forEach(draw);

  // ---- Trend line -------------------------------------------------------
  var T = window.reportTrend;

  function trendMode() {
    try { return T.mode(window.localStorage.getItem(TREND_KEY)); } catch (e) { return T.mode(null); }
  }

  // Category keys of the ticked and unticked chips; shown is null for the total chart.
  function chipKeys(chart, info) {
    if (info.keys === "total") return { shown: null, hidden: [] };
    var shown = [], hidden = [];
    info.monthly.category_meta.forEach(function (c) {
      var box = document.querySelector('input[data-toggle-dataset="' + c.category +
        '"][data-chart-id="' + chart.canvas.id + '"]');
      if (!box || box.checked) shown = shown.concat(c.keys);
      else hidden = hidden.concat(c.keys);
    });
    return { shown: shown, hidden: hidden };
  }

  function refreshTrend(chart) {
    var info = trendInfo[chart.canvas.id];
    if (!info) return chart.update();
    var mode = trendMode();
    var months = info.monthly.months;
    var keys = chipKeys(chart, info);
    var values = T.monthValues(months, keys.shown, keys.hidden);
    var dashed = T.projectedFlags(months, keys.shown, keys.hidden);
    var fit = mode === "straight" ? T.linear(values) : null;
    var points = mode === "straight" ? (fit && fit.points) : mode === "rolling" ? T.rolling(values, 3) : null;
    chart.data.datasets.forEach(function (ds) {
      if (ds.trend) { ds.data = points || []; ds.dashed = dashed; }
      // Hiding a category changes Credit Card, so the bars are worked out again too.
      if (ds.kind) ds.data = months.map(function (m) { return T.seriesValue(m, ds.kind, ds.keys, keys.hidden); });
    });

    var canvas = chart.canvas;
    if (canvas.dataset.baseLabel === undefined) canvas.dataset.baseLabel = canvas.getAttribute("aria-label") || "";
    var label = document.querySelector('[data-trend-label="' + canvas.id + '"]');
    if (label) label.textContent = fit ? T.slopeLabel(fit.slope) : "";
    canvas.setAttribute("aria-label", fit ? canvas.dataset.baseLabel + ", " + T.ariaPhrase(fit.slope) : canvas.dataset.baseLabel);
    chart.update();
  }

  function trendCharts() {
    return Object.keys(trendInfo).map(function (id) { return window.reportCharts[id]; });
  }

  function syncTrendControls() {
    var mode = trendMode();
    document.querySelectorAll("[data-trend-control] [data-trend-mode]").forEach(function (b) {
      b.setAttribute("aria-pressed", b.dataset.trendMode === mode ? "true" : "false");
    });
  }

  document.querySelectorAll("[data-trend-control] [data-trend-mode]").forEach(function (b) {
    b.addEventListener("click", function () {
      try { window.localStorage.setItem(TREND_KEY, b.dataset.trendMode); } catch (e) { /* private mode */ }
      syncTrendControls();
      trendCharts().forEach(refreshTrend);
    });
  });
  syncTrendControls();
  trendCharts().forEach(refreshTrend);

  // Category chips: toggle both the paid and projected dataset of a category.
  function applyChip(box) {
    var chart = window.reportCharts[box.dataset.chartId];
    if (!chart) return;
    chart.data.datasets.forEach(function (ds, i) {
      if (ds.categoryKey === box.dataset.toggleDataset) {
        chart.setDatasetVisibility(i, box.checked);
      }
    });
    refreshTrend(chart);
  }
  document.querySelectorAll("input[data-toggle-dataset]").forEach(function (box) {
    box.addEventListener("change", function () { applyChip(box); });
    // Browser form restore can leave a box unticked on load; sync the chart to it.
    if (!box.checked) applyChip(box);
  });
})();
