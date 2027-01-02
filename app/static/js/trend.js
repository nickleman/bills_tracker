// Trend-line math for the monthly spend charts. Pure functions: a browser
// global (window.reportTrend) and a CommonJS module for `node --test`.
(function (root) {
  var MODES = ["off", "straight", "rolling"];

  // Chart.js style for the trend line. pointHitRadius keeps the hover target
  // usable even though the line draws no points.
  var lineStyle = {
    borderColor: "#334155", backgroundColor: "#334155", borderWidth: 2,
    pointRadius: 0, pointHoverRadius: 4, pointHitRadius: 10, tension: 0,
  };

  // Index of the first month with spend; earlier (empty) months are not fitted.
  function firstSpend(values) {
    for (var i = 0; i < values.length; i++) if (values[i] > 0) return i;
    return values.length;
  }

  function nulls(n) {
    var out = [];
    for (var i = 0; i < n; i++) out.push(null);
    return out;
  }

  // A month's spend in the given categories; kind is "paid" or "projected".
  // Credit Card comes without the bills paid by card, as they count in their own
  // category. When that category is hidden, its bills go back into Credit Card.
  function seriesValue(month, kind, keys, hidden) {
    function sum(amounts, ks) {
      return ks.reduce(function (t, k) { return t + ((amounts || {})[k] || 0); }, 0);
    }
    var value = sum(month[kind + "_by_category"], keys);
    if (keys.indexOf("credit_card") < 0) return value;
    return value + sum(month[kind + "_card_offsets"], hidden || []);
  }

  function monthValues(months, keys, hidden) {
    return months.map(function (m) {
      if (keys === null) return m.paid + m.projected;
      return seriesValue(m, "paid", keys, hidden) + seriesValue(m, "projected", keys, hidden);
    });
  }

  // Whether each month has projected spend (in the given categories), so the
  // line can be dashed over estimated months.
  function projectedFlags(months, keys, hidden) {
    return months.map(function (m) {
      if (keys === null) return m.projected > 0;
      return seriesValue(m, "projected", keys, hidden) > 0;
    });
  }

  // Least-squares straight line over the months from the first spend on.
  function linear(values) {
    var start = firstSpend(values);
    var n = values.length - start;
    if (n < 2) return null;
    var sx = 0, sy = 0, sxy = 0, sxx = 0;
    for (var x = 0; x < n; x++) {
      var y = values[start + x];
      sx += x; sy += y; sxy += x * y; sxx += x * x;
    }
    var slope = (n * sxy - sx * sy) / (n * sxx - sx * sx);
    var intercept = (sy - slope * sx) / n;
    var points = nulls(start);
    // Spending can't go negative: the drawn line stops at $0; slope stays true.
    for (var i = 0; i < n; i++) points.push(Math.max(0, intercept + slope * i));
    return { points: points, slope: slope };
  }

  // Trailing rolling mean; only full windows from the first spend on.
  function rolling(values, window) {
    var start = firstSpend(values);
    if (values.length - start < window) return null;
    var points = nulls(start + window - 1);
    for (var i = start + window - 1; i < values.length; i++) {
      var sum = 0;
      for (var j = i - window + 1; j <= i; j++) sum += values[j];
      points.push(sum / window);
    }
    return points;
  }

  function mode(stored) {
    return MODES.indexOf(stored) >= 0 ? stored : "straight";
  }

  function wholeDollars(slope) {
    return "$" + Math.round(Math.abs(slope)).toLocaleString("en-US", { maximumFractionDigits: 0 });
  }

  function slopeLabel(slope) {
    if (Math.round(Math.abs(slope)) === 0) return "Trend flat";
    return "Trend " + (slope > 0 ? "+" : "−") + wholeDollars(slope) + "/mo";
  }

  function ariaPhrase(slope) {
    if (Math.round(Math.abs(slope)) === 0) return "trend flat";
    return "trend " + (slope > 0 ? "rising" : "falling") + " about " + wholeDollars(slope) + " per month";
  }

  var api = {
    seriesValue: seriesValue,
    monthValues: monthValues,
    projectedFlags: projectedFlags,
    linear: linear,
    rolling: rolling,
    mode: mode,
    slopeLabel: slopeLabel,
    ariaPhrase: ariaPhrase,
    lineStyle: lineStyle,
  };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.reportTrend = api;
})(this);
