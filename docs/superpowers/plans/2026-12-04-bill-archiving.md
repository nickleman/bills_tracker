# Bill Archiving Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace bill deletion with archiving so payments never lose their bill; hard delete only for bills with no payments.

**Architecture:** A nullable `archived_at` field on bill documents, independent of `status`. One `ACTIVE` filter dict in `bill_service.py` is merged into every list/count query. Web and API routes in `app/routes/bills.py` gain archive/unarchive endpoints; delete is guarded.

**Tech Stack:** FastAPI, pymongo async (`AsyncDatabase`), Pydantic v2, Jinja2 + Tailwind, pytest-asyncio (auto mode) against a real MongoDB.

**Spec:** `docs/superpowers/specs/2026-12-04-bill-archiving-design.md`

## Global Constraints

- Python 3.11-compatible code; type hints everywhere.
- pymongo directly — no ODM. All DB access stays in `app/services/`.
- No DB mocking in tests; use the `client` fixture (it wipes `bills`/`payments` per test). Service-level tests get the DB via `from app.database import get_database` after requesting `client`.
- Do not "fix" pre-existing ruff/ty findings in untouched code; new code must be ruff-clean and add no new `ty` diagnostics.
- Run tests with `uv run pytest`.
- Commit messages end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Legacy bills** with no `archived_at` key in Mongo must be treated as active everywhere (`{"archived_at": None}` matches missing and null) — test in Task 1.
2. **Recurring paid-this-cycle branch** of `get_all_bills(status="paid")` and the `recurring_paid` loop in dashboard stats must also exclude archived bills — tests in Task 1.
3. **Invalid / unknown ids** on archive, unarchive, delete → 404, never 500 — tests in Tasks 2 and 3.
4. **Archive/unarchive is idempotent** and never changes `status` or `due_date` — test in Task 1.
5. **`PUT /api/v1/bills/{id}` cannot set `archived_at`** (field not on `BillUpdate`; extra keys ignored) — test in Task 2.

---

### Task 1: Model + service layer

**Files:**
- Modify: `app/models/bill.py` (class `Bill`, ~line 79)
- Modify: `app/services/bill_service.py`
- Test: `tests/test_bill_archiving.py` (create)

**Interfaces:**
- Produces (all in `app/services/bill_service.py`):
  - `ACTIVE: dict = {"archived_at": None}`
  - `class DeleteResult(enum.StrEnum)` with members `deleted`, `not_found`, `has_payments` (StrEnum is available in 3.11).
  - `async def get_all_bills(db, status: str | None = None, archived: bool = False) -> list[Bill]` — `archived=True` returns only archived bills sorted by `name` ascending, ignoring `status`.
  - `async def archive_bill(db, bill_id: str) -> Bill | None`
  - `async def unarchive_bill(db, bill_id: str) -> Bill | None`
  - `async def bill_has_payments(db, bill_id: str) -> bool`
  - `async def delete_bill(db, bill_id: str) -> DeleteResult` (return type changes from `bool`)
  - `Bill.archived_at: datetime | None = None`

- [ ] **Step 1: Write failing tests** in `tests/test_bill_archiving.py`. Create bills via `POST /api/v1/bills` (copy the `BILL_PAYLOAD`/`create_bill` helper pattern from `tests/test_bills.py`), payments via `POST /api/v1/payments`. Tests:
  - `test_archive_sets_archived_at_and_preserves_status_and_due_date` — archive; `archived_at` is not None; `status` and `due_date` equal pre-archive values.
  - `test_unarchive_clears_archived_at` — archive then unarchive → `archived_at is None`, status/due_date unchanged.
  - `test_archive_is_idempotent` — archive twice → second call returns a Bill, still archived.
  - `test_archive_unknown_or_invalid_id_returns_none` — `"nope"` and a fresh `str(ObjectId())` → `None` for both archive and unarchive.
  - `test_get_all_bills_excludes_archived` — two bills, archive one → default list has only the other; `get_all_bills(db, status="upcoming")` likewise.
  - `test_get_all_bills_archived_returns_only_archived_sorted_by_name` — archive "Zeta" and "Alpha" → `[b.name for b in result] == ["Alpha", "Zeta"]`.
  - `test_paid_filter_excludes_archived_recurring_paid_this_cycle` — recurring monthly bill due `now+3d`, payment dated now (bill advances), archive → not in `get_all_bills(db, status="paid")`. (Mirror setup in `tests/test_bills.py` around line 72.)
  - `test_legacy_bill_without_archived_at_field_is_active` — `insert_one` a raw doc with all required fields but no `archived_at` → appears in `get_all_bills(db)`; `any_bills_exist(db)` is True.
  - `test_dashboard_stats_exclude_archived` — one active upcoming bill due `now+3d`, one archived upcoming bill due `now+3d`, one archived recurring paid-this-cycle bill → `get_dashboard_stats(db)` gives `total == 1`, `upcoming == 1`, `paid == 0`, `len(due_soon) == 1`.
  - `test_any_bills_exist_false_when_all_archived`.
  - `test_delete_without_payments_deletes` → `DeleteResult.deleted`, `get_bill` returns None.
  - `test_delete_with_payments_refused` → `DeleteResult.has_payments`, bill still exists.
  - `test_delete_unknown_returns_not_found` — invalid and unknown ids → `DeleteResult.not_found`.

- [ ] **Step 2: Run** `uv run pytest tests/test_bill_archiving.py -v` — expect FAIL (ImportError / AttributeError).

- [ ] **Step 3: Implement.**
  - `Bill`: add `archived_at: datetime | None = None`. Do **not** add it to `BillBase`, `BillCreate` or `BillUpdate`.
  - Merge `ACTIVE` into every query in `get_all_bills` (both `paid` branches and the generic branch), `any_bills_exist`, and every `count_documents`/`find` in `get_dashboard_stats`. `get_bill` stays unfiltered.
  - `archive_bill`: invalid id → None; `update_one` with `$set` `archived_at` = `datetime.now(timezone.utc)` and `updated_at`, **only if** currently unarchived (filter `{"_id": oid, **ACTIVE}`) so re-archiving keeps the original timestamp; then return `get_bill`.
  - `unarchive_bill`: `$set` `archived_at: None`, `updated_at`; return `get_bill`.
  - `bill_has_payments`: `count_documents({"bill_id": bill_id}, limit=1) > 0` (payments store `bill_id` as a string).
  - `delete_bill`: invalid id or missing → `not_found`; has payments → `has_payments`; else delete → `deleted`.

- [ ] **Step 4: Run** `uv run pytest -q` — new tests pass. Existing callers of `delete_bill` in `app/routes/bills.py` still compare truthiness; temporarily update the two call sites to `== DeleteResult.deleted` (behaviour change handled in Tasks 2–3) so the full suite passes.

- [ ] **Step 5: Commit** — `git add app/models/bill.py app/services/bill_service.py app/routes/bills.py tests/test_bill_archiving.py && git commit -m "Add bill archiving to model and service layer"`

---

### Task 2: JSON API

**Files:**
- Modify: `app/routes/bills.py` (api_router section, ~line 191 onward)
- Test: `tests/test_bill_archiving.py` (append class `TestArchiveApi`)

**Interfaces:**
- Consumes: Task 1's `archive_bill`, `unarchive_bill`, `delete_bill -> DeleteResult`, `get_all_bills(..., archived=)`.
- Produces: `GET /api/v1/bills?archived=true`, `POST /api/v1/bills/{id}/archive`, `POST /api/v1/bills/{id}/unarchive`, guarded `DELETE /api/v1/bills/{id}`.

- [ ] **Step 1: Write failing tests:**
  - `test_api_archive_returns_bill_with_archived_at` — 200, `resp.json()["archived_at"]` not None.
  - `test_api_unarchive_returns_bill_without_archived_at` — 200, `archived_at is None`.
  - `test_api_archive_and_unarchive_unknown_id_404` — `"nope"` and `str(ObjectId())` → 404 for both endpoints.
  - `test_api_list_excludes_archived_by_default` / `test_api_list_archived_true_returns_archived_only`.
  - `test_api_get_archived_bill_still_works` — `GET /api/v1/bills/{id}` → 200.
  - `test_api_delete_with_payments_409` — status 409, `resp.json()["detail"] == "Bill has payments; archive it instead"`.
  - `test_api_delete_without_payments_204`, `test_api_delete_unknown_404`.
  - `test_api_put_cannot_set_archived_at` — `PUT` with `{"archived_at": "2025-01-01T00:00:00"}` → bill's `archived_at` stays None.

- [ ] **Step 2: Run** `uv run pytest tests/test_bill_archiving.py::TestArchiveApi -v` — expect FAIL.

- [ ] **Step 3: Implement.** Add `archived: bool = False` query param to `api_list_bills`, pass through. Add the two POST endpoints (404 on None, return `model_dump(by_alias=False)`). Map `DeleteResult` in `api_delete_bill`: `not_found` → 404, `has_payments` → `HTTPException(409, "Bill has payments; archive it instead")`.

- [ ] **Step 4: Run** `uv run pytest -q` — all pass.

- [ ] **Step 5: Commit** — `"Add archive/unarchive API endpoints and guard bill delete"`

---

### Task 3: Web routes + templates

**Files:**
- Modify: `app/routes/bills.py` (web_router: `bills_list`, `bills_detail` ~line 100, `bills_delete`, new archive/unarchive handlers)
- Modify: `app/templates/bills/list.html`, `app/templates/bills/detail.html`
- Test: `tests/test_bill_archiving.py` (append class `TestArchiveWeb`)

**Interfaces:**
- Consumes: Task 1 service functions incl. `bill_has_payments`.
- Produces: `POST /bills/{id}/archive` (303 → `/bills`), `POST /bills/{id}/unarchive` (303 → `/bills/{id}`), `GET /bills?archived=1`; detail template receives `has_payments: bool`; list template receives `archived_view: bool`.

- [ ] **Step 1: Write failing tests:**
  - `test_web_archive_redirects_to_bills` — 303, `location == "/bills"`; bill now archived.
  - `test_web_unarchive_redirects_to_detail` — 303, `location == f"/bills/{id}"`.
  - `test_web_archive_unknown_404` (both endpoints).
  - `test_bills_list_hides_archived` — archived bill's name absent from `GET /bills` text; present in `GET /bills?archived=1`.
  - `test_bills_list_shows_archive_not_delete_button` — `GET /bills` contains `/bills/{id}/archive` and not `/bills/{id}/delete`.
  - `test_archived_list_shows_unarchive` — `GET /bills?archived=1` contains `/bills/{id}/unarchive`.
  - `test_detail_shows_delete_only_without_payments` — no payments: contains `/bills/{id}/delete`; after a payment: does not.
  - `test_detail_archived_shows_badge_and_unarchive` — contains `"Archived"` and `/bills/{id}/unarchive`, not `/bills/{id}/archive"`.
  - `test_web_delete_with_payments_409`, `test_web_delete_unknown_404`.
  - `test_payment_form_dropdown_excludes_archived` — `GET /payments/new` text lacks the archived bill's name.

- [ ] **Step 2: Run** `uv run pytest tests/test_bill_archiving.py::TestArchiveWeb -v` — expect FAIL.

- [ ] **Step 3: Implement routes.** `bills_list` gains `archived: bool = False`, passes it to the service and as `archived_view` to the template. `bills_detail` passes `has_payments`. `bills_delete` maps `DeleteResult` to 404/409 like the API.

- [ ] **Step 4: Implement templates.**
  - `list.html`: add an "Archived" pill after the status pills (active style `bg-slate-800 text-white` when `archived_view`; "All" pill must not be active when `archived_view`). Replace the row's delete form with an archive form (`confirm('Archive {{ bill.name }}?')`, archive-box icon, `hover:text-green-700`); when `archived_view`, show an unarchive form instead.
  - `detail.html`: if `bill.archived_at`, show a slate badge `Archived {{ bill.archived_at | date_fmt }}` near the title and an Unarchive button; else an Archive button (same style as Edit). Delete button only when `not has_payments`.

- [ ] **Step 5: Verify** `uv run pytest -q`, `uv run ruff check app/routes/bills.py app/services/bill_service.py app/models/bill.py tests/test_bill_archiving.py` (only pre-existing findings in untouched lines), `uv run ty check` (no diagnostics beyond the existing 3), `uv run pytest --cov=app --cov-report=term-missing` — new code fully covered.

- [ ] **Step 6: Commit** — `"Archive bills from the web UI; delete only bills without payments"`
