# Reports & Graphs — Design

**Date:** 2026-12-04
**Size:** project
**Issue:** #3 (Add graphs)
**Mockups:** https://claude.ai/artifact/FKM69Nk525ypMCwjbi854Q — the Option B artboards are the approved look. Their markup is copied into `docs/superpowers/specs/2026-12-04-reports-mockups/` (`OptionB-Overview`, `OptionB-Monthly`, `OptionB-ByBill` `.dc.html`; inline-styled HTML with inline SVG charts) as the layout/visual reference. Numbers in them are sample data.
**Depends on:** bill archiving (merged, PR #5) — every payment resolves to a bill; archived bills keep their history.

## Intent

The owner (single user, ~50+ bills) wants graphs for three distinct jobs:

1. **One bill over time.** Pick a bill and see what its charges have been doing (e.g. is electric creeping up, did insurance jump at renewal).
2. **Total monthly spend.** See the trend and a projection of future spending, both overall and per category.
3. **Keeping an eye on things.** A quick glance: this month vs last, payment-method mix, category split, recent weekly totals.

## Goals

- New **Reports** item in the left sidebar (after Payments) → a page with three tabs, each its own URL:
  - `/reports` — **Overview**
  - `/reports/monthly` — **Monthly spend**
  - `/reports/bills` — **By bill** (`?bill=<id>`)
- A date-range picker (presets **6 mo / 12 mo / 24 mo / All**, default 12 mo) that applies to every tab, carried in the URL as `range=6m|12m|24m|all` and remembered in a cookie (`reports_range`, 1 year, same pattern as the dashboard's `dashboard_days`).
- Projection of the next 3 months from the owner's bills (method below).
- Matching JSON endpoints under `/api/v1/reports/…`, like the rest of the app.

## Non-goals (now) / later

- **Later, designed for now:** a second projection as a dashed **trend line** over the monthly chart (rendered now as a disabled "Trend line (later)" checkbox), and a **custom date range** picker. Every service function therefore takes explicit `start: date, end: date`; routes map presets to dates. Adding custom ranges later = adding `start`/`end` query params + UI only.
- No dark mode (app has none). No export/printing. No editing from the reports page.

## Anti-goals

- Numbers on the reports that disagree with the payments page (same source data, same inclusion rules).
- Archived bills' history disappearing from charts (archived bills are excluded only from the *projection* and from the bill list unless "Include archived" is ticked).
- A bill picker that is unusable with 50–100 bills.

## Constraints

- Stack: FastAPI, async pymongo (no ODM), Pydantic, Jinja2, Tailwind (built `app/static/css/site.css` via `scripts/build-css.sh` — rebuild after adding classes), htmx already loaded from unpkg in `base.html`. Python 3.11-compatible, type hints everywhere, async routes.
- Layering: routes → `app/services/report_service.py` → MongoDB. All aggregation in the service.
- Tests: pytest + pytest-asyncio against real MongoDB (no DB mocking); unit + integration (GET routes to rendered output). Coverage as close to 100% as possible for new Python code.
- Theme: slate neutrals + muted green (`green-700` #15803d) like the rest of the app.
- Dates: `paid_date`/`due_date` are stored as naive datetimes (the web forms submit date-only values, stored as midnight). Use them as calendar dates as stored — no timezone conversion. Bucket by calendar month / ISO week (Monday start).

## Approaches

- **A. Chart.js + server-rendered pages — chosen.** Each tab is a Jinja page; the route embeds that tab's chart data as JSON in a `<script type="application/json" id="…">` block; a small `app/static/js/reports.js` reads it and draws with Chart.js. Chart.js (v4, UMD build) is vendored at `app/static/js/vendor/chart.umd.min.js` and served locally. Gives hover tooltips, stacked bars, dashed projected bars, per-dataset show/hide (the category tick boxes) and a future trend overlay with little code. Cost: one JS dependency; drawing isn't pytest-covered (the data feeding it is).
- **B. Server-rendered SVG via Jinja macros + htmx.** No JS library, fully pytest-testable; rejected because we'd own axes/scales/labels, every toggle is a round trip, tooltips are limited to `<title>`, and the trend line/custom range later get expensive.
- **C. ECharts/Plotly.** Rejected: ~1 MB of JS for six ordinary charts.

## Data rules (shared by pages and API)

**Range.** `6m|12m|24m` → `start` = first day of the month N−1 months before today's month (so 12m = this month + previous 11 full months); `end` = today. `all` → `start` = first day of the month of the earliest payment (or this month if none). Invalid `range` → 422. Month buckets always cover every month in the range, zero-filled.

**Payments in scope.** All payments with `start <= paid_date <= end` (end inclusive through 23:59:59), including payments of archived bills, and including zero or partial amounts exactly as recorded (they count in sums, counts and the last-3 average — same as the payments page). A payment's category is its bill's current `category` (lookup by `bill_id`); re-categorising a bill moves its history, which is accepted.

**Projection ("from your bills").** Horizon = remainder of the current month + the next 3 calendar months.
- Bills considered: not archived.
- **Recurring** bills (`recurring` and `frequency` set), regardless of `status`: occurrences are `due_date`, `due_date + delta`, `due_date + 2·delta`, … (`BillFrequency.as_delta()`) while `<=` end of horizon. If `due_date < today` (overdue — `due_date` only advances when a payment is recorded), count **one** overdue occurrence in the current month, then continue the cadence from the first `due_date + k·delta >= today`; missed cycles do not stack.
- **Non-recurring** bills with status `upcoming` or `overdue`: one occurrence at `due_date` (past → current month) if within the horizon. Non-recurring `paid` bills project nothing.
- **No netting** against payments already made: paying a recurring bill advances its `due_date`, so the remaining occurrences are genuinely still owed (e.g. a weekly bill's later weeks this month).
- **Amount per occurrence:** the average of the bill's last 3 payments (by `paid_date`, any date, not limited to the range) when it has at least one payment; otherwise `bill.amount`. *(Claude's call — see "Calls to check".)*
- The **current month** bar = paid so far (solid) + projected remainder (light/dashed) stacked on top. The next 3 months are fully projected.
- Projection is reported both as totals per month and per category per month.

**Bill stats (By bill list and detail).**
- `last_payment`: most recent payment amount and date (any date).
- `trailing_12`: sum of payments in the 12 months ending today; `prior_12`: the 12 months before that.
- `change_pct` = (trailing_12 − prior_12) / prior_12, rounded to whole %; `None` (shown "—") when `prior_12 == 0`.
- Detail stats within the selected range: average, highest (with date), lowest (with date), payment count.

## Pages

All three share a header ("Reports", subtitle, range pills) and the tab bar; tab links and range pills preserve each other's query params.

**Overview (`/reports`)**
- Tiles: **Paid this month** (sum + count, month to date), **Last month** (previous calendar month total), **Projected next month** (next calendar month's projection, green), **Monthly average** (mean of *complete* months in range; current month excluded).
- **Monthly spend** bar chart (range months + 3 projected; current month split paid/projected) with legend "Paid" / "Projected from recurring bills" and the disabled trend checkbox.
- **Spend by category** — horizontal bars, totals in range, sorted desc.
- **Weekly totals** — last 12 ISO weeks ending this week (independent of range; card says "Last 12 weeks").
- **Payment methods** — count of payments in range per `PaymentMethod` (use `.label`), sorted desc, horizontal bars.

**Monthly spend (`/reports/monthly`)**
- **Total monthly spend** — same chart as Overview, larger, with the projection footnote.
- **Monthly spend by category** — stacked bars, one dataset per category in this fixed order and colour (validated colour-blind-safe; contrast relief via legend + table):
  Rent `#257de0`, Loan `#f2a600`, Utilities `#f47230`, Insurance `#00b894`, Subscription `#ee7fac`, Other `#008a17`.
  Projected months drawn with the same colours at ~45% opacity inside a dashed outline. Category tick-box chips above the chart toggle dataset visibility (client-side, no round trip). 2 px white gap between stacked segments.
- **Table**: per category — last complete month, monthly average (complete months in range), total in range, next month projected.

**By bill (`/reports/bills`)**
- **Left panel** (scrolls independently, ~560 px tall list):
  - search box (matches name, case-insensitive substring),
  - **Category** select (All + each `BillCategory`),
  - **Sort** select: Name (default) · Biggest change (abs `change_pct` desc, `None` last) · Highest spend (`trailing_12` desc) · Recently paid (`last_payment` date desc, never-paid last),
  - "N active" count, "Include archived bills" checkbox.
  - Each row: name, category, last payment amount, "±X% vs last yr". Selected row highlighted. Bills with no payments are listed, with "—" for amount and change.
  - Filtering is **server-side via htmx**: the controls `hx-get="/reports/bills/list"` (params `q`, `category`, `sort`, `archived`, `bill`, `range`) with `hx-trigger="input changed delay:200ms, change"`, swapping the list partial, and `hx-push-url` so the address bar keeps the filter state. Row links go to `/reports/bills?bill=<id>&…` carrying all current params (full page load).
- **Right panel**: bill name, "category · frequency · autopay (method)" line, detail stats tiles, line chart of each payment in range (x = paid date, y = amount, 2 px line, ≥8 px points) with a dashed range-average line, then the 5 most recent payments (date · amount · method).
- No `bill` param → select the bill with the most recent payment (any active bill if none paid; empty state if no bills). Unknown/invalid `bill` id → 404. An archived bill can be shown via `?bill=` even when "Include archived" is off.

**Empty states:** no payments in range → charts replaced by "No payments in this period." text; the projection still renders.

## API (`/api/v1/reports`)

All take `range` (same values/default, no cookie). Return the same structures the pages embed.

- `GET /summary` — tiles, weekly totals, payment methods, category totals.
- `GET /monthly` — months list; per month: `paid`, `projected`, and per-category `paid`/`projected`.
- `GET /bills` — list rows (supports `q`, `category`, `sort`, `archived`).
- `GET /bills/{bill_id}` — detail stats + payment points + recent payments; 404 unknown.

## Accessibility

Each `<canvas>` has `role="img"` and an `aria-label` summarising it; the category table is the table view for the stacked chart; text uses slate inks, never series colours; controls are real `<input>/<select>/<label>`; tooltips on hover (Chart.js default index mode for bars, nearest point for the line).

## Left to the builder

- Exact Pydantic response models and service function names/signatures (keep `start`, `end`, `today` injectable for tests).
- Whether aggregation uses `$lookup` or a bills dict joined in Python (collections are small).
- Chart.js option details within the spec above; Tailwind classes matching the mockups.
- Page/JSON payload structure, as long as page and API share one builder.

## Calls to check (made by Claude, not yet confirmed by the owner)

- **Projection amount** = average of the last 3 payments (fallback `bill.amount`). Consequence: after a fixed bill's price change (e.g. rent goes up), the projection lags until new payments come in. Alternative: always use `bill.amount` for bills whose last payments all equalled it.
- Weekly totals ignore the range picker (always last 12 weeks).
- An overdue recurring bill adds one occurrence to the current month, not one per missed cycle.
- Zero/partial payments count as recorded everywhere.
- Monthly average and table averages use complete months only.
- Bill-list filtering is server-side htmx rather than client-side JS.
