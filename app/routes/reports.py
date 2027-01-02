from datetime import date
from typing import Any

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from pymongo.asynchronous.database import AsyncDatabase

from app.database import get_database
from app.models.report import (
    BillDetail,
    BillRow,
    BillSort,
    MonthlyReport,
    SummaryReport,
)
from app.services import category_service, report_service
from app.services.card_offsets import CREDIT_CARD_KEY
from app.services.report_service import RangeKey, ReportRange
from app.views import query_with, templates


def get_today() -> date:
    return date.today()


web_router = APIRouter(tags=["reports-web"], include_in_schema=False)

_ONE_YEAR = 365 * 24 * 60 * 60
RANGE_LABELS: dict[str, str] = {
    "6m": "6 mo",
    "12m": "12 mo",
    "24m": "24 mo",
    "all": "All",
    "custom": "Custom",
}
_RANGE_PHRASES: dict[str, str] = {
    "6m": "Last 6 months",
    "12m": "Last 12 months",
    "24m": "Last 24 months",
    "all": "All time",
}


async def page_range(
    range: RangeKey | None = Query(None),
    from_: str | None = Query(None, alias="from"),
    to: str | None = Query(None),
    reports_range: str | None = Cookie(None),
    today: date = Depends(get_today),
) -> ReportRange:
    """Resolve the page range: query, else a valid cookie, else 12m."""
    if range is not None:
        try:
            return report_service.make_range(range, from_, to, today)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return report_service.parse_cookie(reports_range, today) or ReportRange("12m")


def remember_range(request: Request, response: Response, rng: ReportRange) -> None:
    """Persist the range in a cookie, but only when it was chosen via the query string."""
    if "range" in request.query_params:
        response.set_cookie("reports_range", rng.cookie_value(), max_age=_ONE_YEAR, samesite="lax")


def range_phrase(rng: ReportRange) -> str:
    if rng.key == "custom" and rng.start_month and rng.end_month:
        start, end = f"{rng.start_month:%b %Y}", f"{rng.end_month:%b %Y}"
        return start if start == end else f"{start} \u2013 {end}"
    return _RANGE_PHRASES[rng.key]


async def credit_card_name(db: AsyncDatabase) -> str | None:
    """Current name of the Credit Card category, which can be renamed."""
    return (await category_service.category_names(db)).get(CREDIT_CARD_KEY)


async def range_context(
    db: AsyncDatabase, rng: ReportRange, today: date, action: str
) -> dict[str, Any]:
    """Template context shared by every page with the range pills."""
    options = await report_service.month_options(db, today)
    if rng.start_month and rng.start_month < options[0]:
        options = report_service.month_starts(rng.start_month, options[-1])
    values = [f"{m:%Y-%m}" for m in options]
    if rng.start_month and rng.end_month:
        sel_from, sel_to = f"{rng.start_month:%Y-%m}", f"{rng.end_month:%Y-%m}"
    else:
        sel_from, sel_to = values[max(len(values) - 6, 0)], values[-1]
    return {
        "range": rng,
        "range_key": rng.key,
        "range_labels": RANGE_LABELS,
        "range_phrase": range_phrase(rng),
        "range_action": action,
        "month_options": [(v, f"{m:%b %Y}") for v, m in zip(values, options, strict=True)],
        "custom_from": sel_from,
        "custom_to": sel_to,
    }


@web_router.get("/reports", response_class=HTMLResponse)
async def overview(
    request: Request,
    rng: ReportRange = Depends(page_range),
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
) -> Response:
    start, end = await report_service.get_range(db, rng, today)
    summary = await report_service.get_summary_report(db, start, end, today)
    monthly = await report_service.get_monthly_report(db, start, end, today)
    resp = templates.TemplateResponse(
        request,
        "reports/overview.html",
        {
            "summary": summary.model_dump(mode="json"),
            "monthly": monthly.model_dump(mode="json"),
            "has_payments": summary.has_payments,
            "paid_this_month": summary.paid_this_month,
            "paid_this_month_count": summary.paid_this_month_count,
            "last_month": summary.last_month,
            "projected_next_month": summary.projected_next_month,
            "monthly_average": summary.monthly_average,
            "credit_card_name": await credit_card_name(db),
            **await range_context(db, rng, today, "/reports"),
            "active_tab": "overview",
        },
    )
    remember_range(request, resp, rng)
    return resp


@web_router.get("/reports/monthly", response_class=HTMLResponse)
async def monthly_page(
    request: Request,
    rng: ReportRange = Depends(page_range),
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
) -> Response:
    start, end = await report_service.get_range(db, rng, today)
    monthly = await report_service.get_monthly_report(db, start, end, today)
    resp = templates.TemplateResponse(
        request,
        "reports/monthly.html",
        {
            "monthly": monthly.model_dump(mode="json"),
            "credit_card_name": await credit_card_name(db),
            **await range_context(db, rng, today, "/reports/monthly"),
            "active_tab": "monthly",
        },
    )
    remember_range(request, resp, rng)
    return resp


def clean_q(q: str | None) -> str | None:
    """Trim the search text; blank means no search."""
    return (q or "").strip() or None


async def parse_category(
    db: AsyncDatabase, category: str | None, strict: bool = True
) -> str | None:
    """Query value to category: empty means All.

    Unknown keys are a 422 when strict (API); otherwise they mean All, so a
    bookmarked web URL for a since-deleted category still renders.
    """
    if not category:
        return None
    if await category_service.get_category(db, category) is None:
        if strict:
            raise HTTPException(status_code=422, detail="Invalid category")
        return None
    return category


async def _list_context(
    request: Request,
    db: AsyncDatabase,
    today: date,
    q: str | None,
    category: str | None,
    sort: BillSort,
    archived: bool,
    bill: str | None,
    rng: ReportRange,
) -> dict[str, Any]:
    category_key = await parse_category(db, category, strict=False)
    rows = await report_service.get_bill_rows(
        db,
        today,
        q=clean_q(q),
        category=category_key,
        sort=sort,
        include_archived=archived,
    )
    return {
        "category": category_key or "",
        "rows": rows,
        "active_count": sum(1 for r in rows if not r.archived),
        "selected_id": bill,
        "params": request.query_params,
        **await range_context(db, rng, today, "/reports/bills"),
    }


@web_router.get("/reports/bills", response_class=HTMLResponse)
async def bills_page(
    request: Request,
    bill: str | None = None,
    q: str | None = None,
    category: str | None = None,
    sort: BillSort = "name",
    archived: bool = False,
    rng: ReportRange = Depends(page_range),
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
) -> Response:
    ctx = await _list_context(request, db, today, q, category, sort, archived, bill, rng)
    bill_id = bill or await report_service.default_bill_id(db)
    detail: BillDetail | None = None
    if bill_id is not None:
        start, end = await report_service.get_range(db, rng, today)
        detail = await report_service.get_bill_detail(db, bill_id, start, end, today)
        if detail is None:
            raise HTTPException(status_code=404, detail="Bill not found")
    ctx.update(
        {
            "selected_id": bill_id,
            "detail": detail,
            "detail_json": detail.model_dump(mode="json") if detail else None,
            "active_tab": "bills",
            "categories": [(c.key, c.name) for c in await category_service.list_categories(db)],
            "q": clean_q(q) or "",
            "sort": sort,
            "archived": archived,
            "oob": False,
        }
    )
    resp = templates.TemplateResponse(request, "reports/bills.html", ctx)
    remember_range(request, resp, rng)
    return resp


@web_router.get("/reports/bills/list", response_class=HTMLResponse)
async def bills_list(
    request: Request,
    bill: str | None = None,
    q: str | None = None,
    category: str | None = None,
    sort: BillSort = "name",
    archived: bool = False,
    rng: ReportRange = Depends(page_range),
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
) -> Response:
    ctx = await _list_context(request, db, today, q, category, sort, archived, bill, rng)
    ctx["oob"] = True
    resp = templates.TemplateResponse(request, "reports/_bill_list.html", ctx)
    pushed = {k: v for k, v in request.query_params.items() if v != ""}
    if not ctx["category"]:
        pushed.pop("category", None)
    resp.headers["HX-Push-Url"] = "/reports/bills" + query_with(pushed)
    return resp


api_router = APIRouter(prefix="/reports", tags=["reports-api"])


async def api_range(
    range: RangeKey = Query("12m"),
    from_: str | None = Query(None, alias="from"),
    to: str | None = Query(None),
    today: date = Depends(get_today),
) -> ReportRange:
    try:
        return report_service.make_range(range, from_, to, today)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@api_router.get("/summary", response_model=SummaryReport)
async def api_summary(
    rng: ReportRange = Depends(api_range),
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
) -> SummaryReport:
    start, end = await report_service.get_range(db, rng, today)
    return await report_service.get_summary_report(db, start, end, today)


@api_router.get("/monthly", response_model=MonthlyReport)
async def api_monthly(
    rng: ReportRange = Depends(api_range),
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
) -> MonthlyReport:
    start, end = await report_service.get_range(db, rng, today)
    return await report_service.get_monthly_report(db, start, end, today)


@api_router.get("/bills", response_model=list[BillRow])
async def api_bills(
    q: str | None = None,
    category: str | None = None,
    sort: BillSort = "name",
    archived: bool = False,
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
) -> list[BillRow]:
    return await report_service.get_bill_rows(
        db,
        today,
        q=clean_q(q),
        category=await parse_category(db, category),
        sort=sort,
        include_archived=archived,
    )


@api_router.get("/bills/{bill_id}", response_model=BillDetail)
async def api_bill_detail(
    bill_id: str,
    rng: ReportRange = Depends(api_range),
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
) -> BillDetail:
    start, end = await report_service.get_range(db, rng, today)
    detail = await report_service.get_bill_detail(db, bill_id, start, end, today)
    if detail is None:
        raise HTTPException(status_code=404, detail="Bill not found")
    return detail
