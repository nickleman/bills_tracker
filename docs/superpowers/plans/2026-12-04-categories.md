# User-Managed Categories Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the fixed `BillCategory` enum with a `categories` collection the owner manages (type-to-add on the bill form, a Categories page with rename/recolour/merge/delete), and make Reports work with any number of categories (top 7 + Other in the stacked chart).

**Architecture:** New `app/models/category.py` + `app/services/category_service.py` own all category data and rules. Bills keep storing a category *key* string. Routes load a `CategoryNames` map (key → name, unknown → Other's name) for display. Reports resolve keys/colours via the service and fold small categories server-side.

**Tech Stack:** FastAPI, async pymongo, Pydantic v2, Jinja2, htmx 2, Tailwind v4 (`./scripts/build-css.sh`), Chart.js 4 (vendored), pytest-asyncio against real MongoDB.

**Spec:** `docs/superpowers/specs/2026-12-04-categories-design.md` (read the whole spec — it is short and every rule in it binds).

## Global Constraints

- Python 3.11-compatible, type hints everywhere, async routes; layering routes → services → MongoDB. `uv run ruff check` clean on changed lines, `uv run ty check` adds no new errors (two pre-existing: `Bill(**created)` in bill_service.py, one in app/routes/payments.py). Don't reformat unrelated code.
- Palette (slot order, exact): `#257de0`, `#f47230`, `#00b894`, `#f2a600`, `#ee7fac`, `#008a17`, `#6a4ce2`, `#ec4647`.
- Seed (only into an empty collection): `utilities` Utilities `#f47230`; `rent` Rent `#257de0`; `insurance` Insurance `#00b894`; `subscription` Subscription `#ee7fac`; `loan` Loan `#f2a600`; `other` Other `#008a17`; `medical` Medical `#6a4ce2`; `credit_card` Credit Card `#ec4647`; then `education` Education and `taxes` Taxes via the auto-colour rule (→ `#257de0`, `#f47230`); then any orphan `bills.category` value (name = `value.replace("_"," ").title()`, auto colour).
- Names: trimmed, 1–40 chars, unique by `casefold()`. Keys: slug (lowercase, runs of non-`[a-z0-9]` → `_`, strip `_`), empty slug → `category`; collision → `_2`, `_3`…; immutable.
- `other` cannot be deleted or merged away; can be renamed/recoloured. Default category for new bills = `other`.
- Ordering everywhere: name casefolded ascending, `other` last.
- Unknown key on a bill displays/reports as Other (the `other` category's current name and colour).
- Stacked chart: top 7 non-`other` categories by paid+projected over the chart months; `other` + the rest fold into one "Other" series (keys listed), drawn last; series in palette-slot order; display-time colour de-dup (lower-ranked duplicate gets the first palette colour unused by drawn series).
- Commit trailer: `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Typing an existing name in different case/whitespace on the bill form ("  medical ") must reuse Medical, not create a duplicate — pinned in Task 2.
2. A bill form that fails validation (bad date) must not create the typed category — pinned in Task 2.
3. Re-running startup seeding on a non-empty collection after a delete must not resurrect the deleted category — pinned in Task 1.
4. Renaming a category must immediately show the new name on the Bills table, Dashboard, bill detail and Reports with no bill rewrite — pinned in Tasks 2 and 4.
5. Hostile category names (`<script>`) are escaped everywhere they render, including the `<datalist>` and chart JSON — pinned in Tasks 2, 3 and 4.

---

### Task 1: Category model, service, seeding, test fixture

**Files:**
- Create: `app/models/category.py`, `app/services/category_service.py`, `tests/test_category_service.py`
- Modify: `app/database.py` (or `app/main.py` lifespan) to call `ensure_categories` after connecting; `tests/conftest.py` (clear `categories` and call `ensure_categories` in the `client` fixture before yielding; clear after)

**Interfaces (produces):**
- `app/models/category.py`: `PALETTE: list[str]` (constraint order); `OTHER_KEY = "other"`; `class Category(BaseModel): key: str; name: str; color: str; created_at: datetime`; `class CategoryCreate(BaseModel): name: str; color: str | None = None`; `class CategoryUpdate(BaseModel): name: str | None = None; color: str | None = None`; `class MergeRequest(BaseModel): into: str`; `class CategoryNames(dict[str, str])` with `__missing__` returning `self.get(OTHER_KEY, "Other")`.
- `app/services/category_service.py` (all `async` taking `db: AsyncDatabase` first unless noted):
  - `slugify(name: str) -> str` (pure); `clean_name(name: str) -> str` (pure; raises `CategoryError("invalid")` if empty/over 40 after trim)
  - `class CategoryError(Exception)` with `.code: Literal["invalid","duplicate","not_found","in_use","protected","same"]` and `.count: int | None`
  - `ensure_categories(db) -> None`
  - `list_categories(db) -> list[Category]` (constraint ordering)
  - `get_category(db, key) -> Category | None`; `category_names(db) -> CategoryNames`; `colors(db) -> dict[str, str]`
  - `bill_counts(db) -> dict[str, int]` (active + archived)
  - `create_category(db, name, color=None) -> Category` (duplicate → `CategoryError("duplicate")`; colour not in PALETTE → `"invalid"`)
  - `find_by_name(db, name) -> Category | None` (casefold match on trimmed name)
  - `resolve_or_create(db, typed: str) -> str` returns a key: empty/whitespace → `other`; existing name → its key; else create
  - `update_category(db, key, name=None, color=None) -> Category` (not_found / duplicate / invalid)
  - `merge_category(db, source, into) -> int` moved count (same → `"same"`; source `other` → `"protected"`; missing either → `"not_found"`); rewrite bills first, delete source last
  - `delete_category(db, key) -> None` (`other` → protected; used → `in_use` with `.count`; missing → not_found)
  - `next_color(used: list[str]) -> str` (pure; first unused slot, else least-used, ties lowest slot)
- Unique index on `categories.key`.

- [ ] **Step 1: Write failing tests** in `tests/test_category_service.py` (use the `client` fixture for a DB, then `get_database()`):
  - `test_slugify`: "Credit Card" → `credit_card`; "  Kids' School!! " → `kids_school`; "$$$" → `category`; "Café" → `caf`.
  - `test_next_color`: `[]` → `#257de0`; all 8 once → `#257de0`; all 8 plus an extra `#257de0` → `#f47230`.
  - `test_seed_defaults`: after fixture seeding, `list_categories` names == `["Credit Card","Education","Insurance","Loan","Medical","Rent","Subscription","Taxes","Utilities","Other"]`, and colours of `medical`, `credit_card`, `education`, `taxes` == `#6a4ce2`, `#ec4647`, `#257de0`, `#f47230`.
  - `test_seed_adds_orphans`: empty `categories`, insert a bill doc with `category: "pet_care"`, run `ensure_categories` → a `pet_care` category named "Pet Care" exists.
  - `test_seed_never_reseeds`: delete `taxes`, run `ensure_categories` again → `taxes` still absent.
  - `test_create_duplicate_casefold`: creating "medical" → `CategoryError` code `duplicate`.
  - `test_create_key_collision`: create "Credit-Card" when `credit_card` exists under a renamed name → key `credit_card_2`. (Rename `credit_card` to "Cards" first so the name is free.)
  - `test_clean_name_limits`: 41 chars → invalid; "   " → invalid; 40 chars ok.
  - `test_resolve_or_create`: "  medical " → `medical`, count of categories unchanged; "" → `other`; "Pets" → new key `pets`.
  - `test_update_rename_and_color`: rename `taxes` → "Tax", colour `#6a4ce2`; invalid colour `#000000` → invalid; rename to "rent" → duplicate.
  - `test_merge`: two bills (one archived) in `taxes`, merge into `other` → returns 2, both bills now `other`, `taxes` gone; merge `other` into `rent` → protected; merge `rent` into `rent` → same.
  - `test_delete`: unused `education` deletes; `rent` with a bill → `in_use` count 1; `other` → protected; unknown → not_found.
  - `test_category_names_missing_falls_back_to_other`: `names["nope"]` == "Other"; after renaming `other` to "Misc", `names["nope"]` == "Misc".
- [ ] **Step 2:** `uv run pytest tests/test_category_service.py -q` → FAIL (import errors).
- [ ] **Step 3:** Implement models, service, index, lifespan hook, conftest seeding.
- [ ] **Step 4:** `uv run pytest -q` → all pass (existing tests unaffected); ruff/ty per constraints.
- [ ] **Step 5:** Commit `feat: categories collection, service and seeding`.

### Task 2: Bills use category keys; type-to-add on the form; names everywhere

**Files:**
- Modify: `app/models/bill.py` (delete `BillCategory`; `category: str = "other"` on `BillBase`/`BillUpdate` as `str | None`), `app/services/bill_service.py` (category sort uses names; create/update validate key), `app/routes/bills.py` (web + API), `app/routes/dashboard.py` or wherever `/` is rendered, templates `bills/form.html`, `bills/detail.html`, `bills/_table.html`, `index.html`; any other module importing `BillCategory` **except** reports files (Task 4 owns `app/models/report.py`, `app/services/report_service.py`, `app/routes/reports.py` — in this task make only the minimal edits there needed to keep the app importing and tests green, e.g. a temporary local list of the six keys; Task 4 replaces it)
- Test: `tests/test_bill_categories.py` (create); rewrite `BillCategory` uses in `tests/test_bill_sorting.py` to key strings

**Interfaces:**
- Consumes (Task 1): `category_service.resolve_or_create`, `get_category`, `category_names`, `list_categories`, `CategoryError`, `CategoryNames`.
- Produces: `bill_service.sort_and_filter(..., names: CategoryNames | None = None)` — category sort orders by `names[b.category].casefold()` (falls back to key when `names` is None). Templates receive `cat_names: CategoryNames` and render `{{ cat_names[bill.category] }}`. Bill API: unknown `category` key on create/update → 422 `{"detail": "Unknown category"}`.

- [ ] **Step 1: Write failing tests** (`tests/test_bill_categories.py`):
  - `test_form_has_datalist`: GET `/bills/new` has `<input` `name="category"` with `list="category-options"`, value `Other`, and a `<datalist id="category-options">` with an `<option value="Medical">`.
  - `test_form_edit_prefills_name`: edit form for a `credit_card` bill has `value="Credit Card"`.
  - `test_create_with_existing_name_casefold`: POST `/bills` with `category="  medical "` → bill stored with `medical`; categories count unchanged.
  - `test_create_with_new_name`: `category="Pets"` → `pets` category exists, bill has `pets`.
  - `test_create_blank_category_is_other`.
  - `test_invalid_form_creates_no_category`: `category="Ghost"`, `due_date="not-a-date"` → 422 and no `ghost` category.
  - `test_edit_with_new_name`: POST `/bills/{id}/edit` (match the existing route) with `category="Car"` → `car` created, bill updated.
  - `test_api_unknown_category_422` (create and PATCH/PUT per existing API); `test_api_known_key_ok` with `credit_card`.
  - `test_names_shown_and_follow_rename`: bill in `credit_card`; `/bills`, `/`, `/bills/{id}` contain "Credit Card"; rename it to "Cards" via service → all three show "Cards".
  - `test_unknown_key_shows_other`: bill doc inserted directly with `category: "gone"` → `/bills` shows "Other".
  - `test_category_sort_by_name`: rename `rent` to "Apartment"; bills in `taxes`, `credit_card`, `rent` → `/bills/table?sort=category` order Apartment, Credit Card, Taxes (differs from key order).
  - `test_hostile_name_escaped`: category named `<script>x</script>` → `/bills/new` contains `&lt;script&gt;` and not `<script>x`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement. Web form: text input + datalist of `list_categories` names; the route validates everything else first (date, frequency, amount via `BillCreate`), then `resolve_or_create`, then saves. API: `get_category` check → 422. Pass `cat_names` to every template that shows a category. Remove the enum.
- [ ] **Step 4:** `uv run pytest -q` all green; ruff/ty per constraints.
- [ ] **Step 5:** Commit `feat: bills use category keys with type-to-add form`.

### Task 3: Categories page, API, sidebar

**Files:**
- Create: `app/routes/categories.py` (`web_router`, `api_router` prefix `/categories`), `app/templates/categories/list.html`, `tests/test_categories_routes.py`
- Modify: `app/main.py` (register routers; API under `/api/v1` like the others), `app/templates/base.html` (sidebar "Categories" after Bills, active via `request.url.path.startswith("/categories")`), CSS rebuild

**Interfaces:**
- Consumes (Task 1): all service functions + `CategoryError`.
- Web: `GET /categories`; `POST /categories` (name); `POST /categories/{key}/rename` (name); `POST /categories/{key}/color` (color); `POST /categories/{key}/merge` (into); `POST /categories/{key}/delete`. All redirect 303 to `/categories` on success; on `CategoryError` redirect 303 to `/categories?error=<code>` (plus `&count=N` for in_use) and the page renders a human message for each code: invalid "Names must be 1–40 characters." / for colour "Pick one of the palette colours."; duplicate "A category with that name already exists."; in_use "That category is used by N bills — merge it instead."; protected "Other can't be deleted or merged away."; same "Pick a different category to merge into."; not_found "That category no longer exists."
- API: `GET ""` → `[{key,name,color,bill_count}]`; `POST ""` → 201 / 409 duplicate / 422 invalid; `PATCH /{key}` → 200 / 404 / 409 / 422; `POST /{key}/merge` `{into}` → 200 `{"moved": n}` / 404 / 422 (same or protected); `DELETE /{key}` → 204 / 404 / 409 in_use / 422 protected.

- [ ] **Step 1: Write failing tests:**
  - Page: lists all 10 seeded names in constraint order (assert index order), each with its bill count and a swatch `style="background-color: #…"`; Delete button only on rows with count 0 (seed one bill in `rent`, assert no delete form action `/categories/rent/delete`, but `/categories/taxes/delete` present); Other row has no merge or delete control; merge select excludes the row's own category; 8 colour swatch buttons per row; error query renders each message (parametrize over codes); hostile name escaped; sidebar link active on `/categories` and Bills link not active.
  - Web POSTs: create → 303 and appears; duplicate → redirect with `error=duplicate`; rename; colour; merge moves bills; delete unused; delete in use → `error=in_use&count=1`.
  - API: each status code listed above, and `bill_count` correct.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement (plain forms, PRG; merge form uses `onsubmit` confirm with a `tojson`-escaped message "Move bills from X to Y and delete X?"). Rebuild CSS.
- [ ] **Step 4:** Full suite, ruff/ty; headless screenshot of `/categories` (GET only — real DB) to check layout.
- [ ] **Step 5:** Commit `feat: categories page and API`.

### Task 4: Reports with dynamic categories and top-7 fold

**Files:**
- Modify: `app/models/report.py` (drop `CATEGORY_ORDER`, `CATEGORY_COLORS`, `category_label`; category fields become `str` keys), `app/services/report_service.py`, `app/routes/reports.py`, `app/static/js/reports.js`, `app/templates/reports/monthly.html` (+ overview if needed), `tests/report_fixtures.py`, `tests/test_report_service.py`, `tests/test_report_bills.py`, `tests/test_reports_api.py`, `tests/test_reports_pages.py`
- Test: add `tests/test_report_categories.py`

**Interfaces:**
- Consumes (Task 1): `list_categories`, `category_names`, `colors`, `PALETTE`, `OTHER_KEY`.
- Produces:
  - `MonthPoint.paid_by_category` / `projected_by_category: dict[str, float]` keyed by **every** category key that has any value in the report (plus `other`), unknown bill keys counted under `other`.
  - `class CategoryMeta(BaseModel): category: str; label: str; color: str; keys: list[str]` — `MonthlyReport.category_meta: list[CategoryMeta]` = the drawn series (≤ 8): top 7 non-other in palette-slot order of their stored colour (ties by name), then the Other series with `keys=["other", *folded_keys]`; colours after display-time de-dup. `MonthlyReport.folded: list[str]` = names of folded categories (empty if none).
  - `fold_categories(totals: dict[str, float], cats: list[Category], limit: int = 7) -> tuple[list[CategoryMeta], list[str]]` — pure, in `report_service`.
  - `CategoryRow` table rows: one per category with any spend or projection, constraint ordering; `category: str`, `label`, `color` (stored colour).
  - Summary `category_totals`: every category with spend, sorted desc, names as labels.
  - By bill: `BillRow.category: str` + `category_label`; category filter options from `list_categories`; unknown filter key → 422.
  - JS: `monthly-category` builds each dataset by summing `m.paid_by_category[k]` / `projected_by_category[k]` over `meta.keys` (missing → 0); chips toggle by `meta.category`. Overview category-bars colour lookup by label still works (meta label → colour), any label not in meta uses Other's colour.

- [ ] **Step 1: Write failing tests** (`tests/test_report_categories.py` + updates):
  - `test_fold_none_when_7_or_fewer`: 3 categories with spend → meta = those 3 + Other, `folded == []`.
  - `test_fold_top7`: 9 non-other categories with distinct totals → meta has the 7 largest + Other whose `keys` include `other` and the 2 smallest; `folded` == their names.
  - `test_meta_palette_slot_order`: drawn series ordered by palette slot of colour, Other last.
  - `test_display_dedup`: two drawn categories share `#257de0` → the lower-ranked one gets the first palette colour not used by any drawn series; stored colours unchanged.
  - `test_unknown_key_counts_as_other` (payment on a bill with `category: "gone"`).
  - `test_rename_reflected_in_reports`: rename `medical` → "Health"; monthly page and summary API show "Health".
  - `test_monthly_page_footnote_lists_folded` when folding, absent otherwise.
  - `test_by_bill_filter_dynamic`: `/reports/bills?category=medical` filters; `category=nope` → 422; the filter `<select>` lists "Credit Card".
  - `test_category_json_escaped`: a category named `</script><script>x` does not break the embedded JSON (`<\/script` or `<` form present; raw `</script><script>x` absent).
  - Update existing report tests/fixtures from `BillCategory` to key strings; existing expectations otherwise unchanged.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement. Keep totals per key; resolve names/colours from the service once per report; fold only for the stacked chart's meta.
- [ ] **Step 4:** Full suite, ruff/ty. Headless screenshots (GET only, real DB) of `/reports`, `/reports/monthly` — confirm the stacked chart and chips render and colours are distinct.
- [ ] **Step 5:** Commit `feat: reports use dynamic categories with top-7 fold`.
