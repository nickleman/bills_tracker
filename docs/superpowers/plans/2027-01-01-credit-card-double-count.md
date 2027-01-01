# Credit Card Double Counting Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Count each dollar once on the reports by subtracting bills paid by credit card from the Credit Card category, and add Debit Card as a payment method.

**Architecture:** A pure module matches credit card charges to later card payments, by date. `report_service.py` feeds it actual and projected payments and reports net amounts, plus the amount subtracted per source category. The browser uses those amounts to undo the subtraction for unticked categories.

**Tech Stack:** Python 3.11+, FastAPI, Pydantic, pymongo async, Jinja, Chart.js, pytest, `node --test`

**Spec:** `docs/superpowers/specs/2027-01-01-credit-card-double-count-design.md`

## Global Constraints

- Code must run on Python 3.11, with type hints everywhere. No new dependencies.
- Queries must also work on TinyMongo: no `$setOnInsert`, no `collation`.
- The stored and API value `card` stays and means "Credit Card". The new value is `debit_card`, labelled "Debit Card".
- The Credit Card category is identified by its key, `credit_card`, never by its name.
- By bill, the Payments page and payment counts stay gross.
- The note about old debit payments goes only in the release notes, not in `docs/`.
- The repository is public: use invented bills and amounts only.
- Before Task 1, create the branch `credit-card-double-count` from the current HEAD, which is detached. The first commit includes the spec and this plan.

## Review Focus

1. Cents that don't subtract exactly (0.30 − 0.10 − 0.20): show `0`, never `-0.00` or a negative amount. Task 2.
2. A card's own bill recorded with the method Credit Card: not a charge, so it never reduces itself or another card. Task 3.
3. A payment recorded ahead, dated later this month: matched on its own date. Task 3.
4. Credit Card small enough to be folded into Other: hiding a source category still adds its amount back, to Other. Task 4.
5. The browser restores an unticked box on reload: bars and trend line both start with that category added back. Task 4.

---

### Task 1: Credit Card and Debit Card payment methods

**Files:**
- Modify: `app/models/payment.py`
- Test: `tests/test_payments.py`, `tests/test_payment_form.py`; update the "Card" labels in `tests/test_report_service.py`, `tests/test_report_bills.py`, `tests/test_reports_api.py`, `tests/test_reports_pages.py`

**Interfaces:**
- Produces: `PaymentMethod.card` (value `card`, label `Credit Card`) and `PaymentMethod.debit_card` (value `debit_card`, label `Debit Card`), listed directly after `card`.

- [ ] **Step 1: Write the failing tests**
  - `test_card_methods`: `PaymentMethod("card").label == "Credit Card"` and `PaymentMethod("debit_card").label == "Debit Card"`.
  - `test_forms_offer_both_cards`: `GET /payments/new` and `GET /bills/new` each contain options with the values `card` and `debit_card` and the two labels.
  - `test_debit_payment_round_trip`: POST a `debit_card` payment to `/api/v1/payments`. The response has `payment_method == "debit_card"`, and the `/payments` page shows "Debit Card".
- [ ] **Step 2:** Run `uv run pytest tests/test_payments.py tests/test_payment_form.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3:** Add the enum member and labels. The forms loop over the enum, so the templates need no change. Update the old "Card" expectations to "Credit Card".
- [ ] **Step 4:** Run `uv run pytest`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: split the card payment method into credit and debit`

### Task 2: Match charges to card payments

**Files:**
- Create: `app/services/card_offsets.py`
- Test: `tests/test_card_offsets.py`

**Interfaces:**
- Produces:

```python
CREDIT_CARD_KEY = "credit_card"

@dataclass(frozen=True)
class Charge:
    day: date
    amount: float
    category: str          # report key of the bill's own category

@dataclass(frozen=True)
class CardPayment:
    day: date
    amount: float
    projected: bool = False

@dataclass(frozen=True)
class Offset:
    day: date              # the card payment's day
    category: str          # the charge's category
    amount: float
    projected: bool        # the card payment's flag

def match_charges(charges: Iterable[Charge], payments: Iterable[CardPayment]) -> list[Offset]
def net(gross: float, offset: float) -> float   # rounded to cents, never below 0 or -0.0
```

- [ ] **Step 1: Write the failing tests**, using `C` for `Charge`, `P` for `CardPayment` and 2026 dates

| Test | Charges | Payments | Expected offsets (day, category, amount) |
|---|---|---|---|
| `test_earlier_charge_reduces_payment` | Mar 20 $120 utilities | Apr 5 $500 | Apr 5 utilities 120 |
| `test_same_day_charge_counts` | Apr 5 $20 utilities | Apr 5 $50 | Apr 5 utilities 20 |
| `test_later_charge_waits` | Mar 20 $30 utilities | Mar 5 $100, Apr 5 $100 | Apr 5 utilities 30 |
| `test_remainder_carries_forward` | Mar 1 $1200 insurance | Mar 10 $500, Apr 10 $500, May 10 $500 | 500, 500, 200 on those days |
| `test_oldest_charge_first` | Mar 1 $60 rent, Mar 2 $60 medical | Mar 10 $80 | rent 60, medical 20 |
| `test_old_charges_ignored` | Feb 9 $70 rent, Feb 10 $30 medical | Mar 10 $500 | medical 30 only |
| `test_no_payments` | Mar 1 $50 rent | none | none |

  Also test:
  - `test_projected_flag_follows_payment`: a projected payment gives offsets with `projected is True`.
  - `test_zero_payment_does_not_set_start`: a $0 payment on Jan 10, a $70 charge on Jan 5 and a $100 payment on Mar 10 give no offsets.
  - `test_net_never_negative`: `str(net(0.3, 0.1 + 0.2)) == "0.0"` and `net(500, 120) == 380`.
- [ ] **Step 2:** Run `uv run pytest tests/test_card_offsets.py -v`. Expected: FAIL, module not found.
- [ ] **Step 3:** Implement with a queue of unmatched charges. Sort both inputs by day, and add charges dated on or before each payment's day before reducing it. Ignore payments of zero or less. Ignore charges dated before the first remaining payment's day minus `relativedelta(months=1)`. Treat leftovers under half a cent as zero.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: match credit card charges to card payments`

### Task 3: Net amounts in the reports

**Files:**
- Modify: `app/models/report.py`, `app/services/report_service.py`
- Test: create `tests/test_report_card_offsets.py`; modify `tests/test_report_categories.py`

**Interfaces:**
- Consumes: everything Task 2 produces.
- Produces:
  - `MonthPoint.paid_card_offsets: dict[str, float]` and `MonthPoint.projected_card_offsets: dict[str, float]`: source category key to amount subtracted that month, empty when nothing was.
  - `MonthlyReport.card_offset: float`: everything subtracted in the months shown, paid and projected.
  - `SummaryReport.card_offset: float`: subtracted from actual payments in the range.
  - `async def get_card_offsets(db: AsyncDatabase, today: date) -> list[Offset]` in `report_service.py`.
  - `get_projection` keeps its signature and now returns net amounts.

- [ ] **Step 1: Write the failing tests.** Today is 2026-12-04 and the range is Jul 1 to Dec 31, 2026, unless stated. "Visa" is a `credit_card` bill paid by `bank_transfer`. Outside the projection tests, create bills with `status="paid"`, because the fixture's default one-time bill is upcoming and would be projected.
  - `test_card_paid_bill_counts_once`: Electric (utilities) paid $120 by `card` on Nov 20; Visa paid $500 on Dec 2.
    - Monthly: Nov `paid == 120`. Dec `paid == 380`, `paid_by_category["credit_card"] == 380` and `paid_card_offsets == {"utilities": 120}`. The Credit Card row has `total == 380`. `card_offset == 120`.
    - Summary: `paid_this_month == 380`, `paid_this_month_count == 1`, `last_month == 120`, the Credit Card total is 380, `weekly[-1].total == 380` and `card_offset == 120`.
  - `test_debit_never_subtracted`: same data with `debit_card`. Dec is 500 and `card_offset == 0`.
  - `test_no_card_bill_changes_nothing`: only the Electric payment. Nov is 120 and `card_offset == 0`.
  - `test_charge_before_range_still_subtracted`: Electric $40 by `card` on Jun 25; Visa $100 on Jul 3. Jul `paid == 60`.
  - `test_renamed_category`: rename `credit_card` to "Plastic". Results match the first test.
  - `test_card_bill_paid_by_card_is_not_a_charge`: Visa $200 by `card` on Dec 1 and a second card, "Store card", $300 on Dec 2. Dec is 500 and `card_offset == 0`.
  - `test_payment_recorded_ahead`: Electric $50 by `card` on Dec 10; Visa $200 on Dec 8 and $200 on Dec 20. Dec `paid == 400` in total, with `credit_card` at 350 and `utilities` at 50.
  - `test_fully_offset_card_keeps_series_and_row`: Electric $100 by `card` on Dec 1; Visa $100 on Dec 2. `credit_card` is in `category_meta` and in `categories`, with `total == 0`.
  - `test_projection_autopay`: Netflix, $20 monthly, due Dec 15, autopay by `card`; Visa, $300 monthly, due Dec 28; no payments. Dec to Mar each have `projected == 300`, `projected_by_category["credit_card"] == 280` and `projected_card_offsets == {"subscription": 20}`. `projected_next_month == 300`.
  - `test_projection_uses_last_method_without_autopay`: Netflix has no autopay method. With a latest payment of $20 by `card` on Nov 15, Jan `credit_card` is 280. With that payment by `check`, it is 300.
  - `test_projection_autopay_method_wins`: autopay by `bank_transfer` and a latest payment by `card` gives 300 for Jan.
  - `test_by_bill_stays_gross`: in the first test's data, Visa's row has `trailing_12 == 500`.
- [ ] **Step 2:** Run `uv run pytest tests/test_report_card_offsets.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement**
  - Move the occurrence loop out of `get_projection` into a helper that yields each projected day, bill, amount and expected method. Use it for both `get_projection` and `get_card_offsets`. The expected method is `autopay_method` when autopay is on and a method is set, otherwise the method of the latest payment.
  - `get_card_offsets` builds charges and card payments from all actual payments up to the later of this month's end and this week's Sunday, plus the projected ones. Use `_rk` for categories. Skip payments whose bill is missing. Return nothing if the `credit_card` category doesn't exist.
  - Subtract with `net()`: paid offsets from paid months, `_recent_paid`, `category_totals` and weekly totals; projected offsets from `get_projection`. Work out totals after subtracting.
  - Rank Credit Card in `fold_categories`, and decide whether it gets a row, by its full amount (net plus offsets).
- [ ] **Step 4:** In `tests/test_report_categories.py`, make the `_paid` helper pay by `check`, so its Credit Card amounts aren't offset.
- [ ] **Step 5:** Run `uv run pytest`. Expected: PASS.
- [ ] **Step 6:** Commit: `feat: count bills paid by credit card once in reports`

### Task 4: Hidden categories and the note on the page

**Files:**
- Modify: `app/static/js/trend.js`, `app/static/js/reports.js`, `app/templates/reports/monthly.html`, `app/templates/reports/overview.html`, `app/routes/reports.py`
- Test: `tests/js/trend.test.cjs`, `tests/test_reports_pages.py`

**Interfaces:**
- Consumes: `paid_card_offsets`, `projected_card_offsets` and `card_offset` from Task 3.
- Produces, in `trend.js`:
  - `seriesValue(month, kind, keys, hidden)`: `kind` is `"paid"` or `"projected"`. Returns the sum of `keys` in that month, plus the offsets of the `hidden` keys when `keys` includes `credit_card`.
  - `monthValues(months, keys, hidden)` and `projectedFlags(months, keys, hidden)`: `hidden` is optional and defaults to `[]`.

- [ ] **Step 1: Write the failing node tests** with one month: `paid_by_category {credit_card: 380, utilities: 120}`, `paid_card_offsets {utilities: 120}`, `projected_by_category {credit_card: 0, utilities: 20}`, `projected_card_offsets {utilities: 20}`
  - `seriesValue(m, "paid", ["credit_card"], [])` is 380; with `["utilities"]` hidden it is 500.
  - `seriesValue(m, "paid", ["utilities"], ["credit_card"])` is 120.
  - `seriesValue(m, "paid", ["other", "credit_card"], ["utilities"])` is 500 (folded into Other).
  - `monthValues([m], ["credit_card"], ["utilities"])` is `[520]`.
  - `projectedFlags([m], ["credit_card"], [])` is `[false]`; with `["utilities"]` hidden it is `[true]`.
  - Months without the offset fields still work, so the existing tests pass unchanged.
- [ ] **Step 2:** Run `node --test tests/js/`. Expected: FAIL.
- [ ] **Step 3:** Implement in `trend.js`. In `reports.js`, have the `monthly-category` bars use `seriesValue`, and give each dataset its `keys` and `kind`. When a chip changes, recalculate the data of every category dataset from all unticked chips, then refresh the trend with the same hidden keys. The existing on-load path for unticked boxes must go through the same code.
- [ ] **Step 4:** Run `node --test tests/js/`. Expected: PASS.
- [ ] **Step 5: Write the failing page test** `test_card_offset_note`. With Task 3's first data set, `/reports` and `/reports/monthly` both contain "Bills paid by credit card count in their own category and are subtracted from Credit Card." With the `debit_card` version, neither does. After renaming the category to "Plastic", the note ends with "subtracted from Plastic."
- [ ] **Step 6:** Add the note as `text-xs text-slate-500`, under the category chart on Monthly spend and in the "Spend by category" card on Overview, shown when that page's `card_offset` is above zero. Pass the category's current name from the route. On Monthly spend, add: " Untick a category to put its bills back."
- [ ] **Step 7:** Run `uv run pytest tests/test_reports_pages.py -v`. Expected: PASS.
- [ ] **Step 8:** Run the app with invented data in a throwaway database, never the one in `.env`. On Monthly spend, untick and retick Utilities, and reload with it unticked. Check that the Credit Card bars and trend line change each time.
- [ ] **Step 9:** Commit: `feat: put hidden categories' bills back into credit card`

### Task 5: Docs, version and release notes

**Files:**
- Modify: `docs/usage.md`, `pyproject.toml`, `uv.lock`

- [ ] **Step 1:** In `docs/usage.md`:
  - Under Recording a payment, say that Credit Card and Debit Card are separate methods, and that Credit Card affects the reports.
  - Under Reports, explain in a short paragraph that bills paid by credit card count in their own category and are subtracted from later payments on Credit Card bills, that unticking a category puts its bills back, and that all credit cards are treated as one, including any you don't track.
  - Don't mention old "Card" payments.
- [ ] **Step 2:** Set the version to `1.7.0` in `pyproject.toml` and run `uv lock`.
- [ ] **Step 3:** Run `uv run pytest --cov=app --cov-report=term-missing` and `uv run pre-commit run --all-files`. Expected: all pass, and the new lines are covered.
- [ ] **Step 4:** Commit: `feat: version 1.7.0`
- [ ] **Step 5:** Use this text for the pull request and the 1.7.0 release notes:

> **Breaking change:** the "Card" payment method is now "Credit Card", and "Debit Card" is a separate method. Existing "Card" payments, and bills with autopay set to "Card", now count as credit card. If any were debit, delete those payments and record them again as Debit Card, and change the autopay method on those bills.
>
> Reports now count bills paid by credit card once: in their own category, and no longer in Credit Card as well. In the JSON API, report amounts are net of these bills, and the amounts subtracted are in new fields.
