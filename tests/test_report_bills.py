from datetime import date, datetime

from bson import ObjectId

from app.database import get_database
from app.models.bill import BillCategory
from app.models.report import PaymentPoint, RecentPayment
from app.services import report_service
from tests.report_fixtures import make_bill, make_payment, seed_bills

T = date(2026, 12, 4)


def names(rows):
    return [r.name for r in rows]


async def test_rows_by_name_excludes_archived(client):
    db = get_database()
    await seed_bills(db)
    rows = await report_service.get_bill_rows(db, T)
    assert names(rows) == ["Electric", "Netflix", "Zoo Insurance"]
    e, n, z = rows
    assert (e.trailing_12, e.prior_12, e.change_pct) == (130, 100, 30)
    assert e.category_label == "Utilities" and e.archived is False
    assert (e.last_payment_amount, e.last_payment_date) == (130, date(2026, 6, 10))
    assert n.change_pct is None and z.last_payment_amount is None and z.change_pct is None


async def test_rows_sorts(client):
    db = get_database()
    await seed_bills(db)
    full = ["Electric", "Netflix", "Zoo Insurance"]
    assert names(await report_service.get_bill_rows(db, T, sort="change")) == full
    assert names(await report_service.get_bill_rows(db, T, sort="spend")) == full
    assert names(await report_service.get_bill_rows(db, T, sort="recent")) == [
        "Netflix", "Electric", "Zoo Insurance",
    ]  # fmt: skip


async def test_rows_filters(client):
    db = get_database()
    await seed_bills(db)
    assert names(await report_service.get_bill_rows(db, T, q="NET")) == ["Netflix"]
    cat = await report_service.get_bill_rows(db, T, category=BillCategory.insurance)
    assert names(cat) == ["Zoo Insurance"]
    assert "Old Gym" in names(await report_service.get_bill_rows(db, T, include_archived=True))


async def test_rows_window_edges(client):
    db = get_database()
    b = await make_bill(db, name="Edge")
    await make_payment(db, b, datetime(2025, 12, 4), 10)  # exactly 1y ago: prior
    await make_payment(db, b, datetime(2025, 12, 5), 20)  # trailing
    await make_payment(db, b, datetime(2024, 12, 4), 99)  # exactly 2y ago: excluded
    (row,) = await report_service.get_bill_rows(db, T)
    assert (row.trailing_12, row.prior_12) == (20, 10)


async def test_detail(client):
    db = get_database()
    ids = await seed_bills(db)
    d = await report_service.get_bill_detail(db, ids["Electric"], date(2025, 1, 1), T, T)
    assert d is not None
    assert (d.average, d.count) == (115, 2)
    assert d.frequency == "Monthly" and d.autopay and d.autopay_method == "Card"
    assert d.highest == PaymentPoint(date=date(2026, 6, 10), amount=130)
    assert d.lowest == PaymentPoint(date=date(2025, 6, 10), amount=100)
    assert [p.date for p in d.points] == [date(2025, 6, 10), date(2026, 6, 10)]
    assert d.recent[0] == RecentPayment(date=date(2026, 6, 10), amount=130, method="Card")
    empty = await report_service.get_bill_detail(db, ids["Electric"], date(2026, 7, 1), T, T)
    assert empty is not None
    assert empty.count == 0 and empty.average is None and empty.highest is None
    assert empty.points == [] and len(empty.recent) == 2 and empty.row.trailing_12 == 130


async def test_detail_non_recurring(client):
    db = get_database()
    ids = await seed_bills(db)
    d = await report_service.get_bill_detail(db, ids["Netflix"], date(2026, 1, 1), T, T)
    assert d is not None and d.frequency is None and d.autopay_method is None


async def test_detail_unknown_and_invalid(client):
    db = get_database()
    assert await report_service.get_bill_detail(db, "nope", date(2026, 1, 1), T, T) is None
    assert await report_service.get_bill_detail(db, str(ObjectId()), date(2026, 1, 1), T, T) is None


async def test_detail_archived_bill_is_returned(client):
    db = get_database()
    ids = await seed_bills(db)
    d = await report_service.get_bill_detail(db, ids["Old Gym"], date(2026, 1, 1), T, T)
    assert d is not None and d.row.archived is True and d.count == 1


async def test_default_bill_id(client):
    db = get_database()
    assert await report_service.default_bill_id(db) is None
    ids = await seed_bills(db)
    assert await report_service.default_bill_id(db) == ids["Netflix"]  # Old Gym ignored


async def test_default_bill_id_no_payments_falls_back_to_name(client):
    db = get_database()
    await make_bill(db, name="Zed")
    first = await make_bill(db, name="alpha")
    await make_bill(db, name="Old", archived_at=datetime(2026, 1, 1))
    assert await report_service.default_bill_id(db) == first


async def test_rows_sorts_differ_from_name_order(client):
    db = get_database()
    # name: Aaa Bbb Ccc Ddd Eee
    spec = {
        "Aaa": (100, 120),  # +20%
        "Bbb": (100, 50),  # -50%
        "Ccc": (0, 500),  # no prior -> change None, biggest spender
        "Ddd": (100, 120),  # +20% (ties Aaa)
        "Eee": (100, 100),  # 0%
    }
    for name, (prior, trailing) in spec.items():
        bid = await make_bill(db, name=name)
        if prior:
            await make_payment(db, bid, datetime(2025, 6, 1), prior)
        await make_payment(db, bid, datetime(2026, 6, 1), trailing)
    rows = await report_service.get_bill_rows(db, T, sort="change")
    assert names(rows) == ["Bbb", "Aaa", "Ddd", "Eee", "Ccc"]
    assert [r.change_pct for r in rows] == [-50, 20, 20, 0, None]
    rows = await report_service.get_bill_rows(db, T, sort="spend")
    assert names(rows) == ["Ccc", "Aaa", "Ddd", "Eee", "Bbb"]


async def test_detail_highest_lowest_ties_pick_earliest(client):
    db = get_database()
    bid = await make_bill(db, name="Tie")
    for d, amt in ((date(2026, 3, 1), 80), (date(2026, 1, 1), 80), (date(2026, 2, 1), 40),
                   (date(2026, 4, 1), 40)):  # fmt: skip
        await make_payment(db, bid, datetime(d.year, d.month, d.day), amt)
    d = await report_service.get_bill_detail(db, bid, date(2026, 1, 1), T, T)
    assert d is not None
    assert d.highest == PaymentPoint(date=date(2026, 1, 1), amount=80)
    assert d.lowest == PaymentPoint(date=date(2026, 2, 1), amount=40)


async def test_rows_trailing_includes_later_this_month(client):
    db = get_database()
    b = await make_bill(db, name="Ahead")
    await make_payment(db, b, datetime(2026, 12, 20), 30)  # recorded ahead, this month
    await make_payment(db, b, datetime(2027, 1, 5), 99)  # next month: excluded
    (row,) = await report_service.get_bill_rows(db, T)
    assert row.trailing_12 == 30
