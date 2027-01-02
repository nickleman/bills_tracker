# Accounts — Design

**Date:** 2027-01-01 · **Size:** project · **Status:** approved

Items marked *(my call)* are Claude's proposals. The rest was decided in conversation.

## Intent

The owner has recorded which account paid each bill for years, in payment notes. They look back at it for two reasons:

1. **An account changes.** A card gets a new number or expiry date, or a bank account is closing. Which bills need updating, autopay bills above all?
2. **Checking how an account is used.** How much leaves it each month, so paycheck deposits can be raised or lowered.

The app is public, so this must work for other people's accounts and habits too.

## Goals

- Keep a list of accounts. Bills and payments each point to the account they're paid from.
- Show, for one account, every bill to update if it changes, and what leaves it each month.
- Fill in accounts on old payments in bulk, without running a script.
- In reports, subtract a card's charges only from payments to that same card.

## Non-goals

- Deposits, balances, budgets or spending other than bills. This app tracks bills and whether they're paid on time.
- Connecting to banks, or storing account numbers, card numbers or expiry dates.
- A spend-by-account chart in Reports, merging accounts, or ticking off which bills you've updated.

## Anti-goals

- Recording a payment must not take longer. The account is always optional and is filled in from the bill.
- Nobody should have to set up accounts. With none, the app works as it does today.

## How accounts and bills link

There are two separate links, and they mean different things:

| Link | Stored on | Meaning |
|---|---|---|
| **Paid from** | each bill and each payment | the account the money comes from |
| **Card's bill** | a credit card account only | the bill the card company sends you for that card |

"A card account links to its own bill" means the second one. A credit card shows up in the app twice, because it plays two parts:

- **The card you pay with** is an account: "Visa card".
- **The statement you have to pay** is a bill: "Visa bill".

The link tells the app that those two belong together. Example, paying for internet with a Visa:

```
Internet bill ──paid from──▶ Visa card ──card's bill──▶ Visa bill ──paid from──▶ Checking
   (bill)                    (account)                   (bill)                   (account)
```

The bank account is where it stops. A bank account has no bill, so it has no link onward. The Visa card doesn't store "paid by Checking" anywhere: that belongs to the Visa bill, like any other bill.

### Can it go in a circle?

| Case | What happens |
|---|---|
| Visa bill paid from a bank account (normal) | The chain ends at the bank account. |
| Visa bill paid from the Visa card itself | Not allowed. The app refuses it on the bill, on a payment, when linking the card, and when setting accounts in bulk. |
| Visa bill paid from a Mastercard, and the Mastercard bill paid from the Visa | Unusual but possible, for example with balance transfers. Allowed, and harmless, for the reason below. |

**The app never follows the chain.** Every feature looks at one link at a time:

- An account page asks only "which bills and payments are paid from this account?"
- Reports ask only "was this paid from a card, and which bill is that card's?" They then compare dated payments. A payment on a credit card bill is never itself counted as a charge, whatever it was paid from.

So even a circle of cards can't cause an endless loop or count money twice.

## Approaches

- **1. An accounts list that bills and payments point to — chosen by the owner.** The most work, but the only one that stores the account on the bill, which is what finds autopay bills.
- 2. A text field on each payment. Quick, but typos split accounts, cards can't link to their bills, and unpaid bills have no account.
- 3. Accounts replace the payment method. One less field, but loses how a payment was sent, such as through PayPal or by check.

## What gets built

### Accounts
- **Fields:** name (unique, ignoring capitals), type, optional notes, and for credit cards an optional card's bill.
- **Types:** Bank account, Credit card, Other *(my call: Other covers a PayPal balance or cash)*. A debit card is a payment method on a bank account, not an account.
- **Card's bill:** chosen from bills in the Credit Card category. Two cards may share one bill, such as one for each spouse *(my call)*. Without one, nothing charged to that card is subtracted in reports, because its payments aren't tracked.
  - If the linked bill is moved to another category, the link stays but reports treat the card as having no bill until it's moved back. Deleting the bill removes the link *(my call)*.
- **New card number or expiry date:** keep the same account.
- **Archiving:** hides an account from the lists you choose from and keeps its history. If active bills still use it, the app says how many, and its page keeps listing them.
- **Deleting:** only if no bill or payment uses it, as with categories.
- **Changing type** is refused if it would break the rules below for existing bills or payments *(my call)*.

### Accounts page
In the sidebar after Categories. Lists each account with its type, number of bills using it and last payment date. Archived accounts are behind a filter.

### One account's page
```
Everyday Checking                                   Bank account   [Edit] [Archive]
Out per month: $1,840 average · $2,310 highest · $1,905 projected next month
[bar chart: last 12 months, this month and the next three]

UPDATE THESE IF IT CHANGES
Autopay        Internet     $80   PayPal/Venmo     due Jan 15
Usually paid   Visa bill    $500                   due Jan 28

PAID FROM HERE BEFORE
               Car tax      $210  last paid Mar 3, 2026     [Set as usual account]
```
- **Update these if it changes:** active bills whose usual account is this one, autopay first, then by due date.
- **Paid from here before:** active bills with a payment from this account but a different usual account, or none. **Set as usual account** fixes the bill in one click *(my call)*.
- **Out per month:** the full amount leaving, including credit card payments, over the last 12 complete months, or since the account's first payment if that's later. On a credit card it reads "Charged per month".
- **Projected:** uses the same projections as Reports. A bill counts toward its usual account or, if it has none, the account of its latest payment.
- **Credit cards** also show their bill and the account it's usually paid from.

### Bills
- A new optional field, **Usually paid from**, for every bill, autopay or not. It's shown on the bill's page.
- Changing it affects future payments only. Past payments keep their account.

### Payments
- A new optional field, **Paid from**, filled in from the bill and changeable.
- For an autopay bill, the payment method is filled in too. Choosing a credit card account selects Credit Card as the method *(my call)*.
- The account appears in the payments list, and search matches its name. A filter shows one account, or payments with no account.

### Which methods go with which accounts *(my call)*
- The method **Credit Card** needs a credit card account, or no account.
- A **credit card account** accepts Credit Card, PayPal/Venmo and Other.
- The same rules apply to a bill's autopay method, and everywhere accounts can be set, including the API.

### Setting accounts on old payments
On the Payments page, search or filter, then choose an account under **Set account for all results**.

- It covers every result, not only the page you're on.
- A confirmation shows how many payments will change, and how many will be skipped and why.
- It skips payments that already have an account, unless you tick **Replace existing accounts**.
- It skips payments whose method doesn't fit, and a card's own bill.
- If the results change between confirming and applying, nothing is changed and you're asked to check again.
- Notes are never changed or interpreted. The owner decides what "Discover" meant.

### Reports
The matching from 1.7.0 stays, but runs per card:

1. A payment is a **charge** if it was paid from a credit card account, whatever the method, or if its method is Credit Card and it has no account. So paying through PayPal with a card now counts as a charge.
2. Charges on a card that has a bill are subtracted only from payments on that bill. Each bill has its own starting point: one month before its first payment.
3. Charges on a card without a bill are never subtracted. This removes the known limit in 1.7.0.
4. Charges with no account are then subtracted from whatever remains of all credit card payments, as today.

Everything else stays: dates, carry-over, projections, hidden categories and the Credit Card category as the only place amounts are subtracted. Until accounts are set, the numbers don't change.

### JSON API
Accounts can be listed, created, changed, archived and deleted under `/api/v1/accounts`. Bills and payments gain an optional `account_id`, and payments can be filtered by it.

## Constraints

- Python 3.11, FastAPI, pymongo and TinyMongo (no `$setOnInsert` or `collation`), Jinja, Tailwind and htmx, in the existing layers and style.
- No data conversion: a missing account means none was recorded.
- Tests use a real database and aim for full coverage of new code. Docs are updated in the same change.
- The repository is public: no real accounts, bills or note text in code, tests, docs or pull requests.

## Delivery

Two pull requests, each usable on its own *(my call)*:

1. **1.8.0:** accounts, both forms, the account pages and setting old payments in bulk. Reports don't change.
2. **1.10.0:** reports match charges per card.

This lets the owner fill in old payments and check them before any report numbers move.

## Left to the builder

- Names of functions, files and indexes, and exact wording and layout in the existing style.
- How the forms fill in the account and method in the browser.
