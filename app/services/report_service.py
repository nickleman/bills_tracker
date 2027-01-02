"""Reports & graphs: pure date/projection helpers and async report builders."""

import re
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Literal, cast

from bson import ObjectId
from bson.errors import InvalidId
from dateutil.relativedelta import relativedelta
from pymongo.asynchronous.database import AsyncDatabase

from app.models.bill import Bill, BillFrequency, BillStatus
from app.models.category import OTHER_KEY, PALETTE, Category, CategoryNames
from app.models.payment import PaymentMethod
from app.models.report import (
    BillDetail,
    BillRow,
    BillSort,
    CategoryMeta,
    CategoryRow,
    MonthlyReport,
    MonthPoint,
    NamedAmount,
    NamedCount,
    PaymentPoint,
    RecentPayment,
    SummaryReport,
    WeekPoint,
)
from app.services.bill_service import ACTIVE
from app.services.card_offsets import (
    CREDIT_CARD_KEY,
    CardPayment,
    Charge,
    Offset,
    match_charges,
    net,
)
from app.services.category_service import category_names, list_categories

RangeKey = Literal["6m", "12m", "24m", "all", "custom"]
PRESET_KEYS: tuple[str, ...] = ("6m", "12m", "24m", "all")

_RANGE_MONTHS: dict[str, int] = {"6m": 6, "12m": 12, "24m": 24}


def month_start(d: date) -> date:
    return d.replace(day=1)


def month_end(d: date) -> date:
    """Last day of d's month."""
    return month_start(d) + relativedelta(months=1) - timedelta(days=1)


MIN_MONTH = date(2000, 1, 1)
_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


@dataclass(frozen=True)
class ReportRange:
    """A report range: a preset key, or custom whole months (first-of-month dates)."""

    key: RangeKey
    start_month: date | None = None
    end_month: date | None = None

    def cookie_value(self) -> str:
        if self.key == "custom" and self.start_month and self.end_month:
            return f"custom:{self.start_month:%Y-%m}:{self.end_month:%Y-%m}"
        return self.key

    def query(self) -> dict[str, str]:
        out = {"range": self.key}
        if self.key == "custom" and self.start_month and self.end_month:
            out["from"] = f"{self.start_month:%Y-%m}"
            out["to"] = f"{self.end_month:%Y-%m}"
        return out


def parse_month(value: str) -> date:
    """Strict YYYY-MM to the first of that month; ValueError otherwise."""
    if not _MONTH_RE.match(value):
        raise ValueError(f"Invalid month: {value!r}")
    return date(int(value[:4]), int(value[5:]), 1)


def make_range(key: RangeKey, from_: str | None, to: str | None, today: date) -> ReportRange:
    """Build a range; presets ignore from/to. Custom swaps reversed months and
    clamps the end to the current month. Raises ValueError on bad input."""
    if key != "custom":
        return ReportRange(key)
    if from_ is None or to is None:
        raise ValueError("Custom range needs both from and to")
    start, end = sorted((parse_month(from_), parse_month(to)))
    cur = month_start(today)
    return ReportRange("custom", max(min(start, cur), MIN_MONTH), max(min(end, cur), MIN_MONTH))


def parse_cookie(value: str | None, today: date) -> ReportRange | None:
    """Range from a cookie value, or None when missing or unparseable."""
    if not value:
        return None
    if value in PRESET_KEYS:
        return ReportRange(cast(RangeKey, value))
    parts = value.split(":")
    if len(parts) != 3 or parts[0] != "custom":
        return None
    try:
        return make_range("custom", parts[1], parts[2], today)
    except ValueError:
        return None


def resolve_range(
    rng: ReportRange, today: date, earliest_payment: date | None
) -> tuple[date, date]:
    """Return (start, end) for a range.

    Presets end on the last day of today's month, which keeps payments recorded
    ahead (dated later this month) visible. Custom ends on its end month's last day.
    """
    if rng.key == "custom" and rng.start_month and rng.end_month:
        return rng.start_month, month_end(rng.end_month)
    end = month_end(today)
    if rng.key == "all":
        return month_start(earliest_payment or today), end
    months = _RANGE_MONTHS[rng.key]
    return month_start(today) - relativedelta(months=months - 1), end


def month_starts(start: date, end: date) -> list[date]:
    """First-of-month for every month touching [start, end]."""
    out: list[date] = []
    cur = month_start(start)
    while cur <= end:
        out.append(cur)
        cur += relativedelta(months=1)
    return out


def horizon_end(today: date) -> date:
    """Last day of the month three months after today's month."""
    return month_start(today) + relativedelta(months=4) - timedelta(days=1)


def project_occurrences(
    due: date, delta: relativedelta | None, today: date, horizon: date
) -> list[date]:
    """Projected due dates up to the horizon.

    An overdue occurrence is returned dated today; recurring bills then
    continue on their original schedule (computed from `due` to avoid drift).
    """
    if delta is None:
        d = today if due < today else due
        return [d] if d <= horizon else []
    out: list[date] = []
    if due < today:
        out.append(today)
    k = 0
    while due + delta * k < today:
        k += 1
    while (d := due + delta * k) <= horizon:
        out.append(d)
        k += 1
    return out


def week_starts(today: date, count: int) -> list[date]:
    """Mondays, oldest first; the last is this week's Monday."""
    monday = today - timedelta(days=today.weekday())
    return [monday - timedelta(weeks=count - 1 - i) for i in range(count)]


def change_pct(trailing: float, prior: float) -> int | None:
    if not prior:
        return None
    return round((trailing - prior) / prior * 100)


def average_of_last(amounts_newest_first: list[float], n: int = 3) -> float | None:
    recent = amounts_newest_first[:n]
    if not recent:
        return None
    return sum(recent) / len(recent)


# --- async builders -------------------------------------------------------


def _rk(key: str, known: Mapping[str, Any]) -> str:
    """Report key for a bill's category: unknown keys count under other."""
    return key if key in known else OTHER_KEY


def _slot(color: str) -> int:
    return PALETTE.index(color) if color in PALETTE else len(PALETTE)


def fold_categories(
    totals: dict[str, float], cats: list[Category], limit: int = 7
) -> tuple[list[CategoryMeta], list[str]]:
    """Series for the stacked chart and the names folded into Other.

    The `limit` largest non-other categories (by total) are drawn, ordered by the
    palette slot of their stored colour; Other plus the rest form one last series.
    Colours clashing with a higher-ranked series (or Other) are replaced for
    display only.
    """
    other = next((c for c in cats if c.key == OTHER_KEY), None)
    other_name = other.name if other else "Other"
    other_color = other.color if other else PALETTE[5]
    ranked = sorted(
        (c for c in cats if c.key != OTHER_KEY and totals.get(c.key, 0) > 0),
        key=lambda c: (-totals[c.key], c.name.casefold()),
    )
    top, rest = ranked[:limit], ranked[limit:]

    taken = {c.color for c in top} | {other_color}
    used = {other_color}
    shown: dict[str, str] = {}
    for c in top:
        color = c.color
        if color in used:
            color = next((p for p in PALETTE if p not in taken), c.color)
            taken.add(color)
        used.add(color)
        shown[c.key] = color

    drawn = sorted(top, key=lambda c: (_slot(c.color), c.name.casefold()))
    meta = [
        CategoryMeta(category=c.key, label=c.name, color=shown[c.key], keys=[c.key]) for c in drawn
    ]
    meta.append(
        CategoryMeta(
            category=OTHER_KEY,
            label=other_name,
            color=other_color,
            keys=[OTHER_KEY, *(c.key for c in rest)],
        )
    )
    return meta, [c.name for c in rest]


def _bounds(start: date, end: date) -> dict[str, Any]:
    """Naive datetime filter for start <= paid_date < end + 1 day."""
    return {
        "$gte": datetime.combine(start, time.min),
        "$lt": datetime.combine(end + timedelta(days=1), time.min),
    }


async def _load_bills(db: AsyncDatabase) -> dict[str, Bill]:
    return {str(d["_id"]): Bill(**d) async for d in db.bills.find({})}


async def _earliest_payment_month(db: AsyncDatabase) -> date | None:
    doc = await db.payments.find_one({}, sort=[("paid_date", 1)])
    return month_start(doc["paid_date"].date()) if doc else None


async def _complete_months(db: AsyncDatabase, start: date, end: date, cur: date) -> list[date]:
    """Complete months averaged over: from the later of range start and the first
    month with any payment, up to the month before the current one."""
    earliest = await _earliest_payment_month(db)
    if earliest is None:
        return []
    first = max(month_start(start), earliest)
    return [m for m in month_starts(first, end) if m < cur]


async def get_range(db: AsyncDatabase, rng: ReportRange, today: date) -> tuple[date, date]:
    earliest: date | None = None
    if rng.key == "all":
        earliest = await _earliest_payment_month(db)
    return resolve_range(rng, today, earliest)


async def month_options(db: AsyncDatabase, today: date) -> list[date]:
    """Selectable months: earliest payment month (or this month) through this month."""
    cur = month_start(today)
    first = await _earliest_payment_month(db) or cur
    return month_starts(min(first, cur), cur)


def _offsets_by_month(offsets: list[Offset], *, projected: bool) -> dict[date, dict[str, float]]:
    """Month to source category to the amount left out of Credit Card."""
    out: dict[date, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for o in offsets:
        if o.projected == projected:
            out[month_start(o.day)][o.category] += o.amount
    return out


def _subtract_offsets(
    by_month: dict[date, dict[str, float]], offsets: dict[date, dict[str, float]]
) -> None:
    """Make each month's Credit Card amount net, in place."""
    for m, amounts in by_month.items():
        if m in offsets:
            amounts[CREDIT_CARD_KEY] = net(
                amounts.get(CREDIT_CARD_KEY, 0), sum(offsets[m].values())
            )


async def _recent_paid(
    db: AsyncDatabase,
    bills: dict[str, Bill],
    known: Mapping[str, Any],
    offsets: list[Offset],
    today: date,
) -> tuple[dict[date, dict[str, float]], dict[date, int]]:
    """Per-category paid totals and payment counts for last and this calendar month,
    independent of the report range (which may exclude them)."""
    cur = month_start(today)
    prev = cur - relativedelta(months=1)
    paid: dict[date, dict[str, float]] = {prev: defaultdict(float), cur: defaultdict(float)}
    counts: dict[date, int] = {prev: 0, cur: 0}
    async for p in db.payments.find({"paid_date": _bounds(prev, month_end(cur))}):
        bill = bills.get(str(p["bill_id"]))
        if bill is None:
            continue
        m = month_start(p["paid_date"].date())
        paid[m][_rk(bill.category, known)] += p["amount_paid"]
        counts[m] += 1
    _subtract_offsets(paid, _offsets_by_month(offsets, projected=False))
    return paid, counts


@dataclass(frozen=True)
class ProjectedPayment:
    bill_id: str
    day: date
    category: str
    amount: float
    method: str | None


async def projected_payments(
    db: AsyncDatabase, known: Mapping[str, Any], today: date
) -> list[ProjectedPayment]:
    """Expected payments up to the horizon, each with the method it will likely use:
    the autopay method, else the one last used."""
    out: list[ProjectedPayment] = []
    horizon = horizon_end(today)
    amounts: dict[str, list[float]] = defaultdict(list)
    last_method: dict[str, str] = {}
    async for p in db.payments.find({}, sort=[("paid_date", -1)]):
        amounts[str(p["bill_id"])].append(p["amount_paid"])
        last_method.setdefault(str(p["bill_id"]), p["payment_method"])
    async for doc in db.bills.find(ACTIVE):
        bill = Bill(**doc)
        if not bill.recurring and bill.status not in (BillStatus.upcoming, BillStatus.overdue):
            continue
        delta = (
            BillFrequency(bill.frequency).as_delta() if bill.recurring and bill.frequency else None
        )
        avg = average_of_last(amounts.get(str(bill.id), []))
        amount = avg if avg is not None else bill.amount
        method = (bill.autopay and bill.autopay_method) or last_method.get(str(bill.id))
        out.extend(
            ProjectedPayment(str(bill.id), occ, _rk(bill.category, known), amount, method)
            for occ in project_occurrences(bill.due_date.date(), delta, today, horizon)
        )
    return out


async def get_card_offsets(db: AsyncDatabase, today: date) -> list[Offset]:
    """What to leave out of Credit Card, because it pays for bills counted elsewhere.

    Matched over the whole history, whatever the report range, then on through the
    projected payments.
    """
    known = await category_names(db)
    if CREDIT_CARD_KEY not in known:
        return []
    bills = await _load_bills(db)
    charges: list[Charge] = []
    payments: list[CardPayment] = []

    def add(day: date, category: str, amount: float, method: str | None, projected: bool) -> None:
        if category == CREDIT_CARD_KEY:
            payments.append(CardPayment(day, amount, projected))
        elif method == PaymentMethod.card:
            charges.append(Charge(day, amount, category, projected))

    # This week can run into next month, and the weekly totals count all of it.
    sunday = today + timedelta(days=6 - today.weekday())
    end = datetime.combine(max(month_end(today), sunday) + timedelta(days=1), time.min)
    async for p in db.payments.find({"paid_date": {"$lt": end}}, sort=[("paid_date", 1)]):
        bill = bills.get(str(p["bill_id"]))
        if bill is not None:
            category = _rk(bill.category, known)
            add(p["paid_date"].date(), category, p["amount_paid"], p["payment_method"], False)
    for e in await projected_payments(db, known, today):
        add(e.day, e.category, e.amount, e.method, True)
    return match_charges(charges, payments)


async def get_projection(
    db: AsyncDatabase, today: date, offsets: list[Offset] | None = None
) -> dict[date, dict[str, float]]:
    """Projected spend per month and category, Credit Card net of `offsets`
    (worked out here when not given)."""
    cur = month_start(today)
    known = await category_names(db)
    if offsets is None:
        offsets = await get_card_offsets(db, today)
    out: dict[date, dict[str, float]] = {
        cur + relativedelta(months=i): defaultdict(float) for i in range(4)
    }
    for e in await projected_payments(db, known, today):
        out[month_start(e.day)][e.category] += e.amount
    _subtract_offsets(out, _offsets_by_month(offsets, projected=True))
    return out


async def get_monthly_report(
    db: AsyncDatabase, start: date, end: date, today: date
) -> MonthlyReport:
    bills = await _load_bills(db)
    cats = await list_categories(db)
    known = {c.key: c for c in cats}
    paid: dict[date, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    any_payment = False
    async for p in db.payments.find({"paid_date": _bounds(start, end)}):
        bill = bills.get(str(p["bill_id"]))
        if bill is None:
            continue
        any_payment = True
        paid[month_start(p["paid_date"].date())][_rk(bill.category, known)] += p["amount_paid"]

    offsets = await get_card_offsets(db, today)
    paid_offsets = _offsets_by_month(offsets, projected=False)
    projected_offsets = _offsets_by_month(offsets, projected=True)
    _subtract_offsets(paid, paid_offsets)
    projection = await get_projection(db, today, offsets)
    cur = month_start(today)
    in_range = month_starts(start, end)
    all_months = list(in_range)
    if in_range[-1] == cur:
        all_months += [cur + relativedelta(months=i) for i in (1, 2, 3)]
    keys = {OTHER_KEY}
    for m in all_months:
        keys.update(k for k, v in paid.get(m, {}).items() if v)
        keys.update(k for k, v in projection.get(m, {}).items() if v)
        if m in paid_offsets or m in projected_offsets:
            keys.add(CREDIT_CARD_KEY)  # even when nothing is left of it
    points: list[MonthPoint] = []
    chart_totals: dict[str, float] = defaultdict(float)
    card_offset = 0.0
    for m in all_months:
        is_future = m > cur
        is_current = m == cur
        pbc = {} if is_future else paid.get(m, {})
        proj = projection.get(m, {}) if m >= cur else {}
        paid_off = {} if is_future else paid_offsets.get(m, {})
        proj_off = projected_offsets.get(m, {})
        card_offset += sum(paid_off.values()) + sum(proj_off.values())
        for k in keys:
            chart_totals[k] += pbc.get(k, 0) + proj.get(k, 0)
        points.append(
            MonthPoint(
                month=m,
                label=m.strftime("%b %Y"),
                paid=round(sum(pbc.values()), 2),
                projected=round(sum(proj.values()), 2),
                is_current=is_current,
                is_future=is_future,
                paid_by_category={k: round(pbc.get(k, 0), 2) for k in sorted(keys)},
                projected_by_category={k: round(proj.get(k, 0), 2) for k in sorted(keys)},
                paid_card_offsets={k: round(v, 2) for k, v in sorted(paid_off.items())},
                projected_card_offsets={k: round(v, 2) for k, v in sorted(proj_off.items())},
            )
        )
    # Ranked by its full amount, so a card keeps its series when little is left of it.
    chart_totals[CREDIT_CARD_KEY] += card_offset

    complete = await _complete_months(db, start, end, cur)
    prev = cur - relativedelta(months=1)
    recent, _ = await _recent_paid(db, bills, known, offsets, today)
    next_month = cur + relativedelta(months=1)
    rows: list[CategoryRow] = []
    for cat in cats:
        c = cat.key
        total = sum(paid[m].get(c, 0) for m in in_range if m in paid)
        nxt = projection[next_month].get(c, 0)
        if not total and not nxt and not (c == CREDIT_CARD_KEY and card_offset):
            continue
        avg = (
            sum(paid[m].get(c, 0) for m in complete if m in paid) / len(complete) if complete else 0
        )
        rows.append(
            CategoryRow(
                category=c,
                label=cat.name,
                color=cat.color,
                last_month=round(recent[prev].get(c, 0), 2),
                monthly_average=round(avg, 2),
                total=round(total, 2),
                next_projected=round(nxt, 2),
            )
        )
    meta, folded = fold_categories(chart_totals, cats)
    # Rows follow the chart: a drawn category shows its display colour.
    shown = {m.category: m.color for m in meta if m.category != OTHER_KEY}
    rows = [r.model_copy(update={"color": shown.get(r.category, r.color)}) for r in rows]
    return MonthlyReport(
        start=start,
        end=end,
        months=points,
        categories=rows,
        category_meta=meta,
        folded=folded,
        has_payments=any_payment,
        card_offset=round(card_offset, 2),
    )


async def get_summary_report(
    db: AsyncDatabase, start: date, end: date, today: date
) -> SummaryReport:
    monthly = await get_monthly_report(db, start, end, today)
    bills = await _load_bills(db)
    names = await category_names(db)
    stored = {c.key: c.color for c in await list_categories(db)}
    shown = {m.category: m.color for m in monthly.category_meta if m.category != OTHER_KEY}
    cur = month_start(today)
    prev = cur - relativedelta(months=1)
    by_month = {m.month: m for m in monthly.months}
    next_month = cur + relativedelta(months=1)
    # The headline tiles always describe today's months, whatever the range.
    offsets = await get_card_offsets(db, today)
    recent, counts = await _recent_paid(db, bills, names, offsets, today)
    paid_this_month = sum(recent[cur].values())
    paid_last_month = sum(recent[prev].values())
    cur_count = counts[cur]
    projection = await get_projection(db, today, offsets)
    projected_next = round(sum(projection[next_month].values()), 2)
    cat_totals: dict[str, float] = defaultdict(float)
    methods: dict[str, int] = defaultdict(int)
    async for p in db.payments.find({"paid_date": _bounds(start, end)}):
        bill = bills.get(str(p["bill_id"]))
        if bill is None:
            continue
        cat_totals[_rk(bill.category, names)] += p["amount_paid"]
        methods[PaymentMethod(p["payment_method"]).label] += 1
    paid_offsets = [o for o in offsets if not o.projected]
    card_offset = sum(o.amount for o in paid_offsets if start <= o.day <= end)
    if card_offset:
        cat_totals[CREDIT_CARD_KEY] = net(cat_totals[CREDIT_CARD_KEY], card_offset)

    complete = await _complete_months(db, start, end, cur)
    avg = sum(by_month[m].paid for m in complete) / len(complete) if complete else 0

    weeks = week_starts(today, 12)
    week_totals: dict[date, float] = {w: 0.0 for w in weeks}
    week_end = weeks[-1] + timedelta(days=6)
    async for p in db.payments.find({"paid_date": _bounds(weeks[0], week_end)}):
        d = p["paid_date"].date()
        week_totals[d - timedelta(days=d.weekday())] += p["amount_paid"]
    for o in paid_offsets:
        week = o.day - timedelta(days=o.day.weekday())
        if week in week_totals:
            week_totals[week] = net(week_totals[week], o.amount)

    return SummaryReport(
        paid_this_month=round(paid_this_month, 2),
        paid_this_month_count=cur_count,
        last_month=round(paid_last_month, 2),
        projected_next_month=projected_next,
        monthly_average=round(avg, 2),
        category_totals=[
            NamedAmount(name=names[c], amount=round(v, 2), color=shown.get(c) or stored[c])
            for c, v in sorted(cat_totals.items(), key=lambda kv: -kv[1])
            if v
        ],
        weekly=[
            WeekPoint(week_start=w, label=w.strftime("%b %d"), total=round(week_totals[w], 2))
            for w in weeks
        ],
        methods=[
            NamedCount(name=n, count=c) for n, c in sorted(methods.items(), key=lambda kv: -kv[1])
        ],
        has_payments=monthly.has_payments,
        card_offset=round(card_offset, 2),
    )


# --- per-bill rows & detail -------------------------------------------------


async def _payments_by_bill(db: AsyncDatabase) -> dict[str, list[dict[str, Any]]]:
    """All payments grouped by bill id, newest first."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    async for p in db.payments.find({}).sort("paid_date", -1):
        grouped[str(p["bill_id"])].append(p)
    return grouped


def _make_row(
    bill_id: str, bill: Bill, payments: list[dict[str, Any]], today: date, names: CategoryNames
) -> BillRow:
    one_ago = today - relativedelta(years=1)
    two_ago = today - relativedelta(years=2)
    end = month_end(today)
    trailing = prior = 0.0
    for p in payments:
        d = p["paid_date"].date()
        if one_ago < d <= end:
            trailing += p["amount_paid"]
        elif two_ago < d <= one_ago:
            prior += p["amount_paid"]
    last = payments[0] if payments else None
    category = _rk(bill.category, names)
    return BillRow(
        id=bill_id,
        name=bill.name,
        category=category,
        category_label=names[category],
        archived=bill.archived_at is not None,
        last_payment_amount=last["amount_paid"] if last else None,
        last_payment_date=last["paid_date"].date() if last else None,
        trailing_12=round(trailing, 2),
        prior_12=round(prior, 2),
        change_pct=change_pct(trailing, prior),
    )


async def get_bill_rows(
    db: AsyncDatabase,
    today: date,
    q: str | None = None,
    category: str | None = None,
    sort: BillSort = "name",
    include_archived: bool = False,
) -> list[BillRow]:
    bills = await _load_bills(db)
    names = await category_names(db)
    grouped = await _payments_by_bill(db)
    needle = q.lower() if q else None
    rows: list[BillRow] = []
    for bid, bill in bills.items():
        if bill.archived_at is not None and not include_archived:
            continue
        if needle and needle not in bill.name.lower():
            continue
        if category is not None and _rk(bill.category, names) != category:
            continue
        rows.append(_make_row(bid, bill, grouped.get(bid, []), today, names))

    rows.sort(key=lambda r: r.name.lower())
    if sort == "change":
        rows.sort(key=lambda r: (r.change_pct is None, -abs(r.change_pct or 0)))
    elif sort == "spend":
        rows.sort(key=lambda r: -r.trailing_12)
    elif sort == "recent":
        rows.sort(key=lambda r: (r.last_payment_date is None, _neg_ordinal(r.last_payment_date)))
    return rows


def _neg_ordinal(d: date | None) -> int:
    return -d.toordinal() if d else 0


async def get_bill_detail(
    db: AsyncDatabase, bill_id: str, start: date, end: date, today: date
) -> BillDetail | None:
    try:
        oid = ObjectId(bill_id)
    except (InvalidId, TypeError):
        return None
    doc = await db.bills.find_one({"_id": oid})
    if doc is None:
        return None
    bill = Bill(**doc)
    payments = [p async for p in db.payments.find({"bill_id": bill_id}).sort("paid_date", -1)]
    row = _make_row(bill_id, bill, payments, today, await category_names(db))

    lo = datetime.combine(start, time.min)
    hi = datetime.combine(end + timedelta(days=1), time.min)
    points = sorted(
        (
            PaymentPoint(date=p["paid_date"].date(), amount=p["amount_paid"])
            for p in payments
            if lo <= p["paid_date"] < hi
        ),
        key=lambda pt: pt.date,
    )
    # min/max return the first extreme in iteration order (oldest first), so ties pick earliest.
    highest = max(points, key=lambda pt: pt.amount) if points else None
    lowest = min(points, key=lambda pt: pt.amount) if points else None
    average = round(sum(pt.amount for pt in points) / len(points), 2) if points else None
    return BillDetail(
        row=row,
        frequency=BillFrequency(bill.frequency).value.title() if bill.frequency else None,
        autopay=bill.autopay,
        autopay_method=PaymentMethod(bill.autopay_method).label if bill.autopay_method else None,
        average=average,
        highest=highest,
        lowest=lowest,
        count=len(points),
        points=points,
        recent=[
            RecentPayment(
                date=p["paid_date"].date(),
                amount=p["amount_paid"],
                method=PaymentMethod(p["payment_method"]).label,
            )
            for p in payments[:5]
        ],
    )


async def default_bill_id(db: AsyncDatabase) -> str | None:
    names = {str(d["_id"]): d["name"] async for d in db.bills.find(ACTIVE, {"name": 1})}
    async for p in db.payments.find({}).sort("paid_date", -1):
        if str(p["bill_id"]) in names:
            return str(p["bill_id"])
    # Sorted here rather than via a collation, which TinyMongo silently ignores.
    return min(names, key=lambda i: names[i].casefold(), default=None)
