// Draws every <canvas data-chart="<kind>" data-source="<json script id>">.
// To add a chart kind, add a builder to `builders` (returns a Chart.js config).
window.reportCharts = window.reportCharts || {};

(function () {
  var PAID = "#15803d";
  var PROJECTED = "rgba(21, 128, 61, 0.45)";
  var METHOD = "#64748b";
  var INK = "#475569";
  var GRID = "#e2e8f0";
  var CATEGORY_COLORS = {
    Rent: "#257de0", Loan: "#f2a600", Utilities: "#f47230",
    Insurance: "#00b894", Subscription: "#ee7fac", Other: "#008a17",
  };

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
          ctx.strokeStyle = PAID;
          ctx.strokeRect(p.x - p.width / 2, p.y, p.width, h);
          ctx.restore();
        });
      });
    },
  };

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
              backgroundColor: PAID, borderColor: "#fff", borderWidth: 2, borderSkipped: false,
              // Only the topmost non-zero segment gets rounded corners.
              borderRadius: function (c) { return months[c.dataIndex].projected > 0 ? flat : top; } },
            { label: "Projected", data: months.map(function (m) { return m.projected; }),
              backgroundColor: PROJECTED, borderWidth: 0, borderRadius: top, borderSkipped: false,
              dashedOutline: true },
          ],
        },
        options: baseOptions(false, dollars),
        plugins: [dashedOutlinePlugin],
      };
      cfg.options.scales.x.stacked = true;
      cfg.options.scales.y.stacked = true;
      cfg.options.plugins.tooltip.filter = function (item) { return item.parsed.y !== 0; };
      cfg.options.plugins.tooltip.callbacks.label = function (c) {
        return " " + c.dataset.label + ": " + money(c.parsed.y);
      };
      return cfg;
    },
    "category-bars": function (data) {
      var rows = data.category_totals;
      return bars(true, rows.map(function (r) { return r.name; }),
        rows.map(function (r) { return r.amount; }),
        rows.map(function (r) { return CATEGORY_COLORS[r.name] || METHOD; }), dollars);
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

  function draw(canvas) {
    var build = builders[canvas.dataset.chart];
    var source = document.getElementById(canvas.dataset.source);
    if (!build || !source || window.reportCharts[canvas.id]) return;
    var data = JSON.parse(source.textContent);
    window.reportCharts[canvas.id] = new Chart(canvas, build(data));
  }

  document.querySelectorAll("canvas[data-chart]").forEach(draw);
})();
