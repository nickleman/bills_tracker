import json
import re
from datetime import date, datetime

from app.database import get_database
from app.models.category import PALETTE, Category
from app.services import category_service, report_service
from app.services.report_service import fold_categories
from tests.report_fixtures import fixed_today, make_bill, make_payment  # noqa: F401

T = date(2026, 12, 4)
START = date(2026, 7, 1)
END = date(2026, 12, 31)
NOW = datetime(2026, 12, 1)


def cat(key: str, name: str, color: str) -> Category:
    return Category(key=key, name=name, color=color, created_at=NOW)


OTHER = cat("other", "Other", "#008a17")


def test_fold_none_when_7_or_fewer() -> None:
    cats = [cat("a", "A", PALETTE[0]), cat("b", "B", PALETTE[1]), cat("c", "C", PALETTE[2]), OTHER]
    meta, folded = fold_categories({"a": 3, "b": 2, "c": 1}, cats)
    assert [m.category for m in meta] == ["a", "b", "c", "other"]
    assert meta[-1].keys == ["other"]
    assert folded == []


def test_zero_total_not_drawn() -> None:
    cats = [cat("a", "A", PALETTE[0]), cat("b", "B", PALETTE[1]), OTHER]
    meta, folded = fold_categories({"a": 3, "b": 0}, cats)
    assert [m.category for m in meta] == ["a", "other"]
    assert folded == []


def test_fold_top7() -> None:
    cats = [cat(f"c{i}", f"Cat {i}", PALETTE[i % 8]) for i in range(9)] + [OTHER]
    totals = {f"c{i}": float(100 - i) for i in range(9)}
    meta, folded = fold_categories(totals, cats)
    assert len(meta) == 8
    assert {m.category for m in meta[:-1]} == {f"c{i}" for i in range(7)}
    assert meta[-1].category == "other"
    assert meta[-1].keys == ["other", "c7", "c8"]
    assert folded == ["Cat 7", "Cat 8"]


def test_meta_palette_slot_order() -> None:
    cats = [
        cat("a", "A", PALETTE[3]),
        cat("b", "B", PALETTE[0]),
        cat("c", "C", PALETTE[0]),
        cat("d", "D", PALETTE[6]),
        OTHER,
    ]
    meta, _ = fold_categories({"a": 9, "b": 8, "c": 7, "d": 6}, cats)
    # slot order, ties by name; B and C share a colour so C is recoloured afterwards
    assert [m.category for m in meta] == ["b", "c", "a", "d", "other"]


def test_display_dedup() -> None:
    cats = [
        cat("hi", "Hi", "#257de0"),
        cat("lo", "Lo", "#257de0"),
        cat("x", "X", "#f47230"),
        OTHER,
    ]
    meta, _ = fold_categories({"hi": 10, "lo": 5, "x": 1}, cats)
    by = {m.category: m.color for m in meta}
    assert by["hi"] == "#257de0"
    assert by["x"] == "#f47230"
    # first palette colour unused by any drawn series (blue, orange, Other's green taken)
    assert by["lo"] == "#00b894"
    assert by["other"] == "#008a17"
    assert cats[1].color == "#257de0"


async def _paid(key: str, amount: float, month: int = 12, **extra) -> None:
    db = get_database()
    bid = await make_bill(db, name=f"B {key}", category=key, **extra)
    await make_payment(db, bid, datetime(2026, month, 2), amount, "check")


async def test_unknown_key_counts_as_other(client):
    await _paid("gone", 40.0)
    db = get_database()
    m = await report_service.get_monthly_report(db, START, END, T)
    cur = next(x for x in m.months if x.is_current)
    assert cur.paid_by_category["other"] == 40
    assert "gone" not in cur.paid_by_category
    s = await report_service.get_summary_report(db, START, END, T)
    assert [(c.name, c.amount) for c in s.category_totals] == [("Other", 40)]
    rows = await report_service.get_bill_rows(db, T)
    assert (rows[0].category, rows[0].category_label) == ("other", "Other")


async def test_totals_kept_per_key(client):
    await _paid("medical", 60.0)
    await _paid("credit_card", 25.0)
    m = await report_service.get_monthly_report(get_database(), START, END, T)
    cur = next(x for x in m.months if x.is_current)
    assert cur.paid_by_category["medical"] == 60
    assert cur.paid_by_category["credit_card"] == 25
    assert [c.label for c in m.categories] == ["Credit Card", "Medical"]
    assert m.categories[1].color == "#6a4ce2"


async def test_rename_reflected_in_reports(client, fixed_today):  # noqa: F811
    await _paid("medical", 60.0)
    await category_service.update_category(get_database(), "medical", name="Health")
    r = await client.get("/reports/monthly")
    assert "Health" in r.text and "Medical" not in r.text
    s = (await client.get("/api/v1/reports/summary")).json()
    assert [c["name"] for c in s["category_totals"]] == ["Health"]


async def _seed_nine() -> None:
    db = get_database()
    for i, name in enumerate("ABCDEFGHI"):
        c = await category_service.create_category(db, f"Cat{name}")
        await _paid(c.key, float(900 - i * 100))


async def test_monthly_page_footnote_lists_folded(client, fixed_today):  # noqa: F811
    await _seed_nine()
    r = await client.get("/reports/monthly")
    assert "Other includes" in r.text
    note = re.search(r"Other includes[^<]*", r.text)
    assert note and "CatH" in note.group(0) and "CatI" in note.group(0)
    assert "CatA" not in note.group(0)
    data = (await client.get("/api/v1/reports/monthly")).json()
    assert data["folded"] == ["CatH", "CatI"]
    assert len(data["category_meta"]) == 8


async def test_monthly_page_no_footnote_without_fold(client, fixed_today):  # noqa: F811
    await _paid("medical", 60.0)
    r = await client.get("/reports/monthly")
    assert "Other includes" not in r.text


async def test_by_bill_filter_dynamic(client, fixed_today):  # noqa: F811
    await _paid("medical", 60.0)
    await _paid("credit_card", 25.0)
    r = await client.get("/reports/bills?category=medical")
    assert r.status_code == 200
    assert (
        "B medical" in r.text
        and "B credit_card" not in r.text.split("<select")[1].split("</select>")[1]
    )
    assert "Credit Card</option>" in r.text
    r = await client.get("/reports/bills?category=nope")  # web: unknown means All
    assert r.status_code == 200 and "B medical" in r.text and "B credit_card" in r.text
    assert (await client.get("/api/v1/reports/bills?category=nope")).status_code == 422
    api = (await client.get("/api/v1/reports/bills?category=credit_card")).json()
    assert [b["name"] for b in api] == ["B credit_card"]


async def test_category_json_escaped(client, fixed_today):  # noqa: F811
    db = get_database()
    c = await category_service.create_category(db, "</script><script>x")
    await _paid(c.key, 10.0)
    for url in ("/reports", "/reports/monthly"):
        html = (await client.get(url)).text
        assert "</script><script>x" not in html
        m = re.search(r'id="report-monthly">(.*?)</script>', html, re.S)
        assert m
        meta = json.loads(m.group(1))["category_meta"]
        assert "</script><script>x" in [x["label"] for x in meta]


async def _shared_colour_pair() -> tuple[str, str]:
    db = get_database()
    a = await category_service.create_category(db, "Aaa", color=PALETTE[0])
    b = await category_service.create_category(db, "Bbb", color=PALETTE[0])
    await _paid(a.key, 50.0)
    await _paid(b.key, 30.0)
    return a.key, b.key


async def test_row_colours_match_chart_display_colours(client):
    ka, kb = await _shared_colour_pair()
    m = await report_service.get_monthly_report(get_database(), START, END, T)
    meta = {x.category: x.color for x in m.category_meta}
    rows = {r.category: r.color for r in m.categories}
    assert rows[ka] == meta[ka] == PALETTE[0]
    assert rows[kb] == meta[kb] != PALETTE[0]


async def test_summary_totals_carry_colours(client):
    ka, kb = await _shared_colour_pair()
    db = get_database()
    m = await report_service.get_monthly_report(db, START, END, T)
    s = await report_service.get_summary_report(db, START, END, T)
    meta = {x.label: x.color for x in m.category_meta}
    colours = {c.name: c.color for c in s.category_totals}
    assert colours == {"Aaa": meta["Aaa"], "Bbb": meta["Bbb"]}
    assert colours["Aaa"] != colours["Bbb"]
    api = (await client.get("/api/v1/reports/summary")).json()
    assert all("color" in c for c in api["category_totals"])


async def test_undrawn_category_keeps_stored_colour(client):
    await _seed_nine()  # CatH and CatI fold into Other
    db = get_database()
    s = await report_service.get_summary_report(db, START, END, T)
    stored = await category_service.colors(db)
    by_name = {c.name: c.color for c in s.category_totals}
    h = next(k for k in stored if k.startswith("cath"))
    assert by_name["CatH"] == stored[h]
    m = await report_service.get_monthly_report(db, START, END, T)
    row = next(r for r in m.categories if r.label == "CatH")
    assert row.color == stored[h]


async def test_clash_with_other_gets_distinct_display_colour(client):
    db = get_database()
    c = await category_service.create_category(db, "Greenish", color="#008a17")
    await _paid(c.key, 20.0)
    m = await report_service.get_monthly_report(db, START, END, T)
    meta = {x.category: x.color for x in m.category_meta}
    assert meta["other"] == "#008a17"
    assert meta[c.key] != "#008a17"
    assert next(r for r in m.categories if r.category == c.key).color == meta[c.key]
    s = await report_service.get_summary_report(db, START, END, T)
    assert next(x for x in s.category_totals if x.name == "Greenish").color == meta[c.key]
