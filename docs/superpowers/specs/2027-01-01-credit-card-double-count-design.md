# Credit card double counting — Design (short)

**Date:** 2027-01-01 · **Size:** small change · **Status:** approved

## Intent
A bill paid by credit card is counted in its own category, then again when the card's bill is paid. Each dollar on the reports should count once. Other people may use this app, so debit cards must work too.

## Goals
- **Split the payment method:** "Card" becomes **Credit Card**, and **Debit Card** is added. Both are always offered, for payments and for autopay.
- **Subtract bills paid by credit card from the Credit Card category.** Debit payments are never subtracted.
- **Apply it throughout the overview and monthly reports:** both monthly charts and their trend lines, the category table and chart, the tiles, weekly totals and projections.
- **Respect hidden categories:** on Monthly spend, unticking a category puts its card-paid bills back into Credit Card. Ticking it subtracts them again.

## Non-goals
- **Choosing a specific card or bank account.** Accounts will be a separate project.
- **A Debit Card category.** Debit purchases have no later bill, so nothing is counted twice.
- **Changing records of actual payments.** By bill, the Payments page and its totals, and payment counts stay as they are.

## Approaches
- **1. Split the method — chosen by the owner.** Small, and needs no data conversion. All credit cards are treated as one pool.
- 2. Split, plus a picker for which Credit Card bill was used. More accurate with untracked cards, but leaves out bank accounts and would be replaced by accounts.
- 3. Accounts for cards and banks. Most complete, but needs a new page, form changes and a way to handle old payments. Deferred.

## How subtraction works (Claude's calls)
- **Charge:** a payment made by credit card on a bill outside the Credit Card category. It counts in its own category on its own date.
- **Card payment:** any payment on a bill in the Credit Card category (key `credit_card`, so renaming it is safe).
- **Matching:** go through both in date order, charges first on the same day. Each card payment is reduced by earlier charges not yet subtracted, oldest first, and never below zero. Anything left carries forward to later card payments. Matching by date, not by month, also gives correct weekly totals: a payment on March 5 can't cover a charge on March 20.
- **Starting point:** ignore charges more than one month before the first card payment. Otherwise, years of charges from before the card was tracked would wipe out its later payments.
- **Across the range edge:** matching uses the full history. A charge from just before the selected range still reduces a card payment inside it.
- **Projections:** matching continues through projected bills. A card payment already made is never reduced by a bill that is only projected. A projected bill is a charge if its autopay method is Credit Card or, with no autopay method, if its latest payment was by credit card.
- **No Credit Card bills:** nothing is subtracted, and the reports are unchanged.
- **Hidden categories:** each month carries the amount subtracted per source category, for paid and projected separately. The browser adds back the amounts for unticked categories, without repeating the matching.
- **Fully offset cards:** Credit Card keeps its chip and table row even when its net amount is zero, and is ranked by its full amount when small categories are folded into Other.
- **Explanation on the page:** when something was subtracted, a short note under the category charts says so.

## Compatibility
- The stored and API value `card` stays and now means Credit Card. The new value is `debit_card`.
- Old debit payments saved as "Card" will show as Credit Card. Payments can't be edited, so they must be deleted and recorded again. This is mentioned only in the 1.7.0 release notes, as a **breaking change**, not in the docs (owner's call).
- The JSON API's category and total amounts become net. The subtracted amounts are added as new fields.

## Known limit
Charges on a card whose bill isn't tracked here still reduce the Credit Card category if another card is tracked. Accounts would fix this.

## Tests and docs
- pytest against real MongoDB: matching, carry-forward, starting point, range edges, projections, debit, no card bills, a renamed category, and the report pages and API.
- `node --test` for adding back hidden categories, including the trend line.
- Update `docs/usage.md`. Release as 1.7.0, with the breaking change in the release notes.

## Left to the builder
- Names of the new fields and helpers, and the wording of the note.
- Where the matching code lives within the service layer.
