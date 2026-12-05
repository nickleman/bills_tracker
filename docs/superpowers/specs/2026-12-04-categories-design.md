# User-Managed Categories — Design

**Date:** 2026-12-04 · **Size:** project · **Issue:** #6 (Additional Categories)

## Intent
The owner (single user, 50+ bills) has ~$91k of the last year's spend in "Other" because the six built-in categories (Utilities, Rent, Insurance, Subscription, Loan, Other) don't fit their bills. They want to add categories as needed — starting with **Medical, Credit Card, Education, Taxes** — with room for more later, by typing a new name into the bill form's category field. A small **Categories page** lets them rename, merge and delete categories so typos and retired categories can be cleaned up.

## Goals
- Categories become data in a `categories` collection; the bill form's category field is type-or-pick and creates a category when the typed name doesn't exist.
- A **Categories** page (sidebar item after Bills, `/categories`) listing every category with its colour swatch and bill count, with **Rename**, **Change colour**, **Merge into…** and **Delete** (only when unused).
- Reports keep working with any number of categories: the stacked monthly chart shows the **7 biggest** categories plus **Other** (everything else folded in); tables and the horizontal category bars list every category.
- JSON API `/api/v1/categories` (list, create, rename/recolour, merge, delete).

## Non-goals / later
- No per-category icons, budgets, or nesting/sub-categories. No bulk re-categorising tool beyond merge (bills are still re-categorised one at a time via the bill form).

## Anti-goals
- A typo silently fragmenting reports with no way to fix it (hence rename + merge).
- Categories changing colour when the date range or top-7 set changes (colour belongs to the category, not its rank).
- Breaking existing bills or their history: existing bills must keep working with no data migration of bill documents.
- Reports numbers disagreeing with the bill data (merge/rename take effect everywhere immediately).

## Constraints
- Stack as the rest of the app: FastAPI, async pymongo (no ODM), Pydantic v2, Jinja2, htmx 2, Tailwind v4 (rebuild `app/static/css/site.css` via `./scripts/build-css.sh`), Chart.js (vendored). Python 3.11-compatible, type hints, async routes, layering routes → services → MongoDB.
- Tests: pytest + pytest-asyncio against real MongoDB, unit + integration, coverage as close to 100% as possible.
- Theme: slate neutrals + muted green.
- The owner's real database already has bills whose `category` is one of `utilities|rent|insurance|subscription|loan|other`.

## Approaches
- **A. `categories` collection with stable keys — chosen.** Each category document: `key` (immutable slug, unique), `name` (display, unique case-insensitively), `color` (hex from the palette), `created_at`. Bills keep storing the key string in `category`, exactly as today, so existing bills need no change. Rename touches only the category document; merge rewrites bills' `category` from source key to target key and deletes the source.
- **B. Categories = distinct values on bills** — rejected: a category can't exist before a bill uses it and there's nowhere to keep a colour, so chart colours would shift.
- **C. Extend the fixed enum in code** — rejected: fails "add more later".

## Data model and rules
- **Key:** generated at creation from the name — lowercase, non-alphanumerics → `_`, trimmed of `_` (e.g. "Credit Card" → `credit_card`); on collision append `_2`, `_3`, …. Never changes, even on rename.
- **Name:** trimmed, 1–40 characters; unique case-insensitively ("medical" == "Medical"). Creating or renaming to an existing name → validation error (web: message on the page; API: 409).
- **Seed:** on startup, if the `categories` collection is **empty**, insert the six existing categories with their current keys, names ("Utilities", "Rent", "Insurance", "Subscription", "Loan", "Other") and current colours, plus Medical, Credit Card, Education and Taxes. Never re-seed a non-empty collection (a deleted category must stay deleted). Also, at seed time, add a category for any distinct `bills.category` value not covered (name = value title-cased), so no bill points at a missing category.
- **"Other" (key `other`) is special:** it's the default for new bills and the fold-target in charts. It can be renamed and recoloured but **not deleted or merged away**; other categories can be merged into it.
- **Merge A into B:** every bill (active and archived) with `category == A.key` gets `B.key`; then A is deleted. A ≠ B. Confirm in the UI ("Move N bills from A to B and delete A?").
- **Delete:** allowed only when no bill (active or archived) uses the category; otherwise refused with the count and a pointer to Merge.
- **Unknown key on a bill** (shouldn't happen after seeding, but defensively): displayed and reported as "Other".
- **Ordering everywhere** (dropdowns, Categories page, filters, tables): alphabetical by name, case-insensitive, with Other last.

## Colours
- A fixed palette of **8** colours, in this slot order (the dataviz reference palette, validated with `scripts/validate_palette.js` on white: all checks pass for adjacent pairs; no 10-colour set passes even 8 pairwise, so 8 = the chart's max series count of 7 + Other):
  1 `#257de0` blue (Rent) · 2 `#f47230` orange (Utilities) · 3 `#00b894` aqua (Insurance) · 4 `#f2a600` yellow (Loan) · 5 `#ee7fac` magenta (Subscription) · 6 `#008a17` green (Other) · 7 `#6a4ce2` violet · 8 `#ec4647` red.
- Seeded new categories: Medical `#6a4ce2`, Credit Card `#ec4647`, Education and Taxes get the least-used colours by the rule below.
- A new category gets the first palette colour (slot order) no other category uses; if all are taken, the least-used one (ties → lowest slot).
- Colour can be changed on the Categories page by picking a palette swatch (no free hex entry).
- **Display-time de-dup:** when two categories drawn in the same chart share a colour, the one ranked lower is drawn in the first palette colour not used by any drawn series, for that render only. Stored colours don't change.
- Stacked series are drawn in palette slot order (bottom → top), Other last on top, so neighbours follow the validated adjacency where possible.

## Bill form (create/edit)
- The category control is a text input with a native `<datalist>` of existing category names (type-or-pick; works without extra JS). Default value on a new bill: "Other".
- On submit, the trimmed value is matched to an existing category by name, case-insensitively; if none matches, a new category is created with that name (and an auto-assigned colour), and the bill gets its key. Empty → "Other". Invalid name (too long) → form error.
- The JSON bill API keeps taking a category **key**; an unknown key → 422 (API clients create categories via `/api/v1/categories`).
- Bill detail, Bills table and Reports show the category **name**. The Bills table's Category sort orders by name.

## Categories page (`/categories`)
- Table: swatch, name, bill count (active + archived), actions. A "+ Add category" inline form (name only).
- **Rename:** inline edit of the name. **Colour:** a row of the 8 swatches. **Merge into…:** a select of the other categories + confirm. **Delete:** shown only when the count is 0.
- Plain form POSTs with redirect back (PRG), like the rest of the app's forms; errors shown at the top of the page.

## Reports
- `CATEGORY_ORDER`/`CATEGORY_COLORS`/`category_label` and every `BillCategory`-typed field become category-key strings resolved through the categories collection.
- **Monthly spend by category (stacked) + its tick-box chips:** rank categories by total (paid + projected) across the chart's months; the top **7** (excluding Other) get their own series in their own colours; Other plus all remaining categories are summed into one **"Other"** series in Other's colour, drawn last (top of stack). With ≤ 7 non-Other categories present nothing folds. The footnote mentions folding when it happens ("Other includes: Taxes, Education").
- **Category table (Monthly tab) and Spend by category bars (Overview):** list every category with spend, no folding.
- **By bill** category filter lists all categories; unknown key → 422 (as now).
- API payloads carry category keys plus a `category_meta` list (key, name, colour) as today.

## API (`/api/v1/categories`)
- `GET` → list (key, name, color, bill_count). `POST {name, color?}` → 201 / 409 duplicate / 422 invalid. `PATCH /{key} {name?, color?}` → 200 / 404 / 409 / 422 (colour must be one of the 8 palette colours). `POST /{key}/merge {into}` → 200 with moved count / 404 / 422 (same key or source is `other`). `DELETE /{key}` → 204 / 404 / 409 in use / 422 for `other`.

## Builder-check resolutions (Claude's calls)
- **When a typed category is created:** only after the rest of the bill form validates, immediately before the bill is saved. An invalid or abandoned form creates nothing. A typo that does get saved is fixed by merging it into the right category.
- **Merge without transactions:** don't assume a replica set. Rewrite the bills first and delete the source category last, so a failed merge can simply be re-run. The "unknown key → Other" display rule covers any gap.
- **`BillCategory` enum:** removed. `Bill.category` becomes `str` (a key). Unknown-key validation moves to the service layer, which looks the key up in the DB. Existing tests that use the enum may be rewritten to use key strings; no compatibility shim.
- **Bills table category sort:** the list isn't paginated (about 50–100 bills), so sort in Python with a key→name map loaded once per request.
- **Top-7 fold:** computed server-side once per range and static. Ticking a box only hides or shows the series already drawn; nothing is recomputed in the browser. The real `other` category never counts toward the 7 and is always the base of the folded "Other" series.
- **Names:** trim first, then the 1–40 limit applies. Uniqueness compares `casefold()`, so accented and unaccented spellings ("Café" vs "Cafe") are different names. A name whose slug comes out empty (e.g. "$$$") gets the key `category` (then `category_2`, …), and its name is kept as typed.
- **Seeding:** an idempotent `ensure_categories(db)` runs in the app lifespan next to index creation. Tests seed explicitly, through a fixture in conftest, not via the lifespan.
- **Dashboard:** the upcoming-bills table on `/` (`app/templates/index.html`) shows the category, so it moves to category names too. Payments pages don't use categories.

## Left to the builder
- The four new palette colours (must pass the validator), exact Tailwind classes, Categories page layout details, whether rename/colour edits use htmx inline swaps or plain forms, service/function names, and the category cache strategy (the collection is tiny; loading it per request is fine).

## Calls made by Claude (to check)
- Sidebar item "Categories" after Bills.
- "Other" can't be deleted or merged away, but can be renamed/recoloured.
- Top 7 + Other in the stacked chart; tables/bars list everything.
- Bill API takes keys and rejects unknown ones (no auto-create via API).
- Seed only into an empty collection, plus any orphan keys found on bills.
