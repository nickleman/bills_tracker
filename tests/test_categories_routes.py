import html as html_lib
import json
import re
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from app.database import get_database
from app.models.category import PALETTE

NAMES = [
    "Credit Card", "Education", "Insurance", "Loan", "Medical",
    "Rent", "Subscription", "Taxes", "Utilities", "Other",
]  # fmt: skip


async def _bill(db, category: str) -> None:
    now = datetime.now(UTC)
    await db.bills.insert_one(
        {
            "name": "B", "amount": 10.0, "due_date": now.replace(tzinfo=None) + timedelta(days=2),
            "category": category, "status": "upcoming", "recurring": False, "frequency": None,
            "autopay": False, "autopay_method": None, "notes": None,
            "created_at": now, "updated_at": now, "archived_at": None,
        }
    )  # fmt: skip


def _row(html: str, key: str) -> str:
    m = re.search(rf'<tr data-key="{key}".*?</tr>', html, re.S)
    assert m, key
    return m.group(0)


async def test_page_lists_all_in_order_with_counts_and_swatches(client: AsyncClient):
    db = get_database()
    await _bill(db, "rent")
    await _bill(db, "rent")
    html = (await client.get("/categories")).text
    pos = [html.index(f'name="name" value="{n}"') for n in NAMES]
    assert pos == sorted(pos)
    rent = _row(html, "rent")
    assert re.search(r'data-count="2"', rent)
    assert 'style="background-color: #257de0"' in rent
    assert 'data-count="0"' in _row(html, "taxes")


async def test_delete_only_when_unused(client: AsyncClient):
    await _bill(get_database(), "rent")
    html = (await client.get("/categories")).text
    assert 'action="/categories/rent/delete"' not in html
    assert 'action="/categories/taxes/delete"' in html


async def test_other_row_has_no_merge_or_delete(client: AsyncClient):
    html = (await client.get("/categories")).text
    other = _row(html, "other")
    assert "/merge" not in other and "/delete" not in other
    assert "/categories/other/rename" in other


def _confirm_parts(row: str) -> list[str]:
    attr = re.search(r'onsubmit="([^"]*)"', row)
    assert attr
    call = re.search(r"confirm\((\[.*?\])\[0\]", html_lib.unescape(attr.group(1)))
    assert call
    return json.loads(call.group(1))


async def test_merge_select_excludes_own_and_confirm(client: AsyncClient):
    db = get_database()
    await _bill(db, "rent")
    await _bill(db, "rent")
    await _bill(db, "taxes")
    html = (await client.get("/categories")).text
    rent = _row(html, "rent")
    assert '<option value="rent"' not in rent
    assert '<option value="taxes"' in rent
    before, after = _confirm_parts(rent)
    assert before + "Taxes" + after == "Move 2 bills from Rent to Taxes and delete Rent?"
    before, after = _confirm_parts(_row(html, "taxes"))
    assert before + "Rent" + after == "Move 1 bill from Taxes to Rent and delete Taxes?"
    assert "%s" not in rent


async def test_swatches(client: AsyncClient):
    html = (await client.get("/categories")).text
    rent = _row(html, "rent")
    assert len(re.findall(r'formaction="/categories/rent/color"|name="color"', rent)) >= 8
    for hex_ in PALETTE:
        assert f'value="{hex_}"' in rent
        assert f'aria-label="Set Rent colour to {hex_}"' in rent
    assert rent.count('aria-pressed="true"') == 1
    assert re.search(
        r'aria-pressed="true"[^>]*value="#257de0"|value="#257de0"[^>]*aria-pressed="true"', rent
    )


@pytest.mark.parametrize(
    ("qs", "msg"),
    [
        ("error=invalid", "Names must be 1–40 characters."),
        ("error=invalid&field=color", "Pick one of the palette colours."),
        ("error=duplicate", "A category with that name already exists."),
        ("error=in_use&count=3", "That category is used by 3 bills — merge it instead."),
        ("error=protected", "Other can&#39;t be deleted or merged away."),
        ("error=same", "Pick a different category to merge into."),
        ("error=not_found", "That category no longer exists."),
    ],
)
async def test_error_messages(client: AsyncClient, qs: str, msg: str):
    html = (await client.get(f"/categories?{qs}")).text
    assert msg in html


async def test_unknown_error_code_ignored(client: AsyncClient):
    html = (await client.get("/categories?error=<script>")).text
    assert "<script>" not in html


async def test_hostile_name_escaped(client: AsyncClient):
    await client.post("/categories", data={"name": "<script>x</script>"})
    html = (await client.get("/categories")).text
    assert "<script>x</script>" not in html
    assert "&lt;script&gt;x&lt;/script&gt;" in html


async def test_sidebar_active(client: AsyncClient):
    html = (await client.get("/categories")).text
    cat = re.search(r'<a href="/categories".*?>', html, re.S)
    bills = re.search(r'<a href="/bills".*?>', html, re.S)
    assert cat and bills
    assert " bg-slate-700 text-white" in cat.group(0)
    assert " bg-slate-700 text-white" not in bills.group(0)


async def test_web_create(client: AsyncClient):
    r = await client.post("/categories", data={"name": "Pets"})
    assert r.status_code == 303 and r.headers["location"] == "/categories"
    assert "Pets" in (await client.get("/categories")).text


async def test_web_create_duplicate(client: AsyncClient):
    r = await client.post("/categories", data={"name": " rent "})
    assert r.status_code == 303
    assert r.headers["location"] == "/categories?error=duplicate"


async def test_web_create_invalid(client: AsyncClient):
    r = await client.post("/categories", data={"name": "  "})
    assert r.headers["location"] == "/categories?error=invalid"


async def test_web_rename(client: AsyncClient):
    r = await client.post("/categories/rent/rename", data={"name": "Housing"})
    assert r.status_code == 303 and r.headers["location"] == "/categories"
    assert "Housing" in (await client.get("/categories")).text
    r = await client.post("/categories/rent/rename", data={"name": "Loan"})
    assert r.headers["location"] == "/categories?error=duplicate"


async def test_web_color(client: AsyncClient):
    r = await client.post("/categories/rent/color", data={"color": "#ec4647"})
    assert r.status_code == 303 and r.headers["location"] == "/categories"
    assert 'style="background-color: #ec4647"' in _row(
        (await client.get("/categories")).text, "rent"
    )
    r = await client.post("/categories/rent/color", data={"color": "#000000"})
    assert r.headers["location"] == "/categories?error=invalid&field=color"


async def test_web_merge(client: AsyncClient):
    db = get_database()
    await _bill(db, "rent")
    r = await client.post("/categories/rent/merge", data={"into": "loan"})
    assert r.status_code == 303 and r.headers["location"] == "/categories"
    assert await db.bills.count_documents({"category": "loan"}) == 1
    assert await db.categories.count_documents({"key": "rent"}) == 0
    r = await client.post("/categories/loan/merge", data={"into": "loan"})
    assert r.headers["location"] == "/categories?error=same"


async def test_web_delete(client: AsyncClient):
    r = await client.post("/categories/taxes/delete")
    assert r.status_code == 303 and r.headers["location"] == "/categories"
    assert "Taxes" not in (await client.get("/categories")).text
    await _bill(get_database(), "rent")
    r = await client.post("/categories/rent/delete")
    assert r.headers["location"] == "/categories?error=in_use&count=1"
    r = await client.post("/categories/other/delete")
    assert r.headers["location"] == "/categories?error=protected"


# --- API ---


async def test_api_list(client: AsyncClient):
    await _bill(get_database(), "rent")
    r = await client.get("/api/v1/categories")
    assert r.status_code == 200
    data = r.json()
    assert [c["name"] for c in data] == NAMES
    assert set(data[0]) == {"key", "name", "color", "bill_count"}
    assert {c["key"]: c["bill_count"] for c in data}["rent"] == 1


async def test_api_create(client: AsyncClient):
    r = await client.post("/api/v1/categories", json={"name": "Pets"})
    assert r.status_code == 201
    assert r.json()["key"] == "pets" and r.json()["bill_count"] == 0
    assert (await client.post("/api/v1/categories", json={"name": "pets"})).status_code == 409
    assert (await client.post("/api/v1/categories", json={"name": ""})).status_code == 422
    assert (
        await client.post("/api/v1/categories", json={"name": "X", "color": "#123456"})
    ).status_code == 422


async def test_api_patch(client: AsyncClient):
    r = await client.patch("/api/v1/categories/rent", json={"name": "Housing", "color": "#ec4647"})
    assert r.status_code == 200 and r.json()["name"] == "Housing"
    assert (await client.patch("/api/v1/categories/nope", json={"name": "A"})).status_code == 404
    assert (await client.patch("/api/v1/categories/rent", json={"name": "Loan"})).status_code == 409
    assert (await client.patch("/api/v1/categories/rent", json={"color": "#1"})).status_code == 422


async def test_api_merge(client: AsyncClient):
    await _bill(get_database(), "rent")
    r = await client.post("/api/v1/categories/rent/merge", json={"into": "loan"})
    assert r.status_code == 200 and r.json() == {"moved": 1}
    assert (
        await client.post("/api/v1/categories/rent/merge", json={"into": "loan"})
    ).status_code == 404
    assert (
        await client.post("/api/v1/categories/loan/merge", json={"into": "loan"})
    ).status_code == 422
    assert (
        await client.post("/api/v1/categories/other/merge", json={"into": "loan"})
    ).status_code == 422
    assert (
        await client.post("/api/v1/categories/loan/merge", json={"into": "zzz"})
    ).status_code == 404


async def test_api_delete(client: AsyncClient):
    await _bill(get_database(), "rent")
    assert (await client.delete("/api/v1/categories/taxes")).status_code == 204
    assert (await client.delete("/api/v1/categories/taxes")).status_code == 404
    assert (await client.delete("/api/v1/categories/rent")).status_code == 409
    assert (await client.delete("/api/v1/categories/other")).status_code == 422


@pytest.mark.parametrize("count", ["abc", "-5", ""])
async def test_bad_count_still_renders(client: AsyncClient, count: str):
    r = await client.get(f"/categories?error=in_use&count={count}")
    assert r.status_code == 200
    assert "That category is in use — merge it instead." in r.text
    assert "-5 bill" not in r.text
