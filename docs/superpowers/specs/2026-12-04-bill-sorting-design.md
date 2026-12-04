# Bill table sorting & search — Design (short)

**Date:** 2026-12-04 · **Size:** small change · **Issue:** #4

## Intent
On `/bills` (50+ bills) the owner wants to find a specific bill quickly. Next-due order isn't always right; a name sort and a name search box help.

## Goals
- Search box above the table: case-insensitive substring match on name, filters as you type (htmx, `delay:200ms`).
- Clickable column headers **Name, Category, Due Date, Amount, Status**: click sorts by that column ascending; clicking the active column flips direction. Active column shows ▲ (asc) / ▼ (desc). Ties break by name (asc), then due date.
- Status order ascending: overdue, upcoming, paid (the *displayed* status: under the Paid filter every row is "paid"). Category order ascending: alphabetical by label.
- Default: due date ascending, empty search (today's behaviour).
- `/api/v1/bills` accepts optional `q`, `sort` (`name|category|due|amount|status`), `dir` (`asc|desc`); unknown `sort`/`dir` → 422. Web partial validates the same way.

## Non-goals / anti-goals
- **Nothing persists.** No cookie, no URL params, no `hx-push-url`. Refresh, or leaving and coming back (including Back), shows the default. Status pills stay plain links and therefore reset sort/search too.
- Must not break the existing status/Archived filters or the "No overdue bills — great work!" empty state.

## Approaches
- **htmx partial swap — chosen.** New `GET /bills/table` returns the table partial for (`q`, `sort`, `dir`, `status`, `archived`); search form and header buttons target it without changing the URL. Matches the app's htmx pattern; fully pytest-covered.
- Client-side JS sort/filter — rejected: works for 50 rows but breaks the server-rendered/tested pattern used everywhere else.
- Sort via links/URL params — rejected: survives refresh, which the owner explicitly doesn't want.

## Decisions
- Sorting/filtering lives in `bill_service` (one function used by page, partial and API), in Python over the already-fetched list (small collection; the Paid filter already merges two queries).
- `/bills` responds with `Cache-Control: no-store` (so Back reloads fresh instead of restoring a sorted/filtered DOM from bfcache); the search input has `autocomplete="off"`.
- No-match search → "No bills match "…"." inside the table card.

## Left to the builder
Template structure, how header buttons carry sort/dir (e.g. `hx-vals` + `hx-include` of the search form), exact Tailwind classes matching the existing table.
