# Reports Custom Date Range Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a "Custom" whole-month range (From/To dropdowns) to Reports alongside the 6/12/24 mo/All presets. The custom range is used by the web pages, the cookie and the API.

**Architecture:** A small `ReportRange` value replaces the bare `RangeKey` everywhere a range is resolved. It holds the key plus, for `custom`, the first-of-month From and To. Parsing, swapping, clamping and the cookie format live in `report_service`. The routes turn the query string or cookie into a `ReportRange`, and the templates render the Custom pill and form from it. The monthly report appends projected months only when the range ends in the current month.

**Tech Stack:** FastAPI, async pymongo, Pydantic v2, Jinja2, htmx 2, Tailwind v4 (`./scripts/build-css.sh`; the pre-commit hook rebuilds it), pytest-asyncio against real MongoDB.

**Spec:** `docs/superpowers/specs/2026-12-05-reports-custom-range-design.md`

## Global Constraints

- **Python and tooling:** Python 3.11-compatible, type hints, async routes. `uv run pre-commit run --all-files` must be clean: ruff format, ruff check, ty, and the Tailwind rebuild.
- **URL:** `range=custom&from=YYYY-MM&to=YYYY-MM`. Months are whole. The range is first day of From → last day of To.
- **Normalisation:**
  - From after To → swapped silently (web and API).
  - To after the current month → clamped to the current month.
  - From before the first payment → allowed.
- **Errors:** a malformed `from`/`to` (not exactly `YYYY-MM`, month 01–12), or `range=custom` without both, → **422** (web and API).
- **Cookie:** `reports_range` stores the preset key or `custom:YYYY-MM:YYYY-MM`. An unparseable cookie → 12m. The cookie is set only when `range` is in the query string, as today.
- **Projected months** (3 after the current month) appear only when the range ends in the current month.
- **Range phrase:**
  - custom → `Jan 2025 – Dec 2025`: an en dash with a space either side.
  - single month → `Mar 2025`.
  - presets unchanged.
- **Dropdown options:** one per month, from the first payment's month to the current month, oldest first, labelled `%b %Y`. With no payments, only the current month.
- **Not changed:**
  - the four summary tiles
  - Weekly totals
  - the category table's Last month / Next month columns
- **Commit trailer:** `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- The test fixture `fixed_today` pins today to **2026-12-04** (`tests/report_fixtures.py`).

## Review Focus

1. A preset pill clicked while Custom is active must drop `from`/`to`, so no stale custom months remain in the URL. Pinned in Task 2 (`test_preset_pill_drops_custom_params`).
2. By bill tab: the htmx list request must keep `range=custom&from&to`, both in its pushed URL and in the re-rendered pills. The Custom form's action must be `/reports/bills`, never `/reports/bills/list`. Pinned in Task 2 (`test_bills_list_keeps_custom_range`).
3. A past range must not show projected bars after its last month. Pinned in Task 1 (`test_monthly_past_range_no_projection`).
4. A custom value saved in the cookie must restore on a bare `/reports` visit, and a corrupt cookie must not 500. Pinned in Tasks 1 and 2 (`test_parse_cookie`, `test_custom_cookie_used`).
5. A single-month range (From == To) works end to end, and its phrase is the bare month. Pinned in Tasks 1 and 2.

---

### Task 1: ReportRange in the service + API

**Files:**
- Modify: `app/services/report_service.py`, `app/routes/reports.py` (API routes only, plus the shared range dependency for the API)
- Modify: `tests/test_report_helpers.py` (the existing `resolve_range` assertions move to `ReportRange`)
- Test: `tests/test_report_range.py` (create)

**Interfaces:**
- Produces, in `report_service`:
  - `RangeKey = Literal["6m", "12m", "24m", "all", "custom"]`
  - `PRESET_KEYS: tuple[str, ...] = ("6m", "12m", "24m", "all")`
  - `@dataclass(frozen=True) class ReportRange: key: RangeKey; start_month: date | None = None; end_month: date | None = None`. Both months are first-of-month and are set only for `custom`. Methods:
    - `cookie_value() -> str`: the key, or `"custom:2025-01:2025-12"`.
    - `query() -> dict[str, str]`: `{"range": key}`, plus `from`/`to` as `YYYY-MM` for custom.
  - `parse_month(value: str) -> date`: strict `^\d{4}-(0[1-9]|1[0-2])$`, returns the first of that month, and raises `ValueError` otherwise.
  - `make_range(key: RangeKey, from_: str | None, to: str | None, today: date) -> ReportRange`:
    - presets ignore from/to;
    - custom requires both, swaps them, and clamps the end to `month_start(today)`;
    - raises `ValueError` on bad input.
  - `parse_cookie(value: str | None, today: date) -> ReportRange | None`: `None` when missing or unparseable.
  - `resolve_range(rng: ReportRange, today: date, earliest_payment: date | None) -> tuple[date, date]`: for custom, returns `(start_month, month_end(end_month))`; presets are as now.
  - `async get_range(db, rng: ReportRange, today) -> tuple[date, date]`
  - `async month_options(db, today) -> list[date]`
- Produces, in `app/routes/reports.py`: `async def api_range(range: RangeKey = Query("12m"), from_: str | None = Query(None, alias="from"), to: str | None = Query(None), today: date = Depends(get_today)) -> ReportRange`. It maps `ValueError` → `HTTPException(422)`, and it replaces the `range` param of `api_summary`, `api_monthly` and `api_bill_detail`.

- [ ] **Step 1: Write failing tests** in `tests/test_report_range.py`, with `T = date(2026, 12, 4)`:
  - `test_parse_month`:
    - `parse_month("2025-01") == date(2025, 1, 1)`
    - `ValueError` for each of `"2025-13"`, `"2025-1"`, `"2025-01-05"`, `"abc"`, `""`
  - `test_make_range_custom`:
    - `make_range("custom", "2025-01", "2025-12", T) == ReportRange("custom", date(2025,1,1), date(2025,12,1))`
  - `test_make_range_swaps`:
    - `("custom", "2025-12", "2025-01")` → the same as above
  - `test_make_range_clamps_future_end`:
    - `("custom", "2026-01", "2027-06")` → `end_month == date(2026, 12, 1)`
    - `("custom", "2027-02", "2027-06")` → both months `date(2026, 12, 1)`
  - `test_make_range_errors`:
    - `ValueError` for `("custom", "2025-01", None)`, `("custom", None, None)` and `("custom", "2025-1", "2025-02")`
  - `test_make_range_preset_ignores_months`:
    - `make_range("6m", "2025-01", "2025-02", T) == ReportRange("6m")`
  - `test_cookie_value_and_query`:
    - custom: `cookie_value() == "custom:2025-01:2025-12"` and `query() == {"range": "custom", "from": "2025-01", "to": "2025-12"}`
    - preset: `ReportRange("12m").query() == {"range": "12m"}`
  - `test_parse_cookie`:
    - `parse_cookie("custom:2025-01:2025-12", T)` equals the custom range
    - `parse_cookie("24m", T) == ReportRange("24m")`
    - `None` for `"custom:2025-01"`, `"custom:bad:2025-01"`, `"junk"`, `"custom"`, `None`
  - `test_resolve_range_custom`:
    - `resolve_range(ReportRange("custom", date(2025,1,1), date(2025,12,1)), T, None) == (date(2025,1,1), date(2025,12,31))`
    - single month `date(2025,3,1)` both ends → `(date(2025,3,1), date(2025,3,31))`
  - `test_monthly_past_range_no_projection` (DB):
    - an active monthly recurring bill due 2026-12-20, plus payments on 2025-03-10 and 2025-11-05
    - `get_monthly_report(db, date(2025,1,1), date(2025,12,31), T)` has 12 points; the last label is `"Dec 2025"`; every `projected == 0`; the March and November `paid` totals match
  - `test_monthly_current_range_keeps_projection` (DB): the same data with `resolve_range(ReportRange("12m"), T, None)` → 15 points, the last label `"Mar 2027"`
  - `test_month_options` (DB):
    - earliest payment 2025-03-10 → 22 items, first `date(2025,3,1)`, last `date(2026,12,1)`
    - empty DB → `[date(2026,12,1)]`
  - API, each using `fixed_today`:
    - `test_api_monthly_custom`: `/api/v1/reports/monthly?range=custom&from=2025-01&to=2025-03` → 200, `start == "2025-01-01"`, `end == "2025-03-31"`, 3 months
    - `test_api_summary_custom` → 200
    - `test_api_bill_detail_custom`: only the in-range payment is in `points`
    - `test_api_custom_missing_to_422`
    - `test_api_custom_bad_month_422` (`from=2025-13`)
  - In `tests/test_report_helpers.py`, rewrite `test_resolve_range` to pass `ReportRange("12m")` etc. Keep its expected values unchanged.
- [ ] **Step 2:** `uv run pytest tests/test_report_range.py tests/test_report_helpers.py -q` → FAIL (import errors).
- [ ] **Step 3:** Implement the interfaces above.
  - In `get_monthly_report`, append the 3 follow-on months only when `in_range[-1] == month_start(today)`.
  - Update every existing caller of `get_range`/`resolve_range`. The web routes may temporarily wrap their `RangeKey` in `ReportRange(range_key)`; Task 2 replaces that.
- [ ] **Step 4:** `uv run pytest -q` → all pass. Then `uv run pre-commit run --all-files` → clean.
- [ ] **Step 5:** Commit `feat: custom month range in report service and API`.

### Task 2: Web — Custom pill, form, cookie, phrases

**Files:**
- Modify: `app/routes/reports.py` (web), `app/templates/reports/_range_pills.html`, `app/templates/reports/_layout.html`, `app/templates/reports/bills.html`, `app/templates/reports/_bill_list.html` if needed, `app/static/css/site.css` (rebuilt)
- Test: `tests/test_reports_custom_range_pages.py` (create). Update existing tests in `tests/test_reports_pages.py` only where a signature change requires it.

**Interfaces:**
- Consumes everything Task 1 produces.
- Produces, in `app/routes/reports.py`:
  - `async def page_range(request: Request, range: RangeKey | None = Query(None), from_: str | None = Query(None, alias="from"), to: str | None = Query(None), reports_range: str | None = Cookie(None), today: date = Depends(get_today)) -> ReportRange`. Resolution order: the query (`ValueError` → 422), else `parse_cookie`, else `ReportRange("12m")`.
  - `remember_range(request, response, rng: ReportRange)`: sets the cookie to `rng.cookie_value()` when `range` is in the query string.
  - `range_phrase(rng: ReportRange) -> str`: presets use the existing `_RANGE_PHRASES`; custom follows the Global Constraints format.
  - Template context on all three pages and the bills list partial:
    - `range` (the `ReportRange`)
    - `range_key` (`rng.key`)
    - `range_labels`, which now includes `"custom": "Custom"`
    - `month_options` as `(value "YYYY-MM", label "%b %Y")` pairs
    - `range_action`: `/reports`, `/reports/monthly` or `/reports/bills`, matching the tab
- Markup notes:
  - `from` is a Jinja/Python keyword, so it can't be a template keyword argument. Build the per-pill and tab query dicts in Python, or with dict literals passed to `query_with`.
  - The Custom control must work as a plain GET form to `range_action`. It carries hidden `range=custom` plus every current pill param except `range`/`from`/`to` (so `bill`, `q`, `category`, `sort` and `archived` survive).
  - Use `<details>`/`<summary>` or equivalent to reveal it. It is open and preselected when Custom is active.

- [ ] **Step 1: Write failing tests.** Each uses `fixed_today` and creates the payments it needs.
  - `test_custom_pill_and_form_rendered`:
    - `/reports` contains a `Custom` pill
    - it has `<select name="from"` and `<select name="to"`, and a form whose `action="/reports"`
    - with no payments, the only option label is `Dec 2026`
  - `test_custom_range_overview`: `/reports?range=custom&from=2025-01&to=2025-12` →
    - 200
    - the Custom pill has `aria-current="true"`
    - the body contains `Jan 2025 – Dec 2025`
    - `value="2025-01" selected` and `value="2025-12" selected` (or the equivalent `selected` marking)
    - the response `set-cookie` contains `reports_range=custom:2025-01:2025-12`
  - `test_custom_single_month_phrase`: `from=2025-03&to=2025-03` → `Mar 2025`, and no `–` range phrase
  - `test_custom_swapped_and_clamped`:
    - `from=2025-12&to=2025-01` renders `Jan 2025 – Dec 2025`
    - `from=2026-06&to=2027-03` renders `Jun 2026 – Dec 2026`
  - `test_custom_invalid_422`: `/reports?range=custom&from=2025-01` → 422, and `/reports/monthly?range=custom&from=x&to=2025-01` → 422
  - `test_custom_cookie_used`:
    - with the cookie `reports_range=custom:2025-01:2025-03`, `/reports/monthly` shows `Jan 2025 – Mar 2025` (or the Custom pill active and the months selected), and the monthly JSON's last month label is `Mar 2025`
    - with the cookie `custom:nope`, the 12 mo pill is active
  - `test_preset_pill_drops_custom_params`: on the custom page, the `6 mo` pill's href contains `range=6m` and does not contain `from=`
  - `test_tab_links_carry_custom`: on the custom page, the tab hrefs contain `range=custom`, `from=2025-01` and `to=2025-12`
  - `test_custom_form_preserves_bill_params`: `/reports/bills?bill=<id>&q=foo&range=custom&from=2025-01&to=2025-02` → the Custom form has `action="/reports/bills"` and hidden `bill`/`q` inputs, and the `bill-filter` form has hidden `from`/`to` inputs with those values
  - `test_bills_list_keeps_custom_range`: `/reports/bills/list?range=custom&from=2025-01&to=2025-02&q=` →
    - the `HX-Push-Url` contains `range=custom`, `from=2025-01` and `to=2025-02`
    - the OOB pills mark Custom active
    - the form `action="/reports/bills"`
- [ ] **Step 2:** `uv run pytest tests/test_reports_custom_range_pages.py -q` → FAIL.
- [ ] **Step 3:** Implement per the Interfaces and markup notes. Remove the Task 1 temporary wrapping. Then rebuild CSS with `./scripts/build-css.sh`.
- [ ] **Step 4:** `uv run pytest -q` and `uv run pre-commit run --all-files` → clean. Then take a headless screenshot of `/reports?range=custom&from=2025-06&to=2025-11` and `/reports/monthly` with the same range. GET only: this reads the owner's real DB.
  - Server: `uv run uvicorn app.main:app --host 127.0.0.1 --port 8099`
  - Screenshot: `chromium --headless --disable-gpu --no-sandbox --hide-scrollbars --window-size=1440,1300 --virtual-time-budget=4000 --screenshot=<scratchpad>/x.png URL`
  - Stop: `pkill -f "port 8099"`
  - Confirm the Custom pill and form are visible and the chart ends at Nov 2025 with no projected bars.
- [ ] **Step 5:** Commit `feat: custom range pill and form on reports pages`.
