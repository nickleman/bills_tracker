# Bill Archiving — Design

**Date:** 2026-12-04
**Size:** small change
**Precedes:** GitHub issue #3 (graphs) — charts rely on every payment having a bill.

## Intent

Deleting a bill orphans its payments (they render as "Unknown"). Replace delete with
archive so bill history is never lost and payment→bill lookups always resolve.
Archived bills disappear from day-to-day views but their payment history stays.

## Goals

- Archive / unarchive a bill from the UI and API.
- Archived bills are hidden from: bill list (all status filters), dashboard stats and
  "due soon", payment-form bill dropdown, `GET /api/v1/bills` by default.
- Archived bills' payments still appear on the payments page (and later in charts).
- Hard delete survives only for bills with **no payments** (mistakes/test bills).

## Non-goals / anti-goals

- No cleanup of existing orphaned payments (user confirmed none exist).
- No auto-adjusting of recurring due dates on unarchive — user edits the due date.
- Anti-goal: any path that can still produce a payment whose bill doesn't exist.

## Approaches

- **A. `archived_at: datetime | None` field, independent of status — chosen.**
  Unarchive restores the bill exactly as it was; records when it was archived.
  Cost: every list/count query must filter it — centralised in one helper.
- **B. `archived` as a `BillStatus` value.** Rejected: loses the prior status on
  unarchive and tangles the recurring-bill status logic.
- **C. Separate archive collection.** Rejected: complicates payment lookups and
  charts for no gain.

## Design

**Model** (`app/models/bill.py`): `Bill` gains `archived_at: datetime | None = None`.
Not settable via `BillCreate`/`BillUpdate`. Existing docs lack the field → treated as active.

**Service** (`app/services/bill_service.py`):
- `ACTIVE = {"archived_at": None}` (matches missing or null) merged into every
  list/count query: both branches of `get_all_bills`, `any_bills_exist`, and all
  queries in `get_dashboard_stats`.
- `get_all_bills(..., archived: bool = False)` — when `True`, returns only archived
  bills (sorted by name), ignoring status.
- `archive_bill(db, id)` / `unarchive_bill(db, id)` — set/unset `archived_at`
  (UTC now) and `updated_at`; return the `Bill` or `None` if not found.
- `delete_bill` returns a result distinguishing *not found* / *has payments* /
  *deleted*; refuses when any payment references the bill.
- `get_bill` still returns archived bills (detail page, payment lookups).

**Web** (`app/routes/bills.py`, templates):
- `POST /bills/{id}/archive` → redirect `/bills`; `POST /bills/{id}/unarchive` →
  redirect `/bills/{id}`.
- Bill list: Delete icon → Archive (confirm prompt). New "Archived" filter tab
  (`/bills?archived=1`); archived rows show Unarchive.
- Detail page: Archive button for active bills; for archived bills an "Archived <date>"
  badge plus Unarchive. Delete button shown only when the bill has no payments.
- `POST /bills/{id}/delete` with payments → 409.

**API** (`/api/v1/bills`):
- `GET ?archived=true` lists archived bills; default excludes them.
- `POST /{id}/archive`, `POST /{id}/unarchive` → 200 with bill JSON, 404 if missing.
- `DELETE /{id}` → 409 `{"detail": "Bill has payments; archive it instead"}` when
  payments exist.
- `archived_at` included in bill JSON.

**Tests:** real-Mongo tests for each hidden view (list, each status filter, dashboard
counts, due soon, payment form dropdown, API list), archive/unarchive round-trip
preserving status and due date, delete allowed without payments / 409 with payments,
web and API.

## Left to the builder

- Archive icon choice and exact badge styling (match existing slate/green theme).
- Whether to add an index on `archived_at` (collection is small; optional).
- Payments may still be created against an archived bill via the API (backfilling
  history) — *Claude's call*; only the web dropdown hides them.
