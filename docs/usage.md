# Using Bills Tracker

- [Dashboard](#dashboard)
- [Bills](#bills)
- [Payments](#payments)
- [Categories](#categories)
- [Accounts](#accounts)
- [Reports](#reports)
- [JSON API](#json-api)

On a phone or tablet, tap the menu button at the top left to move between pages. Lists appear as cards; tap a name under **Sort by** to sort them.

## Dashboard

The cards at the top count your bills by status; click one to see those bills.

Below them are the upcoming bills due within the next 7 days, with what you paid last time. The menu changes the window to 2 weeks, 3 weeks or 1 month, and the app remembers your choice. Upcoming bills whose due date has passed stay in this list until you pay them. **Pay** opens the payment form for that bill.

## Bills

### Adding a bill

Choose **Add Bill**, then fill in the name, amount, due date and category. For a bill that repeats, tick **Recurring bill** and pick how often: weekly, monthly, quarterly, biannual (twice a year), yearly or biennial (every two years).

**Autopay** is a note to yourself that a recurring bill is paid automatically. The app doesn't pay anything or record the payment for you.

**Usually paid from** is the [account](#accounts) the bill is normally paid from, and **Usual payment method** is how. Both are optional, and both fill in the payment form for you. The account's page lists the bill too, and projections in reports use the method to tell which bills will go on a credit card.

### Status

| Status | Meaning |
|---|---|
| Upcoming | Waiting to be paid |
| Paid | Nothing to pay right now |
| Overdue | You marked it overdue |

The app never changes a bill to overdue by itself. To mark one, edit the bill and set its status.

On the Bills page, the **Paid** filter also includes recurring bills whose latest period has been paid, even though their status is already upcoming for the next one.

### Bills that come up now and then

Some bills repeat without a schedule, such as a doctor's office. Add the bill once, without ticking **Recurring bill**, and record a payment each time. It stays marked paid in between.

If a new one arrives and you won't pay it right away, edit the bill: set the new amount and due date, and change the status to upcoming.

### Finding bills

Search by name, click a column heading to sort, and use the status buttons to filter.

### The bill page

Click a bill's name to see its details and **Paid by Year**, which lists the number of payments and the total for each year.

### Archiving and deleting

Archive a bill you no longer have. It disappears from the dashboard, the bills list, the payment form and projections, but its payments still count in reports. The **Archived** filter on the Bills page shows archived bills, and you can unarchive one at any time.

You can delete a bill only if it has no payments. This can't be undone.

## Payments

### Recording a payment

Choose **Record Payment** on the Payments page or on a bill's page, or **Pay** on the dashboard. The list of bills shows the ones that are due first, then the paid ones.

**Credit Card** and **Debit Card** are separate payment methods. Choose the right one, because [reports](#reports) treat credit card payments differently.

**Paid from** is optional. Choosing a bill fills in its usual account and payment method, and you can change both.

What happens to the bill depends on its type:

| Bill | After a payment |
|---|---|
| One-time | Marked paid |
| Recurring, payment made after the previous due date | The due date moves forward one period, and the status becomes upcoming |
| Recurring, payment made on or before the previous due date | Nothing changes; the payment is only added to the history |

The last row lets you add old payments without disturbing the next due date. For a quarterly bill due on May 10, the previous due date is February 10. A payment dated February 11 or later moves the bill to August 10; an earlier one is only recorded.

If you pay the next period that far ahead, such as two months at once, edit the bill to move its due date yourself.

### Finding payments

The search box looks at the bill name, date, amount, method, account and notes, and every word has to match. For example, `electric 2025` finds electric payments from 2025, and `check mar` finds checks from March. To see payments from one account, or those with **No account**, choose it in the list beside the search box.

Click a column heading to sort. Your search, sort and page are part of the address, so you can refresh or bookmark the view.

### Correcting a payment

Payments can't be edited. Delete the wrong one and record it again. Deleting a payment doesn't change the bill, so check the bill's due date and status afterwards.

## Categories

The Categories page is where you add, rename, recolour, merge and delete categories.

- **Merging** moves every bill from one category into another, then removes the first.
- **Deleting** works only for a category with no bills, including archived ones. Merge it instead if it's in use.
- **Other** can be renamed but not deleted or merged away.

## Accounts

The Accounts page lists the bank accounts and cards you pay bills from. Using accounts is optional. Give each one a name you'll recognise, never its number.

| Type | Use it for |
|---|---|
| Bank account | Checking and savings. Use this for a debit card too, as the money comes straight from the bank account. |
| Credit card | A card whose company sends you a bill |
| Other | Anything else, such as a PayPal balance or cash |

### Linking a card to its bill

A credit card appears twice: the card you pay with is an account, and the statement you have to pay is a bill. Under **This card's bill**, choose the bill that belongs to the card. Only bills in the Credit Card category are listed.

```
Internet bill → paid from Visa card → whose bill is the Visa bill → paid from Checking
```

A card can't pay its own bill. The Credit Card payment method needs a credit card account or no account, and a credit card account works with Credit Card, PayPal/Venmo or Other.

### When an account changes

Open an account to see what depends on it:

- **Update these if it changes** lists the active bills usually paid from it, autopay first.
- **Paid from here before** lists active bills that were paid from it at some point but usually aren't. **Set as usual** makes this the bill's usual account, and the payment method shown in the row its usual method.
- **Out per month** is everything paid from the account, including credit card bills, with a projection for the next three months.

If a card only gets a new number or expiry date, keep the same account. If you close an account, move its bills to another one and archive it. Archiving hides it from the forms and keeps its history. You can delete an account only if no bill or payment uses it.

### Filling in old payments

On the Payments page, search or filter for the payments you want, then open **Set account for all results** below the list. To change only some of them, tick their checkboxes first, and it becomes **Set account for 3 selected**. Ticks are kept while you sort or change page, and cleared when you change the search or filter.

You'll see exactly what will change before anything is saved. Payments that already have an account are skipped unless you tick **Replace existing accounts**, and so are payments whose method doesn't go with the account. Choosing **No account** clears the account from all those payments, without that tick.

## Reports

The range buttons cover the last 6, 12 or 24 months, everything, or a custom range of whole months. The app remembers the range you used last.

- **Overview:** this month, last month, next month's projection and the monthly average, with charts by category, week and payment method.
- **Monthly spend:** totals for each month, overall and by category. Untick a category to hide it.
- **By bill:** payments over time for one bill, with its average, highest and lowest.

**Bills paid by credit card** count once on Overview and Monthly spend. They count in their own category, and are subtracted from your later payments on bills in the Credit Card category. Anything a card payment can't cover carries over to the next one. Unticking a category on Monthly spend puts its bills back into Credit Card. All credit cards are treated as one, so bills paid with a card you don't track here are subtracted too. By bill always shows the full payments.

On a phone, a long range makes the monthly charts wider than the screen. They open on the latest months; swipe to see earlier ones.

The monthly charts can show a trend line, either straight or a 3-month average.

**Projections** cover the rest of this month and the next three. Each one uses the average of the bill's last three payments, or the bill's amount if it has none.

## JSON API

Everything is also available as JSON under `/api/v1`. Interactive documentation is at `/docs`, linked as **API Docs** in the sidebar.

```bash
# Upcoming bills
curl 'http://127.0.0.1:8080/api/v1/bills?status=upcoming'

# Record a payment
curl -X POST http://127.0.0.1:8080/api/v1/payments \
  -H 'Content-Type: application/json' \
  -d '{"bill_id": "<id>", "amount_paid": 45.27, "paid_date": "2026-11-17T00:00:00", "payment_method": "bank_transfer"}'
```

Payment methods are `cash`, `card`, `check`, `bank_transfer`, `paypal_venmo` and `other`. Bills refer to a category by its `key`, which `GET /api/v1/categories` lists.
