import json
import re
from datetime import datetime

from app.database import get_database
from tests.report_fixtures import fixed_today, make_bill, make_payment, seed_monthly  # noqa: F401

CUSTOM = "/reports?range=custom&from=2025-01&to=2025-12"


def _embedded(html: str, el_id: str) -> dict:
    m = re.search(rf'<script type="application/json" id="{el_id}">(.*?)</script>', html, re.S)
    assert m, el_id
    return json.loads(m.group(1))


def _custom_pill_active(html: str) -> bool:
    return bool(re.search(r'<summary[^>]*aria-current="true"[^>]*>\s*Custom', html))


async def test_custom_pill_and_form_rendered(client, fixed_today):  # noqa: F811
    r = await client.get("/reports")
    assert r.status_code == 200
    assert "Custom" in r.text
    assert '<select name="from"' in r.text
    assert '<select name="to"' in r.text
    assert re.search(r'<form[^>]*action="/reports"', r.text)
    assert re.findall(r"<option[^>]*>\s*(\w{3} \d{4})\s*</option>", r.text) == ["Dec 2026"] * 2
    assert not _custom_pill_active(r.text)


async def test_custom_range_overview(client, fixed_today):  # noqa: F811
    await make_payment(get_database(), await make_bill(get_database()), datetime(2025, 1, 5), 10)
    r = await client.get(CUSTOM)
    assert r.status_code == 200
    assert _custom_pill_active(r.text)
    assert "Jan 2025 – Dec 2025" in r.text
    assert 'value="2025-01" selected' in r.text
    assert 'value="2025-12" selected' in r.text
    assert "reports_range=custom:2025-01:2025-12" in r.headers["set-cookie"]


async def test_custom_single_month_phrase(client, fixed_today):  # noqa: F811
    r = await client.get("/reports?range=custom&from=2025-03&to=2025-03")
    assert r.status_code == 200
    assert "Mar 2025" in r.text
    assert "Mar 2025 –" not in r.text


async def test_custom_swapped_and_clamped(client, fixed_today):  # noqa: F811
    r = await client.get("/reports?range=custom&from=2025-12&to=2025-01")
    assert "Jan 2025 – Dec 2025" in r.text
    r = await client.get("/reports?range=custom&from=2026-06&to=2027-03")
    assert "Jun 2026 – Dec 2026" in r.text


async def test_custom_invalid_422(client, fixed_today):  # noqa: F811
    assert (await client.get("/reports?range=custom&from=2025-01")).status_code == 422
    r = await client.get("/reports/monthly?range=custom&from=x&to=2025-01")
    assert r.status_code == 422


async def test_custom_cookie_used(client, fixed_today):  # noqa: F811
    client.cookies.set("reports_range", "custom:2025-01:2025-03")
    r = await client.get("/reports/monthly")
    assert r.status_code == 200
    assert _custom_pill_active(r.text)
    assert _embedded(r.text, "report-monthly")["months"][-1]["label"] == "Mar 2025"
    assert "set-cookie" not in r.headers
    client.cookies.set("reports_range", "custom:nope")
    r = await client.get("/reports")
    assert re.search(r'href="\?range=12m"[^>]*aria-current="true"', r.text)


async def test_preset_pill_drops_custom_params(client, fixed_today):  # noqa: F811
    r = await client.get(CUSTOM)
    m = re.search(r'<a href="([^"]*)"[^>]*>6 mo</a>', r.text)
    assert m
    assert "range=6m" in m.group(1)
    assert "from=" not in m.group(1)


async def test_tab_links_carry_custom(client, fixed_today):  # noqa: F811
    r = await client.get(CUSTOM)
    hrefs = re.findall(
        r'<a href="(/reports[^"]*)"[^>]*>(?:Overview|Monthly spend|By bill)</a>', r.text
    )
    assert len(hrefs) == 3
    for h in hrefs:
        assert "range=custom" in h and "from=2025-01" in h and "to=2025-12" in h


async def test_custom_form_preserves_bill_params(client, fixed_today):  # noqa: F811
    bid = await make_bill(get_database())
    r = await client.get(f"/reports/bills?bill={bid}&q=foo&range=custom&from=2025-01&to=2025-02")
    assert r.status_code == 200
    form = re.search(r'<form[^>]*action="/reports/bills"[^>]*>(.*?)</form>', r.text, re.S)
    assert form
    assert f'name="bill" value="{bid}"' in form.group(1)
    assert 'name="q" value="foo"' in form.group(1)
    assert 'name="range" value="custom"' in form.group(1)
    bf = re.search(r'<form id="bill-filter".*?</form>', r.text, re.S)
    assert bf
    assert 'name="from" value="2025-01"' in bf.group(0)
    assert 'name="to" value="2025-02"' in bf.group(0)


async def test_bills_list_keeps_custom_range(client, fixed_today):  # noqa: F811
    await make_bill(get_database())
    r = await client.get("/reports/bills/list?range=custom&from=2025-01&to=2025-02&q=")
    assert r.status_code == 200
    push = r.headers["HX-Push-Url"]
    assert "range=custom" in push and "from=2025-01" in push and "to=2025-02" in push
    assert _custom_pill_active(r.text)
    assert 'hx-swap-oob="true"' in r.text
    assert re.search(r'<form[^>]*action="/reports/bills"', r.text)


async def test_custom_options_extend_to_applied_from(client, fixed_today):  # noqa: F811
    db = get_database()
    await make_payment(db, await make_bill(db), datetime(2026, 6, 5), 10)
    r = await client.get("/reports?range=custom&from=2025-01&to=2025-03")
    assert 'value="2025-01" selected' in r.text
    assert 'value="2025-03" selected' in r.text
    labels = re.findall(r"<option[^>]*>\s*(\w{3} \d{4})\s*</option>", r.text)
    assert labels[0] == "Jan 2025"
    assert labels[len(labels) // 2 - 1] == "Dec 2026"


async def test_custom_form_closed_by_default(client, fixed_today):  # noqa: F811
    r = await client.get(CUSTOM)
    assert re.search(r"<details[^>]*>", r.text)
    assert not re.search(r"<details[^>]*\bopen\b", r.text)


async def test_custom_from_floored_at_2000(client, fixed_today):  # noqa: F811
    r = await client.get("/reports?range=custom&from=0001-01&to=2025-03")
    assert r.status_code == 200
    assert re.findall(r"<option[^>]*>\s*(\w{3} \d{4})\s*</option>", r.text)[0] == "Jan 2000"


async def test_monthly_average_tile_has_range_cue(client, fixed_today):  # noqa: F811
    r = await client.get(CUSTOM)
    assert "per month, complete months · Jan 2025 – Dec 2025" in r.text
    r = await client.get("/reports?range=6m")
    assert "per month, complete months · last 6 months" in r.text


async def test_custom_cookie_floored_at_2000(client, fixed_today):  # noqa: F811
    client.cookies.set("reports_range", "custom:0001-01:1999-06")
    r = await client.get("/reports/monthly")
    assert r.status_code == 200
    assert len(_embedded(r.text, "report-monthly")["months"]) == 1
    assert 'value="2000-01" selected' in r.text


async def test_custom_popover_hook(client, fixed_today):  # noqa: F811
    r = await client.get("/reports")
    assert '<details class="sm:relative" data-popover>' in r.text
    js = await client.get("/static/js/main.js")
    assert "details[data-popover][open]" in js.text
