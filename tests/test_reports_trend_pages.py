from app.database import get_database
from tests.report_fixtures import fixed_today, seed_monthly  # noqa: F401


async def test_overview_has_total_trend_control(client, fixed_today):  # noqa: F811
    await seed_monthly(get_database())
    html = (await client.get("/reports")).text
    assert html.count("data-trend-control") == 1
    assert 'data-chart-id="chart-monthly-total"' in html
    for needle in (
        'data-trend-mode="off"',
        'data-trend-mode="straight"',
        'data-trend-mode="rolling"',
        ">3-mo avg<",
        'aria-label="Trend line"',
        'data-trend-label="chart-monthly-total"',
    ):
        assert needle in html
    assert "Trend line (later)" not in html
    assert html.index("/static/js/trend.js") < html.index("/static/js/reports.js")


async def test_monthly_has_both_trend_controls(client, fixed_today):  # noqa: F811
    await seed_monthly(get_database())
    html = (await client.get("/reports/monthly")).text
    assert html.count("data-trend-control") == 2
    assert 'data-trend-label="chart-monthly-category"' in html


async def test_no_trend_controls_without_payments(client, fixed_today):  # noqa: F811
    for url in ("/reports", "/reports/monthly"):
        html = (await client.get(url)).text
        assert "data-trend-control" not in html, url


async def test_trend_js_served(client):
    r = await client.get("/static/js/trend.js")
    assert r.status_code == 200
    assert "reportTrend" in r.text
