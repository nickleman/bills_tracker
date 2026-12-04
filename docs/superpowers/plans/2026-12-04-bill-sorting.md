# Bill Table Sorting & Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sortable column headers and a live name search on the `/bills` table, with nothing persisted.

**Architecture:** One pure service function sorts/filters the list `get_all_bills` already returns. A new htmx partial endpoint `GET /bills/table` re-renders just the table; the page, partial and JSON API share the function. No URL/cookie state.

**Tech Stack:** FastAPI, async pymongo, Pydantic v2, Jinja2, htmx 2, Tailwind v4 (`./scripts/build-css.sh`), pytest-asyncio against real MongoDB.

**Spec:** `docs/superpowers/specs/2026-12-04-bill-sorting-design.md`

## Global Constraints

- Python 3.11-compatible, type hints everywhere, async routes; ruff format/check and `ty check` clean.
- Sort keys exactly `name|category|due|amount|status`; dirs exactly `asc|desc`; default `due`/`asc`; unknown value → 422 (API and partial).
- Search: case-insensitive substring on name; surrounding whitespace stripped; empty = no filter.
- Ties: name asc (casefolded), then due date asc — regardless of `dir` for the tie-break.
- Status ascending order: overdue, upcoming, paid; under `status=paid` every row counts as paid (the displayed status). Category ascending: by enum value alphabetically.
- Nothing persists: no cookie, no query params added to `/bills` links, no `hx-push-url`. `/bills` response carries `Cache-Control: no-store`; search input has `autocomplete="off"`.
- Status pills remain plain links (they reset sort/search).
- Commit trailer: `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Name sort with mixed case ("apple", "Bank") must be alphabetical, not ASCII — pinned in Task 1.
2. Search text with regex metacharacters (`(`, `.*`) must match literally, not error — pinned in Task 1 (Python `in`, no regex).
3. Sorting under the Paid filter: recurring paid-this-cycle bills (stored status `upcoming`) sort as paid — pinned in Task 1 via `paid_view`.
4. Hostile search text is HTML-escaped in the "No bills match" message — pinned in Task 2.
5. Archived view: sorting/search applies there too and the Unarchive button still renders in the partial — pinned in Task 2.

---

### Task 1: Service sort/filter + API params

**Files:**
- Modify: `app/services/bill_service.py`, `app/routes/bills.py` (API list only), `app/models/bill.py`
- Test: `tests/test_bill_sorting.py` (create)

**Interfaces:**
- Produces in `app/models/bill.py`:
  `class BillSortKey(str, Enum): name, category, due, amount, status` and `class SortDir(str, Enum): asc, desc`.
- Produces in `bill_service`:
  `def sort_and_filter(bills: list[Bill], q: str | None = None, sort: BillSortKey = BillSortKey.due, dir: SortDir = SortDir.asc, paid_view: bool = False) -> list[Bill]` — pure, no DB.
- API: `GET /api/v1/bills?q=&sort=&dir=` (FastAPI enum params → automatic 422).

- [ ] **Step 1: Write failing tests** (unit tests build `Bill` objects directly; API tests use the `create_bill` helper pattern from `tests/test_bills.py`):
  - `test_default_is_due_asc`
  - `test_name_sort_casefolds`: names `["bank", "Apple", "cable"]` → asc `["Apple", "bank", "cable"]`, desc reversed.
  - `test_amount_sort_desc_ties_by_name`: amounts 50 "Zed", 50 "Abe", 10 "Mid" with desc → `["Abe", "Zed", "Mid"]`.
  - `test_status_order`: overdue/upcoming/paid bills given in paid, upcoming, overdue order → asc `[overdue, upcoming, paid]`.
  - `test_paid_view_treats_all_as_paid`: with `paid_view=True`, status sort falls back to name order.
  - `test_category_sort_by_value`
  - `test_due_sort` with expected order differing from name order.
  - `test_search_case_insensitive_substring`: q `"  ELEC "` matches "Electric Bill", not "Water".
  - `test_search_metachars_literal`: q `"(.*"` matches only a bill named `"Odd (.*) name"`.
  - API: `test_api_sort_and_q` (`?sort=name&dir=desc&q=bill`), `test_api_invalid_sort_422`, `test_api_invalid_dir_422`.
- [ ] **Step 2:** `uv run pytest tests/test_bill_sorting.py -q` → FAIL (import errors).
- [ ] **Step 3:** Implement the enums, `sort_and_filter` (filter first, then stable sort: tie-break key, then primary key with `reverse=dir==desc` — or an equivalent that keeps ties name-asc in both directions), and wire the API list route to call it after `get_all_bills` (pass `paid_view=(status == "paid")`).
- [ ] **Step 4:** `uv run pytest -q` → all pass; `uv run ruff check . && uv run ruff format --check . && uv run ty check`.
- [ ] **Step 5:** Commit `feat: bill list sorting and name search in service and API`.

### Task 2: Web table partial, headers, search box

**Files:**
- Create: `app/templates/bills/_table.html`
- Modify: `app/templates/bills/list.html`, `app/routes/bills.py` (web), `app/static/css/site.css` (rebuild via `./scripts/build-css.sh`)
- Test: `tests/test_bill_sorting.py` (append web tests)

**Interfaces:**
- Consumes: `BillSortKey`, `SortDir`, `bill_service.sort_and_filter` from Task 1.
- Produces: `GET /bills/table?q=&sort=&dir=&status=&archived=` → HTML partial (the table card contents, including headers and empty states). `GET /bills` renders the same partial with defaults and sets `Cache-Control: no-store`.

- [ ] **Step 1: Write failing tests:**
  - `test_bills_page_no_store`: `/bills` header `cache-control` contains `no-store`.
  - `test_bills_page_has_search_box`: `<input` with `name="q"` and `autocomplete="off"`, `hx-get="/bills/table"`.
  - `test_bills_page_default_marks_due_asc`: Due Date header shows ▲ and is `aria-sort="ascending"`; no `hx-push-url` anywhere in the page.
  - `test_table_partial_sort_name_desc`: rows appear in name-desc order (assert by string index); Name header `aria-sort="descending"`, shows ▼; partial does not contain `<html`.
  - `test_table_partial_header_toggles`: in a `sort=name&dir=asc` response the Name header button requests `dir=desc`; other headers request `asc`.
  - `test_table_partial_search_no_match_escaped`: `q=<script>x` → body contains `No bills match` and `&lt;script&gt;x`, not `<script>x`.
  - `test_table_partial_keeps_status_filter`: `status=overdue&sort=name` returns only overdue bills; `status=overdue` with zero overdue but bills existing → "No overdue bills — great work!".
  - `test_table_partial_archived`: `archived=1&q=...` returns the matching archived bill with the Unarchive form.
  - `test_table_partial_invalid_sort_422`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement. Move the table card's inner markup (table + empty states) into `_table.html`, used by both `list.html` and the partial route. Search form above the card: `id="bill-filter"`, `hx-get="/bills/table"`, `hx-target="#bill-table"`, `hx-trigger="input changed delay:200ms from:input[name=q], submit"`, prevent real submit; hidden `status`/`archived` inputs carrying the current filter (the page's own status, not URL-pushed). Current `sort`/`dir` must travel with search requests (e.g. hidden inputs rendered inside the partial with `form="bill-filter"`, or OOB-updated) so typing keeps the chosen sort. Header cells: `<th aria-sort=…>` containing a `<button type="button">` with `hx-get="/bills/table"`, `hx-include="#bill-filter"`, `hx-vals` giving that column's next `sort`/`dir`, `hx-target="#bill-table"`. Actions/Recurring headers not sortable. No-match message: `No bills match "{{ q }}".` (autoescaped) shown only when `q` is set and the result is empty; otherwise existing empty states unchanged. Rebuild CSS.
- [ ] **Step 4:** `uv run pytest -q`, ruff, ty all clean. Then verify in a headless browser that typing and header clicks actually work (htmx including `form=`-associated inputs is the risky part): run `uv run uvicorn app.main:app --port 8099`, screenshot `/bills` with chromium headless; if feasible, exercise a header click via a small script or `--remote-debugging`; at minimum confirm the page renders. GET requests only — this reads the owner's real DB.
- [ ] **Step 5:** Commit `feat: sortable headers and live search on bills page`.
