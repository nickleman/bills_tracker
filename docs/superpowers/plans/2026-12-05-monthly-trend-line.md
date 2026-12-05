# Monthly Spend Trend Line Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a switchable trend line (Off / Straight / 3-mo avg) to the Total monthly spend and Monthly spend by category charts.

**Architecture:** Pure trend math lives in `app/static/js/trend.js`. It is a browser global (`window.reportTrend`) and a CommonJS module, unit-tested with `node --test` and run as a pre-commit hook, so CI runs it too. `reports.js` adds a `type: "line"` dataset to the two bar builders and recomputes it from the embedded monthly JSON when the mode or a category chip changes. A Jinja partial renders the segmented control.

**Tech Stack:** Chart.js 4.6.2 (vendored), vanilla JS (ES5 style, matching `reports.js`), Node 26 `node:test` locally (CI uses the runner's preinstalled node), Jinja2, Tailwind v4, pytest.

**Spec:** `docs/superpowers/specs/2026-12-05-monthly-trend-line-design.md`

## Global Constraints

- **Month value:** paid + projected. On the category chart, sum `paid_by_category` + `projected_by_category` over the keys of **ticked** categories only.
- **Modes:** `"off" | "straight" | "rolling"`, default `"straight"`. Stored in `localStorage` key `reports_trend`, shared by both charts. Any other stored value means `"straight"`.
- **Control copy:**
  - Group label "Trend line".
  - Buttons: `Off`, `Straight`, `3-mo avg`.
  - Pressed state via `aria-pressed`.
- **Straight fit:**
  - Least squares over the included months.
  - Needs ≥ 2 included months, otherwise no line.
- **Rolling:**
  - Trailing 3-month mean.
  - `null` for the first 2 included months.
  - Needs ≥ 3 included months, otherwise no line.
- **Included months:** from the first month whose value is > 0 through the last month. Leading zero months are excluded and get `null`.
- **Line style:**
  - `borderColor: "#334155"`, `borderWidth: 2`, `pointRadius: 0`, `pointHoverRadius: 4`.
  - Segments ending on a month with `projected > 0` use `borderDash: [6, 4]`.
  - Dataset label `"Trend"`, so the tooltip reads ` Trend: $1,234.00` through the existing `money` callback.
- **Slope label, shown only in Straight mode:**
  - `Trend +$42/mo` or `Trend −$15/mo`. The minus is U+2212.
  - When the slope rounds to $0, the label is `Trend flat`.
  - Empty in other modes or with no line.
- **Canvas `aria-label`:**
  - In Straight mode, append `, trend rising about $42 per month`, `, trend falling about $15 per month`, or `, trend flat` to the server-rendered label.
  - Otherwise, restore the server-rendered label.
- No server-side or API changes. No trend on any other chart.
- The CI job name `ruff, ty, tailwind` must not change, because it is a required check.

## Review Focus

1. **The line must not stack on the bars.** Both charts use `scales.y.stacked = true`. The trend dataset must have its own `stack: "trend"` and draw on top (`order: -1`). Otherwise the line rides on top of the bar totals. This is checked by screenshot in Task 2 Step 6.
2. **All category chips unticked** gives all values 0. Expected: no line, empty slope label, base aria-label. This is covered by a Task 1 test, `linear([0,0,0])` returns `null`.
3. **Garbage in `localStorage`** (`"banana"`, `null`) means Straight. This is covered by the Task 1 `mode` test.
4. **No payments in range:** Overview always renders the Total card, so its line must simply be absent, with no JS error. This is covered by a Task 1 test, all-zero values return `null` from both fits.
5. **Two charts on Monthly spend:** clicking a mode on one control updates both charts and both controls' `aria-pressed`. Checked in the Task 2 screenshot step and a markup test that both controls are rendered.

---

### Task 1: Trend math module and node tests

**Files:**
- Create: `app/static/js/trend.js`
- Create: `tests/js/trend.test.cjs`
- Modify: `.pre-commit-config.yaml` (add hook)

**Interfaces:**
- Produces, on `window.reportTrend` in the browser and from `module.exports` under node:
  - `monthValues(months: MonthPoint[], keys: string[] | null) -> number[]`
    - When `keys` is `null`, each value is `m.paid + m.projected`.
    - Otherwise, each value sums `paid_by_category[k] + projected_by_category[k]` over `keys`. Missing keys count as 0.
  - `linear(values: number[]) -> { points: (number|null)[], slope: number } | null`
    - `points` has the same length as `values`, with `null` for excluded leading months.
    - `slope` is in dollars per month.
  - `rolling(values: number[], window: number) -> (number|null)[] | null`
    - Same length as `values`.
  - `mode(stored: string | null) -> "off" | "straight" | "rolling"`
  - `slopeLabel(slope: number) -> string`
  - `ariaPhrase(slope: number) -> string`
- Export wrapper: `(function (root) { var api = {...}; if (typeof module === "object" && module.exports) module.exports = api; else root.reportTrend = api; })(this);`

- [ ] **Step 1: Write the failing tests** in `tests/js/trend.test.cjs` using `node:test` and `node:assert/strict`, `require("../../app/static/js/trend.js")`. Compare floats with a helper that rounds to 2 dp.

```js
test("linear fits a straight line", () => {
  const r = t.linear([100, 200, 300]);
  assert.equal(r.slope, 100);
  assert.deepEqual(round(r.points), [100, 200, 300]);
});
test("linear skips leading zero months", () => {
  const r = t.linear([0, 0, 100, 300]);
  assert.deepEqual(round(r.points), [null, null, 100, 300]);
  assert.equal(r.slope, 200);
});
test("linear keeps zero months after the first spend", () => {
  assert.equal(round(t.linear([300, 0, 300]).slope), 0);
});
test("linear needs two included months", () => {
  assert.equal(t.linear([0, 0, 50]), null);
  assert.equal(t.linear([0, 0, 0]), null);
  assert.equal(t.linear([]), null);
});
test("rolling trailing 3-month average", () => {
  assert.deepEqual(round(t.rolling([0, 30, 60, 90, 120], 3)), [null, null, null, 60, 90]);
});
test("rolling needs a full window", () => {
  assert.equal(t.rolling([0, 10, 20], 3), null);
  assert.equal(t.rolling([0, 0, 0, 0], 3), null);
});
test("monthValues total and by category", () => {
  const months = [
    { paid: 10, projected: 5, paid_by_category: { a: 4, b: 6 }, projected_by_category: { a: 5 } },
    { paid: 0, projected: 7, paid_by_category: {}, projected_by_category: { b: 7 } },
  ];
  assert.deepEqual(t.monthValues(months, null), [15, 7]);
  assert.deepEqual(t.monthValues(months, ["a"]), [9, 0]);
  assert.deepEqual(t.monthValues(months, ["a", "b"]), [15, 7]);
  assert.deepEqual(t.monthValues(months, []), [0, 0]);
});
test("mode defaults to straight", () => {
  assert.equal(t.mode("off"), "off");
  assert.equal(t.mode("rolling"), "rolling");
  assert.equal(t.mode("straight"), "straight");
  assert.equal(t.mode(null), "straight");
  assert.equal(t.mode("banana"), "straight");
});
test("slope label and aria phrase", () => {
  assert.equal(t.slopeLabel(42.4), "Trend +$42/mo");
  assert.equal(t.slopeLabel(-15.2), "Trend −$15/mo");
  assert.equal(t.slopeLabel(0.3), "Trend flat");
  assert.equal(t.slopeLabel(1234.6), "Trend +$1,235/mo");
  assert.equal(t.ariaPhrase(42.4), "trend rising about $42 per month");
  assert.equal(t.ariaPhrase(-15.2), "trend falling about $15 per month");
  assert.equal(t.ariaPhrase(-0.4), "trend flat");
});
```

- [ ] **Step 2: Run the tests and verify they fail**

Run: `node --test tests/js/*.test.cjs`
Expected: FAIL, "Cannot find module".

- [ ] **Step 3: Implement `app/static/js/trend.js`** with the interface above. Write it in ES5 style, with `var` and `function`, to match `reports.js`. Format dollars with `toLocaleString("en-US", { maximumFractionDigits: 0 })` on `Math.round(Math.abs(slope))`.

- [ ] **Step 4: Run the tests and verify they pass**

Run: `node --test tests/js/*.test.cjs`
Expected: all pass.

- [ ] **Step 5: Add the pre-commit hook** after `tailwind` in `.pre-commit-config.yaml`:

```yaml
      - id: node-test
        name: node --test (trend math)
        entry: sh -c 'node --test tests/js/*.test.cjs'
        language: unsupported
        files: ^(app/static/js/trend\.js|tests/js/)
        pass_filenames: false
```

Then add one line to CLAUDE.md's pre-commit sentence, noting the hooks also run `node --test` (JS unit tests in `tests/js/`, requires node).

Run: `uv run --frozen pre-commit run --all-files`
Expected: all hooks Passed, including `node --test (trend math)`.

- [ ] **Step 6: Commit**

```bash
git add app/static/js/trend.js tests/js/trend.test.cjs .pre-commit-config.yaml CLAUDE.md
git commit -m "feat: trend math module with node tests (#10)"
```

---

### Task 2: Trend control and chart wiring

**Files:**
- Create: `app/templates/reports/_trend_control.html`
- Modify: `app/templates/reports/_monthly_total.html`, replacing the disabled `Trend line (later)` label
- Modify: `app/templates/reports/monthly.html`, in the category card header
- Modify: `app/templates/reports/_layout.html`, loading `trend.js` before `reports.js`
- Modify: `app/static/js/reports.js`
- Modify: `tests/test_reports_pages.py:32`, removing the `"Trend line (later)"` needle
- Create: `tests/test_reports_trend_pages.py`
- Rebuilt by the hook: `app/static/css/site.css`

**Interfaces:**
- Consumes `window.reportTrend.{monthValues, linear, rolling, mode, slopeLabel, ariaPhrase}` from Task 1.
- **Partial** `_trend_control.html`, included with `{% set trend_chart_id = "chart-monthly-total" %}{% include "reports/_trend_control.html" %}`, renders:
  - A slope-label span: `<span data-trend-label="{{ trend_chart_id }}" class="..."></span>`
  - A group: `<div role="group" aria-label="Trend line" data-trend-control data-chart-id="{{ trend_chart_id }}">`
  - Three `<button type="button" data-trend-mode="off|straight|rolling" aria-pressed="false">` with text `Off`, `Straight`, `3-mo avg`.
  - Styling is a compact pill group consistent with the range pills: pressed `bg-green-700 text-white`, unpressed `bg-white text-slate-600`.
- `reports.js`:
  - `refreshTrend(chart)` recomputes the dataset flagged `trend: true`.
  - Builders mark the canvas config with `trendKeys: "total" | "category"`.
  - `applyChip` calls `refreshTrend` after changing visibility.

- [ ] **Step 1: Write the failing page tests** in `tests/test_reports_trend_pages.py`, reusing `seed_monthly` and `fixed_today` from `tests.report_fixtures`:

```python
async def test_overview_has_total_trend_control(client, fixed_today):
    await seed_monthly(get_database())
    html = (await client.get("/reports")).text
    assert html.count("data-trend-control") == 1
    assert 'data-chart-id="chart-monthly-total"' in html
    for label in ('data-trend-mode="off"', 'data-trend-mode="straight"', 'data-trend-mode="rolling"', ">3-mo avg<", 'aria-label="Trend line"'):
        assert label in html
    assert "Trend line (later)" not in html
    assert html.index("/static/js/trend.js") < html.index("/static/js/reports.js")

async def test_monthly_has_both_trend_controls(client, fixed_today):
    await seed_monthly(get_database())
    html = (await client.get("/reports/monthly")).text
    assert html.count("data-trend-control") == 2
    assert 'data-trend-label="chart-monthly-category"' in html

async def test_monthly_without_payments_has_only_total_control(client, fixed_today):
    html = (await client.get("/reports/monthly")).text
    assert html.count("data-trend-control") == 1

async def test_trend_js_served(client):
    r = await client.get("/static/js/trend.js")
    assert r.status_code == 200
    assert "reportTrend" in r.text
```

Also remove the `"Trend line (later)",` needle from `test_overview_renders`.

- [ ] **Step 2: Run them and verify they fail**

Run: `uv run pytest tests/test_reports_trend_pages.py -q`
Expected: the first 3 FAIL. `test_trend_js_served` passes once Task 1 is done.

- [ ] **Step 3: Templates.**
  - Create the partial.
  - In `_monthly_total.html`, replace the disabled checkbox label with the include, `trend_chart_id = "chart-monthly-total"`.
  - In `monthly.html`, put the include inside the `{% if monthly.has_payments %}` header area with `trend_chart_id = "chart-monthly-category"`. Make the `<h2>` row a `flex justify-between` so the control sits on its right.
  - In `_layout.html`, add `<script src="/static/js/trend.js"></script>` between the Chart.js and `reports.js` tags.

- [ ] **Step 4: Wire `reports.js`.**
  - **Line dataset.** Each of `monthly-total` and `monthly-category` appends:

    ```js
    { type: "line", label: "Trend", trend: true, data: [], stack: "trend", order: -1,
      borderColor: "#334155", borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0,
      segment: { borderDash: function (c) { return months[c.p1DataIndex].projected > 0 ? [6, 4] : undefined; } } }
    ```

  - **What the builders keep on the config.** Set `cfg.trendKeys = "total"` or `"category"`. Set `cfg.monthly = data`, which `refreshTrend` needs.
  - **`refreshTrend(chart)`:**
    - Read the mode with `reportTrend.mode(localStorage.getItem("reports_trend"))`.
    - Compute `values`. For `"total"`, use `monthValues(months, null)`. For `"category"`, use `monthValues(months, keys)`, where `keys` concatenates `category_meta[i].keys` for each meta whose chip (`input[data-toggle-dataset="<category>"][data-chart-id="<canvas id>"]`) is checked.
    - Pick the fit by mode:
      - Straight: `linear(values)`.
      - Rolling: `rolling(values, 3)`.
      - Off: none.
    - Set the trend dataset's `data` to the points, or `[]` when there is no line or the mode is Off.
    - Set the `[data-trend-label="<canvas id>"]` text to `slopeLabel(slope)` in Straight mode with a line. Otherwise set it to `""`.
    - Set the canvas `aria-label`. Keep the original in `canvas.dataset.baseLabel` on first call. In Straight mode with a line, set `base + ", " + ariaPhrase(slope)`. Otherwise set `base`.
    - Call `chart.update()`.
  - **Wiring:**
    - After drawing, call `refreshTrend` for each chart whose config has `trendKeys`.
    - Set each control's `aria-pressed` from the mode.
    - Button click: `localStorage.setItem("reports_trend", mode)`. Then refresh every trend chart and update every control's `aria-pressed`.
    - `applyChip` calls `refreshTrend(chart)` before or in place of its `chart.update()`.
  - **Tooltip filter.** The tooltip filter `item.parsed.y !== 0` stays. Null trend points produce no items.

- [ ] **Step 5: Run the full suite and the hooks**

Run: `uv run pytest -q && uv run --frozen pre-commit run --all-files`
Expected: all pass, 0 warnings. If the Tailwind hook reports a modified `site.css`, stage it and rerun.

- [ ] **Step 6: Visual check (Review Focus 1, 5).**
  - Start `uv run uvicorn app.main:app --host 127.0.0.1 --port 8099`. This is the real DB, so GET only.
  - Screenshot `/reports/monthly` with headless chromium (`--window-size=1440,1300 --virtual-time-budget=4000`).
  - Confirm:
    - The slate line crosses the bars rather than sitting on top of the stacks.
    - The line is dashed over the projected months.
    - `Trend ±$N/mo` shows in both headers.
  - Stop the server with `pkill -f "port 8099"`.

- [ ] **Step 7: Commit**

```bash
git add app/templates/reports/ app/static/js/reports.js app/static/css/site.css tests/test_reports_pages.py tests/test_reports_trend_pages.py
git commit -m "feat: trend line toggle on monthly spend charts (#10)"
```
