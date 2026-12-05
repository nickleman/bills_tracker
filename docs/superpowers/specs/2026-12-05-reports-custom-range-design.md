# Reports custom date range — Design (short)

**Date:** 2026-12-05 · **Size:** small change · **Issue:** #11

## Intent
The Reports page has preset ranges: 6 mo, 12 mo, 24 mo and All. The owner wants to pick any span of **whole months**. Exact days are not needed.

## Goals
- A fifth pill, **Custom**, sits after the presets. It reveals **From** and **To** month dropdowns and an **Apply** button.
  - Each dropdown lists one option per month (`Jan 2025`…), from the month of the first payment to the current month, newest last. With no payments, the list is just the current month.
  - When Custom is active, the pill is highlighted and the dropdowns show the chosen months.
- The range covers the first day of From through the last day of To. It drives everything the presets drive today:
  - Overview: Spend by category and Payment methods
  - Monthly spend: the chart, its chips and the category table
  - the By bill detail chart and history
- In the URL it is `range=custom&from=YYYY-MM&to=YYYY-MM`. It is remembered in the `reports_range` cookie the way presets are, and it carries across the tabs and the By bill list's htmx requests and pushed URLs.
- **Projected months** (the 3 after the current month) appear only when the range ends in the current month. A range ending earlier shows paid data only, and its last bar is the To month.
- The range phrase in card subtitles becomes `Jan 2025 – Dec 2025`, or `Mar 2025` for a single month. Preset phrases are unchanged.
- The JSON API accepts the same `range=custom&from=&to=` on `/api/v1/reports/summary`, `/monthly` and `/bills/{id}`.

## Non-goals
- Day-level ranges.
- Making the four top tiles or "Weekly totals, last 12 weeks" follow the range. They stay fixed.
- Changing the category table's "Last month" and "Next month projected" columns. They stay relative to today.

## Approaches
- **A. Custom pill + two month dropdowns — chosen.** It works the same in every browser, offers only months that have data, and matches the existing pills.
- B. Native `<input type="month">`. Rejected: Firefox and Safari on desktop fall back to a plain text box.
- C. Calendar-year pills. Rejected: they can't express spans like Jul 2024–Jun 2025.

## Rules (Claude's calls)
- **From after To:** the two are swapped silently, on web and API.
- **To later than the current month:** clamped to the current month.
- **From earlier than the first payment:** allowed (the early months are empty). The dropdowns extend back to an applied earlier From month, still ending at the current month. From and To are silently floored at 2000-01 (both before the floor become 2000-01). The Custom popover is closed by default; it opens on click, with the selects preselected to the active range.
- **Malformed input:** a `from`/`to` that isn't `YYYY-MM`, or `range=custom` without both, returns 422. This matches how an unknown `range` value is treated today.
- **Cookie:** stores `custom:YYYY-MM:YYYY-MM`. A cookie that doesn't parse falls back to 12 mo, as an invalid cookie does now.
- **Monthly average** stays "complete months within the range". For a past range, that is every month in it.

## Left to the builder
- How the range is represented internally, e.g. a small `ReportRange` value replacing the `RangeKey` dependency.
- Whether the Custom form uses `<details>` or a small script to reveal itself. It must work as a plain GET form.
- Exact markup and Tailwind classes, kept consistent with the pills.
