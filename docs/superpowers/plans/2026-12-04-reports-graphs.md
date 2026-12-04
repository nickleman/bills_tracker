# Reports & Graphs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Reports section (Overview / Monthly spend / By bill tabs) with Chart.js charts, a 3-month projection, and matching `/api/v1/reports` JSON endpoints.

**Architecture:** All numbers are computed in `app/services/report_service.py` (pure date/projection helpers + async DB aggregation into Pydantic models in `app/models/report.py`). `app/routes/reports.py` exposes web pages and API endpoints that share those builders; pages embed `model_dump(mode="json")` in `<script type="application/json">` blocks that `app/static/js/reports.js` draws with a vendored Chart.js v4.

**Tech Stack:** FastAPI, pymongo async (`AsyncDatabase`), Pydantic v2, python-dateutil `relativedelta`, Jinja2 + Tailwind v4, htmx 2, Chart.js 4 (UMD), pytest-asyncio (auto mode) against real MongoDB.

**Spec:** `docs/superpowers/specs/2026-12-04-reports-graphs-design.md` (layout reference: `docs/superpowers/specs/2026-12-04-reports-mockups/OptionB-*.dc.html`)

## Global Constraints

- Python 3.11-compatible; type hints everywhere; async routes.
- pymongo directly — no ODM. All DB access in `app/services/`. Routes never query Mongo.
- No DB mocking in tests; use the `client` fixture (wipes `bills`/`payments` per test). Service tests get the DB via `from app.database import get_database` after requesting `client`.
- Report tests insert bills/payments **directly** into `db.bills` / `db.payments` (not via the API — creating a payment through the API advances a recurring bill's `due_date`). Payments store `bill_id` as a **string**; `paid_date`/`due_date` are naive datetimes at midnight.
- `today` is always injected: services take `today: date`; routes get it from the `get_today()` dependency in `app/routes/reports.py`, which tests override with `app.dependency_overrides[get_today] = lambda: date(2026, 12, 4)` (a Friday).
- Range: `range=6m|12m|24m|all`, default `12m`; invalid query value → 422 (pages and API). Page cookie `reports_range`, max_age 1 year, samesite lax, set only when `range` is in the query; an invalid cookie value falls back to `12m`.
- Category order and colours, fixed: Rent `#257de0`, Loan `#f2a600`, Utilities `#f47230`, Insurance `#00b894`, Subscription `#ee7fac`, Other `#008a17`. Paid series `#15803d` (green-700); projected = same colour at ~45% opacity with dashed border.
- Text uses slate inks, never series colours. Each `<canvas>` has `role="img"` and an `aria-label`.
- Rebuild CSS with `./scripts/build-css.sh` after adding Tailwind classes; commit `app/static/css/site.css`.
- New code ruff-clean (`uv run ruff check . && uv run ruff format --check <new files>`), no new `ty` diagnostics; don't fix pre-existing findings in untouched code.
- Run tests with `uv run pytest`. Commit messages end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Month-end due dates** (monthly bill due Jan 31) must project Feb 28 then Mar 31 — compute `due + k·delta`, never iterate `d += delta` (drift). Test in Task 1.
2. **Payments on the range's last day** (today, any time of day) and on the first of the start month are included; a payment dated tomorrow is not. Test in Task 2.
3. **`prior_12 == 0`** → `change_pct` None, shown "—", and sorts last under "Biggest change"; never a ZeroDivisionError. Tests in Tasks 1 and 3.
4. **Archived bills**: history stays in monthly/category/weekly/method numbers; excluded from projection, from the bill list unless `archived=true`, and from the default-bill pick; still viewable via `?bill=`. Tests in Tasks 2, 3, 7.
5. **No payments at all** (`range=all`, empty DB) → every page renders 200 with "No payments in this period." and the projection; bad/unknown `bill` id → 404, never 500. Tests in Tasks 2, 5, 7.

---

### Task 1: Pure date & projection helpers

**Files:**
- Create: `app/services/report_service.py`
- Test: `tests/test_report_helpers.py` (create; plain sync tests, no DB)

**Interfaces:**
- Produces (in `app/services/report_service.py`):
  - `RangeKey = Literal["6m", "12m", "24m", "all"]`
  - `def month_start(d: date) -> date`
  - `def resolve_range(key: RangeKey, today: date, earliest_payment: date | None) -> tuple[date, date]` — returns `(start, end)`, `end == today`.
  - `def month_starts(start: date, end: date) -> list[date]` — first-of-month for every month touching `[start, end]`.
  - `def horizon_end(today: date) -> date` — last day of the month 3 months after today's month.
  - `def project_occurrences(due: date, delta: relativedelta | None, today: date, horizon: date) -> list[date]` — `delta=None` means non-recurring. An overdue occurrence is returned dated `today`.
  - `def week_starts(today: date, count: int) -> list[date]` — Mondays, oldest first, last is this week's Monday.
  - `def change_pct(trailing: float, prior: float) -> int | None`
  - `def average_of_last(amounts_newest_first: list[float], n: int = 3) -> float | None`

- [ ] **Step 1: Write the failing tests** (`T = date(2026, 12, 4)`)

```python
def test_resolve_range():
    assert resolve_range("12m", T, None) == (date(2026, 1, 1), T)
    assert resolve_range("6m", T, None) == (date(2026, 7, 1), T)
    assert resolve_range("24m", T, None) == (date(2025, 1, 1), T)
    assert resolve_range("all", T, date(2024, 3, 15)) == (date(2024, 3, 1), T)
    assert resolve_range("all", T, None) == (date(2026, 12, 1), T)

def test_month_starts_spans_year():
    assert month_starts(date(2026, 10, 1), date(2027, 1, 15)) == [
        date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)]

def test_horizon_end():
    assert horizon_end(T) == date(2027, 3, 31)

M = relativedelta(months=1)

def test_project_monthly_future():
    assert project_occurrences(date(2026, 12, 20), M, T, horizon_end(T)) == [
        date(2026, 12, 20), date(2027, 1, 20), date(2027, 2, 20), date(2027, 3, 20)]

def test_project_month_end_no_drift():
    assert project_occurrences(date(2027, 1, 31), M, T, horizon_end(T)) == [
        date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31)]

def test_project_overdue_counts_once_then_continues():
    assert project_occurrences(date(2026, 10, 15), M, T, horizon_end(T)) == [
        T, date(2026, 12, 15), date(2027, 1, 15), date(2027, 2, 15), date(2027, 3, 15)]

def test_project_due_today_is_not_overdue():
    assert project_occurrences(T, M, T, horizon_end(T))[0:2] == [T, date(2027, 1, 4)]

def test_project_weekly():
    occ = project_occurrences(date(2026, 12, 7), relativedelta(weeks=1), T, horizon_end(T))
    assert len(occ) == 17 and occ[0] == date(2026, 12, 7) and occ[-1] == date(2027, 3, 29)

def test_project_yearly_outside_horizon():
    assert project_occurrences(date(2027, 7, 1), relativedelta(years=1), T, horizon_end(T)) == []

def test_project_non_recurring():
    h = horizon_end(T)
    assert project_occurrences(date(2026, 11, 1), None, T, h) == [T]
    assert project_occurrences(date(2027, 2, 10), None, T, h) == [date(2027, 2, 10)]
    assert project_occurrences(date(2027, 6, 1), None, T, h) == []

def test_week_starts():
    w = week_starts(T, 12)
    assert len(w) == 12 and w[0] == date(2026, 9, 14) and w[-1] == date(2026, 11, 30)

def test_change_pct():
    assert change_pct(1200, 1000) == 20
    assert change_pct(900, 1000) == -10
    assert change_pct(500, 0) is None

def test_average_of_last():
    assert average_of_last([120, 110, 100, 90]) == 110
    assert average_of_last([50]) == 50
    assert average_of_last([]) is None
```

- [ ] **Step 2: Run** `uv run pytest tests/test_report_helpers.py -v` — expect ImportError/FAIL.
- [ ] **Step 3: Implement the helpers.** `project_occurrences`: if `delta is None` → `[today if due < today else due]` filtered to `<= horizon`. Recurring: start list with `today` if `due < today`; find smallest `k >= 0` with `due + delta * k >= today`; append `due + delta * k` for increasing `k` while `<= horizon`. `change_pct` rounds with `round()`.
- [ ] **Step 4: Run** the tests — expect PASS.
- [ ] **Step 5: Commit** `feat: report date and projection helpers`.

---

### Task 2: Report models + monthly & summary builders

**Files:**
- Create: `app/models/report.py`
- Modify: `app/services/report_service.py`
- Create: `tests/report_fixtures.py` — `make_bill`, `make_payment`, `seed_monthly(db) -> dict[str, str]` (name → id); later tasks import from here
- Test: `tests/test_report_service.py` (create)

**Interfaces:**
- Consumes: Task 1 helpers; `Bill`, `BillCategory`, `BillFrequency.as_delta()`, `PaymentMethod.label`.
- Produces in `app/models/report.py` (all `BaseModel`):
  - `CATEGORY_ORDER: list[BillCategory]` = rent, loan, utilities, insurance, subscription, other; `CATEGORY_COLORS: dict[BillCategory, str]` (Global Constraints values); `def category_label(c: BillCategory) -> str` (`c.value.title()`).
  - `MonthPoint`: `month: date`, `label: str` (`"%b %Y"`, e.g. `"Dec 2026"`), `paid: float`, `projected: float`, `is_current: bool`, `is_future: bool`, `paid_by_category: dict[BillCategory, float]`, `projected_by_category: dict[BillCategory, float]` (both dicts carry all six keys).
  - `CategoryRow`: `category: BillCategory`, `label: str`, `color: str`, `last_month: float`, `monthly_average: float`, `total: float`, `next_projected: float`.
  - `MonthlyReport`: `start: date`, `end: date`, `months: list[MonthPoint]`, `categories: list[CategoryRow]`, `has_payments: bool`.
  - `NamedAmount`: `name: str`, `amount: float`; `WeekPoint`: `week_start: date`, `label: str` (`"%b %d"`), `total: float`; `NamedCount`: `name: str`, `count: int`.
  - `SummaryReport`: `paid_this_month: float`, `paid_this_month_count: int`, `last_month: float`, `projected_next_month: float`, `monthly_average: float`, `category_totals: list[NamedAmount]`, `weekly: list[WeekPoint]`, `methods: list[NamedCount]`, `has_payments: bool`.
- Produces in `report_service.py`:
  - `async def get_range(db: AsyncDatabase, key: RangeKey, today: date) -> tuple[date, date]` (looks up earliest `paid_date` for `all`).
  - `async def get_projection(db: AsyncDatabase, today: date) -> dict[date, dict[BillCategory, float]]` — month start → category → projected amount, for the current month and the next 3 (all keys present, zero-filled).
  - `async def get_monthly_report(db, start: date, end: date, today: date) -> MonthlyReport`
  - `async def get_summary_report(db, start: date, end: date, today: date) -> SummaryReport`

Rules (from the spec, binding): payments in scope `start <= paid_date < end + 1 day`, archived bills included, category = bill's current category. `months` = `month_starts(start, end)` + the next 3 months. Current month: `paid` = actual, `projected` = projection; future months: `paid` 0. Past months: `projected` 0. Projection excludes archived bills; amount per occurrence = `average_of_last` over the bill's payments (all dates, newest first) else `bill.amount`; non-recurring bills project only when status is `upcoming` or `overdue`. Averages use complete months in range (exclude the current month); none → 0. `categories` omits rows whose `total` and `next_projected` are both 0. `category_totals` omits zeros, sorted desc. `methods` sorted by count desc, `name` = `PaymentMethod.label`. `weekly` = `week_starts(today, 12)`, independent of range. `has_payments` = any payment in range.

- [ ] **Step 1: Write the failing tests.** In `tests/report_fixtures.py`: `make_bill(db, **fields) -> str` (inserts a full bill doc with defaults incl. `created_at`/`updated_at`; returns str id), `make_payment(db, bill_id, paid: datetime, amount, method="card")`, and `seed_monthly(db)` with this data, `T = date(2026, 12, 4)`:
  - A "Electric": utilities, recurring monthly, due 2026-12-20, amount 100; payments Jun 20 90, Jul 20 100, Aug 20 110, Nov 20 120 (2026; method card).
  - B "Rent": rent, recurring monthly, due 2027-01-01, amount 1500; payments Nov 1 1500, Dec 1 1500 (method bank_transfer).
  - C "Old insurance": insurance, non-recurring, status upcoming, due 2026-12-10, amount 300, `archived_at` set; payment Sep 5 300 (method check).

```python
async def test_monthly_report_6m(client):
    db = get_database(); await seed(db)
    r = await report_service.get_monthly_report(db, date(2026, 7, 1), T, T)
    assert [m.label for m in r.months] == ["Jul 2026", "Aug 2026", "Sep 2026", "Oct 2026",
        "Nov 2026", "Dec 2026", "Jan 2027", "Feb 2027", "Mar 2027"]
    assert [m.paid for m in r.months] == [100, 110, 300, 0, 1620, 1500, 0, 0, 0]
    assert [m.projected for m in r.months] == [0, 0, 0, 0, 0, 110, 1610, 1610, 1610]
    assert r.months[5].is_current and r.months[6].is_future
    assert r.months[2].paid_by_category[BillCategory.insurance] == 300
    rows = {c.category: c for c in r.categories}
    assert [c.category for c in r.categories] == [BillCategory.rent, BillCategory.utilities, BillCategory.insurance]
    assert (rows[BillCategory.utilities].last_month, rows[BillCategory.utilities].monthly_average,
            rows[BillCategory.utilities].total, rows[BillCategory.utilities].next_projected) == (120, 66, 330, 110)
    assert (rows[BillCategory.rent].monthly_average, rows[BillCategory.rent].total) == (300, 3000)
    assert rows[BillCategory.insurance].next_projected == 0  # archived: no projection

async def test_summary_report(client):
    db = get_database(); await seed(db)
    s = await report_service.get_summary_report(db, date(2026, 7, 1), T, T)
    assert (s.paid_this_month, s.paid_this_month_count, s.last_month) == (1500, 1, 1620)
    assert (s.projected_next_month, s.monthly_average) == (1610, 426)
    assert [(c.name, c.amount) for c in s.category_totals] == [("Rent", 3000), ("Utilities", 330), ("Insurance", 300)]
    assert [(m.name, m.count) for m in s.methods] == [("Card", 3), ("Bank Transfer", 2), ("Check", 1)]
    assert len(s.weekly) == 12 and s.weekly[-1].total == 1500 and s.weekly[0].week_start == date(2026, 9, 14)

async def test_range_all_starts_at_earliest_payment(client):
    db = get_database(); await seed(db)
    assert await report_service.get_range(db, "all", T) == (date(2026, 6, 1), T)

async def test_range_boundaries(client):  # Review Focus 2
    # payments at datetime(2026,7,1,0,0), datetime(2026,12,4,23,30) count; datetime(2026,12,5) does not
    ...assert monthly Jul paid and Dec paid include the first two, total excludes the third

async def test_empty_db(client):  # Review Focus 5
    r = await report_service.get_monthly_report(db, date(2026, 12, 1), T, T)
    assert r.has_payments is False and len(r.months) == 4 and r.categories == []
    s = await report_service.get_summary_report(db, date(2026, 12, 1), T, T)
    assert s.monthly_average == 0 and s.methods == [] and len(s.weekly) == 12

async def test_projection_uses_bill_amount_without_payments_and_skips_paid_nonrecurring(client):
    # recurring monthly "Gym" subscription due 2027-01-15 amount 40, no payments → Jan/Feb/Mar subscription 40 each
    # non-recurring status "paid" bill due 2027-01-10 → contributes nothing
```

  Fill in the two `...`/comment tests with concrete assertions in the same style.
- [ ] **Step 2: Run** `uv run pytest tests/test_report_service.py -v` — expect FAIL.
- [ ] **Step 3: Implement** the models and the four async functions. Load bills once into a dict keyed by str id; fetch in-range payments with one `find` on `paid_date` bounds (naive `datetime.combine`). Round money to 2 dp at the model boundary.
- [ ] **Step 4: Run** the tests — PASS; also `uv run pytest` (full suite) — PASS.
- [ ] **Step 5: Commit** `feat: monthly and summary report builders`.

---

### Task 3: Bill rows & bill detail builders

**Files:**
- Modify: `app/models/report.py`, `app/services/report_service.py`
- Modify: `tests/report_fixtures.py` — add `seed_bills(db) -> dict[str, str]` (the data below)
- Test: `tests/test_report_bills.py` (create)

**Interfaces:**
- Produces in `app/models/report.py`:
  - `BillSort = Literal["name", "change", "spend", "recent"]`
  - `BillRow`: `id: str`, `name: str`, `category: BillCategory`, `category_label: str`, `archived: bool`, `last_payment_amount: float | None`, `last_payment_date: date | None`, `trailing_12: float`, `prior_12: float`, `change_pct: int | None`.
  - `PaymentPoint`: `date: date`, `amount: float`; `RecentPayment`: `date: date`, `amount: float`, `method: str` (label).
  - `BillDetail`: `row: BillRow`, `frequency: str | None` (e.g. `"Monthly"`), `autopay: bool`, `autopay_method: str | None` (label), `average: float | None`, `highest: PaymentPoint | None`, `lowest: PaymentPoint | None`, `count: int`, `points: list[PaymentPoint]` (in range, oldest first), `recent: list[RecentPayment]` (5 newest, any date).
- Produces in `report_service.py`:
  - `async def get_bill_rows(db, today: date, q: str | None = None, category: BillCategory | None = None, sort: BillSort = "name", include_archived: bool = False) -> list[BillRow]`
  - `async def get_bill_detail(db, bill_id: str, start: date, end: date, today: date) -> BillDetail | None` — None for invalid or unknown id; archived bills are returned.
  - `async def default_bill_id(db) -> str | None` — bill of the most recent payment among non-archived bills; else first non-archived bill by name; else None.

Windows: `trailing_12` = payments with `today - 1 year < paid_date <= today`; `prior_12` = `today - 2 years < paid_date <= today - 1 year`. Sorts: name (case-insensitive asc); change (abs desc, None last, ties by name); spend (`trailing_12` desc, ties by name); recent (`last_payment_date` desc, never-paid last by name). `q` = case-insensitive substring of name.

- [ ] **Step 1: Write the failing tests.** Data, `T = date(2026, 12, 4)`: "Electric" utilities monthly — payments 2025-06-10 100 (card), 2026-06-10 130 (card); "Netflix" subscription — 2026-11-01 50; "Zoo Insurance" insurance — no payments; "Old Gym" subscription archived — 2026-12-02 200.

```python
async def test_rows_by_name_excludes_archived(client):
    rows = await report_service.get_bill_rows(db, T)
    assert [r.name for r in rows] == ["Electric", "Netflix", "Zoo Insurance"]
    e, n, z = rows
    assert (e.trailing_12, e.prior_12, e.change_pct) == (130, 100, 30)
    assert n.change_pct is None and z.last_payment_amount is None and z.change_pct is None

async def test_rows_sorts(client):
    names = lambda rows: [r.name for r in rows]
    assert names(await report_service.get_bill_rows(db, T, sort="change")) == ["Electric", "Netflix", "Zoo Insurance"]
    assert names(await report_service.get_bill_rows(db, T, sort="spend")) == ["Electric", "Netflix", "Zoo Insurance"]
    assert names(await report_service.get_bill_rows(db, T, sort="recent")) == ["Netflix", "Electric", "Zoo Insurance"]

async def test_rows_filters(client):
    assert [r.name for r in await report_service.get_bill_rows(db, T, q="NET")] == ["Netflix"]
    assert [r.name for r in await report_service.get_bill_rows(db, T, category=BillCategory.insurance)] == ["Zoo Insurance"]
    assert "Old Gym" in [r.name for r in await report_service.get_bill_rows(db, T, include_archived=True)]

async def test_detail(client):
    d = await report_service.get_bill_detail(db, electric_id, date(2025, 1, 1), T, T)
    assert (d.average, d.count) == (115, 2)
    assert d.highest == PaymentPoint(date=date(2026, 6, 10), amount=130)
    assert d.lowest == PaymentPoint(date=date(2025, 6, 10), amount=100)
    assert [p.date for p in d.points] == [date(2025, 6, 10), date(2026, 6, 10)]
    assert d.recent[0] == RecentPayment(date=date(2026, 6, 10), amount=130, method="Card")
    empty = await report_service.get_bill_detail(db, electric_id, date(2026, 7, 1), T, T)
    assert empty.count == 0 and empty.average is None and empty.highest is None and empty.points == []

async def test_detail_unknown_and_invalid(client):
    assert await report_service.get_bill_detail(db, "nope", date(2026, 1, 1), T, T) is None
    assert await report_service.get_bill_detail(db, str(ObjectId()), date(2026, 1, 1), T, T) is None

async def test_detail_archived_bill_is_returned(client): ...  # Old Gym → row.archived is True

async def test_default_bill_id(client):
    assert await report_service.default_bill_id(db) == netflix_id   # Old Gym's newer payment ignored
    # empty DB → None
```

- [ ] **Step 2: Run** `uv run pytest tests/test_report_bills.py -v` — FAIL.
- [ ] **Step 3: Implement** the models and functions (load all payments once per call, group by `bill_id` in Python).
- [ ] **Step 4: Run** the tests and full suite — PASS.
- [ ] **Step 5: Commit** `feat: per-bill report rows and detail`.

---

### Task 4: Reports JSON API

**Files:**
- Create: `app/routes/reports.py`
- Modify: `app/main.py` (include `reports.api_router` with `prefix="/api/v1"`)
- Test: `tests/test_reports_api.py` (create)

**Interfaces:**
- Consumes: Tasks 1–3 service functions and models.
- Produces in `app/routes/reports.py`:
  - `def get_today() -> date` (returns `date.today()`) — FastAPI dependency, overridden in tests.
  - `api_router = APIRouter(prefix="/reports", tags=["reports-api"])` with:
    - `GET /summary?range=` → `SummaryReport`
    - `GET /monthly?range=` → `MonthlyReport`
    - `GET /bills?q=&category=&sort=&archived=` → `list[BillRow]` (`archived: bool = False`, `sort: BillSort = "name"`)
    - `GET /bills/{bill_id}?range=` → `BillDetail`, 404 `{"detail": "Bill not found"}`
  - `range: RangeKey = Query("12m")` so invalid values 422 automatically.
  - `web_router = APIRouter(tags=["reports-web"])` created here (empty; filled in Task 5).

- [ ] **Step 1: Write the failing tests** (fixture overriding `get_today` to `date(2026, 12, 4)`, cleared after; `seed_monthly` for summary/monthly, `seed_bills` for bills):
  - `GET /api/v1/reports/summary` → 200, keys `paid_this_month`, `weekly`, `methods`, `category_totals`; `len(weekly) == 12`.
  - `GET /api/v1/reports/monthly?range=6m` → `len(months) == 9` (6 range + 3 projected); default range (12m) → 15.
  - `GET /api/v1/reports/monthly?range=3y` → 422; same for `/summary` and `/bills/{id}`.
  - `GET /api/v1/reports/bills?sort=recent&q=net` → names `["Netflix"]`; `sort=bogus` → 422; `archived=true` includes the archived bill.
  - `GET /api/v1/reports/bills/{id}` → 200 with `row.name`; `/bills/notanid` and `/bills/<random ObjectId>` → 404.
- [ ] **Step 2: Run** `uv run pytest tests/test_reports_api.py -v` — FAIL.
- [ ] **Step 3: Implement** the router and register it in `app/main.py`.
- [ ] **Step 4: Run** the tests and full suite — PASS.
- [ ] **Step 5: Commit** `feat: reports JSON API`.

---

### Task 5: Reports shell, Chart.js, Overview page

**Files:**
- Create: `app/static/js/vendor/chart.umd.min.js` (Chart.js 4.x UMD from `https://cdn.jsdelivr.net/npm/chart.js@4/dist/chart.umd.min.js`; note the exact version in the commit message)
- Create: `app/static/js/reports.js`
- Create: `app/templates/reports/_layout.html`, `app/templates/reports/overview.html`
- Modify: `app/templates/base.html` (Reports sidebar link after Payments, active when `'/reports' in request.url.path`, bar-chart icon)
- Modify: `app/views.py` (Jinja global `query_with`)
- Modify: `app/routes/reports.py` (web routes), `app/main.py` (include `reports.web_router`)
- Modify: `app/static/css/site.css` (rebuilt)
- Test: `tests/test_reports_pages.py` (create)

**Interfaces:**
- Produces:
  - `def query_with(params: Mapping[str, str], **overrides: str | None) -> str` in `app/views.py`, registered as a Jinja global: returns `"?" + urlencode(...)` of `params` with overrides applied (`None` removes the key); used for range pills (keep all other params) and tab links (keep only `range`).
  - In `reports.py`: `async def page_range(range: RangeKey | None = Query(None), reports_range: str | None = Cookie(None)) -> RangeKey` dependency resolving query → valid cookie → `"12m"`; a helper that sets the cookie on the response when `range` was in the query.
  - `GET /reports` → `reports/overview.html`.
  - `_layout.html` (extends `base.html`): header "Reports" + subtitle, range pills (6 mo / 12 mo / 24 mo / All, active pill highlighted green), tab bar (Overview `/reports`, Monthly spend `/reports/monthly`, By bill `/reports/bills`, active tab underlined), `{% block report %}`, and loads `/static/js/vendor/chart.umd.min.js` + `/static/js/reports.js` in `{% block scripts %}`.
  - Chart contract for `reports.js`: every `<canvas data-chart="<kind>" data-source="<script id>">` is drawn from `JSON.parse(document.getElementById(source).textContent)`. Kinds: `monthly-total` (stacked Paid `#15803d` + Projected same green ~45% alpha with dashed border; data = `MonthlyReport.months`), `monthly-category` (Task 6), `category-bars` (horizontal, `SummaryReport.category_totals`, colours by category), `weekly` (bars, `SummaryReport.weekly`), `methods` (horizontal, `SummaryReport.methods`, slate), `bill-line` (Task 7). Bars: 4 px rounded data-ends, 2 px gaps (`borderColor` white, `borderWidth` 2 on stacked), recessive grid, `$` tick/tooltip formatting. Charts are keyed by canvas id in a `window.reportCharts` map so Task 6's chips can toggle datasets.
  - Overview embeds `<script type="application/json" id="report-summary">{{ summary | tojson }}</script>` and `id="report-monthly"` with `model_dump(mode="json")` of each.

Overview content per spec "Pages → Overview": four tiles (Paid this month + count, Last month, Projected next month in green, Monthly average), Monthly spend chart with legend "Paid" / "Projected from recurring bills" and a disabled checkbox labelled "Trend line (later)", Spend by category, Weekly totals (card says "Last 12 weeks"), Payment methods. Match `OptionB-Overview.dc.html` layout with Tailwind classes. When `has_payments` is false, each chart card except Monthly spend shows "No payments in this period." instead of a canvas; Monthly spend still renders (projection).

- [ ] **Step 1: Write the failing tests** (same `get_today` override fixture as Task 4; data from `seed_monthly`):
  - `GET /reports` → 200; contains `"Reports"`, `id="report-summary"`, `id="report-monthly"`, `data-chart="monthly-total"`, `Trend line (later)`, `chart.umd.min.js`; sidebar has `href="/reports"`.
  - The embedded `report-summary` JSON (parse it out of the HTML) has `paid_this_month == 1500` for the Task 2 seed.
  - `GET /reports?range=6m` → `set-cookie` contains `reports_range=6m`; the 6 mo pill is the active one. Follow-up request with cookie `reports_range=24m` and no query → embedded monthly has `len(months) == 27`; cookie `reports_range=bogus` → 15 (12m default), no error.
  - `GET /reports?range=3y` → 422.
  - Empty DB → 200 and `No payments in this period.` present; `data-chart="monthly-total"` still present.
  - Every `<canvas` in the page has `role="img"` and `aria-label=`.
  - Unit test `query_with({"range": "6m", "bill": "x"}, range="12m") == "?range=12m&bill=x"` and `query_with({"bill": "x"}, bill=None) == "?"` (or `""` — pick one and assert it).
- [ ] **Step 2: Run** `uv run pytest tests/test_reports_pages.py -v` — FAIL.
- [ ] **Step 3: Implement** vendor file, `reports.js`, templates, sidebar link, `query_with`, web route; register `web_router`.
- [ ] **Step 4: Run** `./scripts/build-css.sh`, then the tests and full suite — PASS. Start the app (`uv run main.py`) and `curl -s localhost:8080/reports | head` plus `curl -sI localhost:8080/static/js/vendor/chart.umd.min.js` (200) to smoke-check; stop it.
- [ ] **Step 5: Commit** `feat: reports overview page with Chart.js`.

---

### Task 6: Monthly spend page

**Files:**
- Create: `app/templates/reports/monthly.html`
- Modify: `app/routes/reports.py`, `app/static/js/reports.js`, `app/static/css/site.css` (rebuilt)
- Test: `tests/test_reports_pages.py`

**Interfaces:**
- Consumes: `_layout.html`, `page_range`, chart contract, `MonthlyReport`, `CATEGORY_ORDER`/`CATEGORY_COLORS`.
- Produces: `GET /reports/monthly` → `reports/monthly.html`; chart kind `monthly-category`: one dataset per category in `CATEGORY_ORDER` and colour (all six always, so colours never shift), stacked; past/current paid segments solid, projected segments (current-month remainder and future months) same colour at ~45% opacity with dashed border; 2 px white gaps. Category chips: `<label><input type="checkbox" checked data-toggle-dataset="<index>" data-chart-id="<canvas id>"> Rent</label>` with a colour swatch; toggling calls `chart.setDatasetVisibility` + `update()` (both projected and paid datasets of that category).

Page per spec "Pages → Monthly spend": Total monthly spend (`monthly-total`, larger) with projection footnote; Monthly spend by category with chips + legend; table of `MonthlyReport.categories` (Category with swatch, Last complete month, Monthly average, Total in range, Next month projected). Layout per `OptionB-Monthly.dc.html`.

- [ ] **Step 1: Write the failing tests:** `GET /reports/monthly?range=6m` (Task 2 seed) → 200; contains `data-chart="monthly-total"`, `data-chart="monthly-category"`, six `data-toggle-dataset` chips in order Rent, Loan, Utilities, Insurance, Subscription, Other; table row for Utilities shows `$330.00` and `$66.00`; Monthly tab is the active tab; range pills link to `/reports/monthly?range=...`. Empty DB → 200 with `No payments in this period.` for the category card and an empty-table message.
- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement** route, template, JS kind and chip toggling.
- [ ] **Step 4:** `./scripts/build-css.sh`; tests and full suite — PASS.
- [ ] **Step 5: Commit** `feat: monthly spend report with category stacks`.

---

### Task 7: By bill page with htmx-filtered list

**Files:**
- Create: `app/templates/reports/bills.html`, `app/templates/reports/_bill_list.html`
- Modify: `app/routes/reports.py`, `app/static/js/reports.js`, `app/static/css/site.css` (rebuilt)
- Test: `tests/test_reports_pages.py`

**Interfaces:**
- Consumes: `get_bill_rows`, `get_bill_detail`, `default_bill_id`, `BillSort`, `query_with`.
- Produces:
  - `GET /reports/bills?bill=&q=&category=&sort=&archived=&range=` → full page. `category` accepts `""` as "All" (parse empty string to None; invalid non-empty value → 422). No `bill` → `default_bill_id`; still None → empty state "No bills yet." Unknown/invalid `bill` → 404.
  - `GET /reports/bills/list` (same params) → `_bill_list.html` partial only, with response header `HX-Push-Url: /reports/bills<query_with(params)>` so the address bar shows the page URL, not the partial's. Unknown `bill` here is not an error (just no highlighted row).
  - Chart kind `bill-line`: data = `BillDetail` JSON in `id="report-bill"`; line of `points` (x = date label, y = amount; 2 px line, ≥ 8 px point radius, `#15803d`), plus a dashed horizontal dataset at `average`; tooltip nearest point.
- Left panel per spec: search input (`name="q"`), Category select (All + each category label), Sort select (Name / Biggest change / Highest spend / Recently paid → `name|change|spend|recent`), "N active" count, "Include archived bills" checkbox (`name="archived" value="true"`), hidden `bill` and `range` inputs; the form uses `hx-get="/reports/bills/list" hx-target="#bill-list" hx-trigger="input changed delay:200ms, change"`. List `#bill-list` scrolls independently (`max-h-[560px] overflow-y-auto`). Row: name, category, last amount (`currency` filter) or "—", `±X% vs last yr` or "—"; links to `/reports/bills` + `query_with(params, bill=row.id)`; selected row highlighted.
- Right panel: name, "category · frequency · autopay (method)" line (omit absent parts), tiles Average / Highest (date) / Lowest (date) / Payments, `bill-line` canvas (or "No payments in this period." when `count == 0`), 5 most recent payments (date · amount · method). Layout per `OptionB-ByBill.dc.html`.

- [ ] **Step 1: Write the failing tests** (`seed_bills`):
  - `GET /reports/bills` → 200, Netflix selected (default bill), embedded `report-bill` JSON `row.name == "Netflix"`, `3 active` shown, list contains Electric/Netflix/Zoo Insurance not Old Gym.
  - `GET /reports/bills?bill=<electric>&range=24m` → stats show `$115.00`, `$130.00`, `$100.00`; recent list shows `Card`; Electric row has `+30% vs last yr`; Zoo Insurance row shows `—`.
  - `GET /reports/bills?bill=<old gym>` → 200 (archived bill viewable while not listed).
  - `GET /reports/bills?bill=nope` and `?bill=<random ObjectId>` → 404.
  - `GET /reports/bills/list?q=net&sort=recent&range=6m` → 200, no `<html`, contains Netflix only, header `hx-push-url` == `/reports/bills?q=net&sort=recent&range=6m` (order may follow input order; assert parsed query params instead of the raw string).
  - `GET /reports/bills/list?archived=true` contains Old Gym; `?category=` (empty) returns all three; `?category=bogus` → 422; `?bill=nope` → 200.
  - Empty DB `GET /reports/bills` → 200 with `No bills yet.`
- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement** routes, templates, JS kind.
- [ ] **Step 4:** `./scripts/build-css.sh`; full suite; `uv run pytest --cov=app --cov-report=term-missing` — `report_service.py`, `routes/reports.py`, `models/report.py` at or near 100% (report any uncovered lines); `uv run ruff check .`; `ty check` shows no new diagnostics.
- [ ] **Step 5: Commit** `feat: by-bill report with htmx bill picker`.
