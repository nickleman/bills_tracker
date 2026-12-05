// Draws every <canvas data-chart="<kind>" data-source="<json script id>">.
// To add a chart kind, add a builder to `builders` (returns a Chart.js config).
window.reportCharts = window.reportCharts || {};

(function () {
  var PAID = "#15803d";
  var PROJECTED = "rgba(21, 128, 61, 0.45)";
  var METHOD = "#64748b";
  var INK = "#475569";
  var GRID = "#e2e8f0";
  // Category colours come from the server (report-monthly `categories`);
  // the overview's category-bars chart looks them up by display name.
  // Names folded into Other (or unknown) fall back to Other's colour.
  var CATEGORY_COLORS = {};
  var OTHER_COLOR = METHOD;
  (function () {
    var src = document.getElementById("report-monthly");
    if (!src) return;
    JSON.parse(src.textContent).category_meta.forEach(function (c) {
      CATEGORY_COLORS[c.label] = c.color;
      if (c.category === "other") OTHER_COLOR = c.color;
    });
  })();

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
    "monthly-category": function (data) {
      var months = data.months;
      var datasets = [];
      function sum(m, field, keys) {
        return keys.reduce(function (t, k) { return t + (m[field][k] || 0); }, 0);
      }
      data.category_meta.forEach(function (c) {
        var key = c.category;
        datasets.push({ label: c.label, data: months.map(function (m) { return sum(m, "paid_by_category", c.keys); }),
          backgroundColor: c.color, borderColor: "#fff", borderWidth: 2, borderSkipped: false, stack: "s", categoryKey: key });
        datasets.push({ label: c.label + " (projected)",
          data: months.map(function (m) { return sum(m, "projected_by_category", c.keys); }),
          backgroundColor: hexAlpha(c.color, 0.45), borderWidth: 0, borderSkipped: false, stack: "s",
          dashedOutline: true, outlineColor: c.color, categoryKey: key });
      });
      var cfg = {
        type: "bar",
        data: { labels: months.map(function (m) { return m.label; }), datasets: datasets },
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
    "bill-line": function (data) {
      var months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
      var labels = data.points.map(function (p) {
        var d = p.date.split("-");
        return months[Number(d[1]) - 1] + " " + Number(d[2]) + ", " + d[0];
      });
      var datasets = [{
        label: "Paid", data: data.points.map(function (p) { return p.amount; }),
        borderColor: PAID, backgroundColor: PAID, borderWidth: 2, pointRadius: 8, pointHoverRadius: 9,
        pointBorderColor: "#fff", pointBorderWidth: 2, tension: 0,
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
        rows.map(function (r) { return CATEGORY_COLORS[r.name] || OTHER_COLOR; }), dollars);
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

  // Category chips: toggle both the paid and projected dataset of a category.
  function applyChip(box) {
    var chart = window.reportCharts[box.dataset.chartId];
    if (!chart) return;
    chart.data.datasets.forEach(function (ds, i) {
      if (ds.categoryKey === box.dataset.toggleDataset) {
        chart.setDatasetVisibility(i, box.checked);
      }
    });
    chart.update();
  }
  document.querySelectorAll("input[data-toggle-dataset]").forEach(function (box) {
    box.addEventListener("change", function () { applyChip(box); });
    // Browser form restore can leave a box unticked on load; sync the chart to it.
    if (!box.checked) applyChip(box);
  });
})();
