import json
import re

from app.database import get_database
from app.views import query_with
from tests.report_fixtures import fixed_today, seed_monthly  # noqa: F401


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
