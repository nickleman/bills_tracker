# Selecting payments, and a usual payment method for every bill (1.9.0)

**Status:** approved 2027-01-02

## Why

Filling in accounts for old payments needs finer control than "everything this search finds". And a bill's usual payment method matters whether or not it is on autopay.

## Selecting payments

- Each row on the Payments page has a checkbox, and the header has one for the page.
- With a selection, the tool reads **Set account for 3 selected** and stays in view. Without one it covers all results, as before.
- The selection survives sorting, changing page, and opening and leaving the confirmation. It is cleared when the search or a filter changes, and after saving.
- The server works from the selected ids, not the search. Payments deleted since are reported as skipped. The other skip rules, **Replace existing accounts** and the stale check are unchanged.
- An empty selection never means "all results". The checkboxes stay disabled until the script that handles them has loaded.
- Returning to the list keeps its sort and page.

A selection is posted, because hundreds of ids don't fit in an address.

## Usual payment method

- `autopay_method` now means the usual method of any bill. Autopay is a plain yes or no, and turning it off keeps the method.
- The method always has to go with the usual account. Before, it was checked only for autopay bills.
- The payment form fills it in for any bill.
- On an account's page, **Set as usual** sets the account and the method shown in the row, which is that of the bill's last payment from the account.
- Projections use the usual method when there is one, else the last payment's.

## Approaches

1. **Reuse `autopay_method` (chosen).** No conversion, and existing autopay methods keep working. The stored and API name is narrower than its meaning.
2. **A second field.** Two methods that can disagree.
3. **Rename the field.** A clearer name, at the cost of converting data and breaking the API.

Per-card report matching moves to 1.10.0.
