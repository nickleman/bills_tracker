import json
import re
from urllib.parse import parse_qs, urlsplit

from app.database import get_database
from app.views import query_with
from tests.report_fixtures import fixed_today, seed_bills, seed_monthly  # noqa: F401


def _embedded(html: str, el_id: str) -> dict:
    m = re.search(rf'<script type="application/json" id="{el_id}">(.*?)</script>', html, re.S)
    assert m, el_id
    return json.loads(m.group(1))


def test_query_with() -> None:
    assert query_with({"range": "6m", "bill": "x"}, range="12m") == "?range=12m&bill=x"
    assert query_with({"bill": "x"}, bill=None) == ""
    assert query_with({}, range="6m") == "?range=6m"


async def test_overview_renders(client, fixed_today):  # noqa: F811
    await seed_monthly(get_database())
    r = await client.get("/reports")
    assert r.status_code == 200
    html = r.text
    for needle in (
        "Reports",
        'id="report-summary"',
        'id="report-monthly"',
        'data-chart="monthly-total"',
        "Trend line (later)",
        "chart.umd.min.js",
        'href="/reports"',
        "Last 12 weeks",
    ):
        assert needle in html
    assert _embedded(html, "report-summary")["paid_this_month"] == 1500
    assert "reports_range" not in r.headers.get("set-cookie", "")


async def test_range_cookie_set_and_pill_active(client, fixed_today):  # noqa: F811
    r = await client.get("/reports?range=6m")
    assert "reports_range=6m" in r.headers["set-cookie"]
    assert re.search(r'href="\?range=6m"[^>]*aria-current="true"', r.text)
    assert r.text.count('aria-current="true"') == 1


async def test_cookie_range_used(client, fixed_today):  # noqa: F811
    r = await client.get("/reports", cookies={"reports_range": "24m"})
    assert len(_embedded(r.text, "report-monthly")["months"]) == 27
    r = await client.get("/reports", cookies={"reports_range": "bogus"})
    assert r.status_code == 200
    assert len(_embedded(r.text, "report-monthly")["months"]) == 15


async def test_invalid_range_422(client, fixed_today):  # noqa: F811
    assert (await client.get("/reports?range=3y")).status_code == 422


async def test_empty_db(client, fixed_today):  # noqa: F811
    r = await client.get("/reports")
    assert r.status_code == 200
    assert "No payments in this period." in r.text
    assert 'data-chart="monthly-total"' in r.text
    assert 'data-chart="weekly"' not in r.text


async def test_canvases_accessible(client, fixed_today):  # noqa: F811
    await seed_monthly(get_database())
    r = await client.get("/reports")
    canvases = re.findall(r"<canvas[^>]*>", r.text)
    assert len(canvases) == 4
    for c in canvases:
        assert 'role="img"' in c and "aria-label=" in c


async def test_tab_links_carry_range(client, fixed_today):  # noqa: F811
    r = await client.get("/reports?range=6m")
    assert 'href="/reports/monthly?range=6m"' in r.text
    assert 'href="/reports/bills?range=6m"' in r.text


async def test_monthly_page_renders(client, fixed_today):  # noqa: F811
    await seed_monthly(get_database())
    r = await client.get("/reports/monthly?range=6m")
    assert r.status_code == 200
    html = r.text
    assert 'data-chart="monthly-total"' in html
    assert 'data-chart="monthly-category"' in html
    chips = re.findall(r'<input[^>]*data-toggle-dataset="(\w+)"[^>]*>', html)
    assert chips == ["rent", "loan", "utilities", "insurance", "subscription", "other"]
    labels = re.findall(r'data-toggle-dataset="\w+"[^>]*>\s*<span[^>]*></span>\s*(\w+)', html)
    assert labels == ["Rent", "Loan", "Utilities", "Insurance", "Subscription", "Other"]
    row = re.search(r"<tr[^>]*>(?:(?!</tr>).)*Utilities(?:(?!</tr>).)*</tr>", html, re.S)
    assert row and "$330.00" in row.group(0) and "$66.00" in row.group(0)
    assert re.search(r'href="/reports/monthly"[^>]*aria-current="page"', html) or re.search(
        r'aria-current="page"[^>]*>\s*Monthly spend', html
    )
    assert 'href="/reports/monthly?range=12m"' in html or 'href="?range=12m"' in html
    assert _embedded(html, "report-monthly")["category_meta"][5]["category"] == "other"
    for c in re.findall(r"<canvas[^>]*>", html):
        assert 'role="img"' in c and "aria-label=" in c
    assert "reports_range=6m" in r.headers["set-cookie"]


async def test_monthly_page_empty(client, fixed_today):  # noqa: F811
    r = await client.get("/reports/monthly")
    assert r.status_code == 200
    assert "No payments in this period." in r.text
    assert 'data-chart="monthly-total"' in r.text
    assert 'data-chart="monthly-category"' not in r.text
    assert "No category spending to show." in r.text


async def test_monthly_page_invalid_range(client, fixed_today):  # noqa: F811
    assert (await client.get("/reports/monthly?range=3y")).status_code == 422


def _row_region(html: str, name: str) -> str:
    m = re.search(
        rf'<a [^>]*href="[^"]*"[^>]*data-bill-row[^>]*>(?:(?!</a>).)*?{re.escape(name)}.*?</a>',
        html,
        re.S,
    )
    assert m, name
    return m.group(0)


async def test_bills_page_default_bill(client, fixed_today):  # noqa: F811
    await seed_bills(get_database())
    r = await client.get("/reports/bills")
    assert r.status_code == 200
    html = r.text
    assert _embedded(html, "report-bill")["row"]["name"] == "Netflix"
    assert "3 active" in html
    assert 'data-chart="bill-line"' in html
    for name in ("Electric", "Netflix", "Zoo Insurance"):
        assert name in html
    assert "Old Gym" not in html
    assert 'aria-current="true"' in _row_region(html, "Netflix")
    assert html.count("data-bill-row") == 3
    assert (
        re.findall(r"<a [^>]*data-bill-row[^>]*>", html).count(
            re.search(r'<a [^>]*aria-current="true"[^>]*data-bill-row[^>]*>', html).group(0)
        )
        == 1
    )


async def test_bills_page_detail_and_rows(client, fixed_today):  # noqa: F811
    ids = await seed_bills(get_database())
    r = await client.get(f"/reports/bills?bill={ids['Electric']}&range=24m")
    assert r.status_code == 200
    html = r.text
    for needle in (
        "$115.00",
        "$130.00",
        "$100.00",
        "Card",
        "Utilities",
        "Utilities · Monthly · autopay (Card)",
    ):
        assert needle in html
    assert "+30% vs last yr" in _row_region(html, "Electric")
    assert "—" in _row_region(html, "Zoo Insurance")
    assert 'aria-current="true"' in _row_region(html, "Electric")
    assert f"bill={ids['Netflix']}" in _row_region(html, "Netflix")
    assert "range=24m" in _row_region(html, "Netflix")


async def test_bills_page_archived_bill_and_no_payments(client, fixed_today):  # noqa: F811
    ids = await seed_bills(get_database())
    assert (await client.get(f"/reports/bills?bill={ids['Old Gym']}")).status_code == 200
    r = await client.get(f"/reports/bills?bill={ids['Zoo Insurance']}")
    assert "No payments in this period." in r.text
    assert 'data-chart="bill-line"' not in r.text


async def test_bills_page_unknown_bill_404(client, fixed_today):  # noqa: F811
    await seed_bills(get_database())
    assert (await client.get("/reports/bills?bill=nope")).status_code == 404
    assert (await client.get("/reports/bills?bill=" + "a" * 24)).status_code == 404


async def test_bills_page_empty(client, fixed_today):  # noqa: F811
    r = await client.get("/reports/bills")
    assert r.status_code == 200
    assert "No bills yet." in r.text


async def test_bills_list_partial(client, fixed_today):  # noqa: F811
    await seed_bills(get_database())
    r = await client.get("/reports/bills/list?q=net&sort=recent&range=6m")
    assert r.status_code == 200
    assert "<html" not in r.text
    assert "Netflix" in r.text
    assert "Electric" not in r.text
    push = urlsplit(r.headers["hx-push-url"])
    assert push.path == "/reports/bills"
    assert parse_qs(push.query) == {"q": ["net"], "sort": ["recent"], "range": ["6m"]}


async def test_bills_list_filters(client, fixed_today):  # noqa: F811
    await seed_bills(get_database())
    r = await client.get("/reports/bills/list?archived=true")
    assert "Old Gym" in r.text
    assert "3 active" in r.text
    r = await client.get("/reports/bills/list?category=")
    for name in ("Electric", "Netflix", "Zoo Insurance"):
        assert name in r.text
    r = await client.get("/reports/bills/list?category=insurance")
    assert "Zoo Insurance" in r.text and "Netflix" not in r.text
    assert (await client.get("/reports/bills/list?category=bogus")).status_code == 422
    assert (await client.get("/reports/bills/list?sort=bogus")).status_code == 422
    assert (await client.get("/reports/bills/list?bill=nope")).status_code == 200
    r = await client.get("/reports/bills/list")
    assert r.headers["hx-push-url"] == "/reports/bills"


async def test_sidebar_only_reports_active(client, fixed_today):  # noqa: F811
    await seed_bills(get_database())
    html = (await client.get("/reports/bills")).text
    active = re.findall(
        r'<a href="(/[a-z]*)"[^>]*?class="[^"]*?bg-slate-700 text-white', html, re.S
    )
    assert active == ["/reports"]


async def test_hostile_query_escaped(client, fixed_today):  # noqa: F811
    await seed_bills(get_database())
    evil = "%3Cscript%3Ex%3C/script%3E"
    page = await client.get(f"/reports/bills?q={evil}")
    assert "<script>x</script>" not in page.text
    assert "&lt;script&gt;x&lt;/script&gt;" in page.text
    part = await client.get(f"/reports/bills/list?q={evil}")
    assert "<script>x</script>" not in part.text
