# Monthly spend trend line — Design (short)

**Date:** 2026-12-05 · **Size:** small change · **Issue:** #10

## Intent
On the monthly spend charts, show at a glance whether spending is going up or down across the selected months, estimates included.

## Goals
- A trend line on both monthly charts:
  - **Total monthly spend**, on Overview and Monthly spend. This replaces the disabled "Trend line (later)" checkbox.
  - **Monthly spend by category**, on Monthly spend.
- **Each month's value** is paid plus projected, so projected months count as estimates (owner's call).
  - On the category chart, the value counts only the ticked category chips. The line updates when a chip changes.
- **Two fits** (owner's call):
  - **Straight**, the default: a least-squares line across all months shown.
  - **3-mo avg:** a trailing 3-month rolling average.

## Non-goals
- Trend lines on the weekly chart, the By bill detail or the category/method charts.
- Server-side trend data, or trend data in the JSON API.

## Approaches
- **A. Calculate in the browser from the embedded monthly JSON — chosen.** The category line has to follow the chips live. The math goes in a small file tested with `node --test`.
- B. Calculate on the server. Rejected: chip toggles would need the math repeated in JS, or a round-trip on every tick.
- C. A Chart.js trendline plugin. Rejected: it only does straight lines and adds a vendored dependency.

## Claude's calls
- **Control:**
  - A small segmented control in each card header: **Trend: Off · Straight · 3-mo avg**.
  - It defaults to Straight, so the line is visible on first load.
  - The choice is kept in `localStorage` (`reports_trend`), shared by both charts.
- **Line style:**
  - 2px dark slate (`#334155`), with no point dots. It is not a category colour, and it stands out against the green bars.
  - The part of the line over months that contain projected spend is dashed, matching the dashed "projected" outline.
- **Straight line labelling:** the header legend shows the slope, e.g. `Trend +$42/mo` or `Trend −$15/mo`.
- **Tooltip:** hovering the line shows `Trend: $1,234`.
- **Leading empty months** (a custom range that starts before the first payment) are left out of the fit. They would drag the line down without saying anything about the trend.
- **Too few months:**
  - Straight needs at least 2 months with spend.
  - 3-mo avg starts at the 3rd month, because partial windows would mislead.
  - With too little data, no line is drawn.
- **Accessibility:** the canvas `aria-label` ends with the direction, e.g. "trend rising about $42 per month", when Straight is on.
- **Tests and tooling:**
  - `app/static/js/trend.js` holds pure functions, `linear(values)` and `rolling(values, window)`. The browser uses them as a global, and node loads them with `require`.
  - `tests/js/trend.test.cjs` runs with `node --test`.
  - A local pre-commit hook runs it, so CI's existing "ruff, ty, tailwind" job picks it up. The required check name stays the same.
  - pytest asserts the page markup: the control, `trend.js` being loaded, and no disabled placeholder.

## Left to the builder
- Exact markup and Tailwind classes for the segmented control, consistent with the range pills.
- How the line dataset is wired into the existing `monthly-total` and `monthly-category` builders and the chip toggle handler.
