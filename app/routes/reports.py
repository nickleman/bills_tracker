from datetime import date
from typing import Any, cast, get_args

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from pymongo.asynchronous.database import AsyncDatabase

from app.database import get_database
from app.models.bill import BillCategory
from app.models.report import (
    CATEGORY_COLORS,
    CATEGORY_ORDER,
    BillDetail,
    BillRow,
    BillSort,
    MonthlyReport,
    SummaryReport,
    category_label,
)
from app.services import report_service
from app.services.report_service import RangeKey
from app.views import query_with, templates


def get_today() -> date:
    return date.today()


web_router = APIRouter(tags=["reports-web"])

_ONE_YEAR = 365 * 24 * 60 * 60
_RANGE_KEYS: tuple[str, ...] = get_args(RangeKey)
RANGE_LABELS: dict[str, str] = {"6m": "6 mo", "12m": "12 mo", "24m": "24 mo", "all": "All"}
_RANGE_PHRASES: dict[str, str] = {
    "6m": "Last 6 months",
    "12m": "Last 12 months",
    "24m": "Last 24 months",
    "all": "All time",
}


async def page_range(
    range: RangeKey | None = Query(None),
    reports_range: str | None = Cookie(None),
) -> RangeKey:
    """Resolve the page range: query value, else a valid cookie, else 12m."""
    if range is not None:
        return range
    if reports_range in _RANGE_KEYS:
        return cast(RangeKey, reports_range)
    return "12m"


def remember_range(request: Request, response: Response, range_key: RangeKey) -> None:
    """Persist the range in a cookie, but only when it was chosen via the query string."""
    if "range" in request.query_params:
        response.set_cookie("reports_range", range_key, max_age=_ONE_YEAR, samesite="lax")


def monthly_payload(monthly: MonthlyReport) -> dict[str, Any]:
    """Embedded JSON for the charts: the report plus all six categories in fixed order."""
    data = monthly.model_dump(mode="json")
    data["category_meta"] = [
        {"category": c.value, "label": category_label(c), "color": CATEGORY_COLORS[c]}
        for c in CATEGORY_ORDER
    ]
    return data


@web_router.get("/reports", response_class=HTMLResponse)
async def overview(
    request: Request,
    range_key: RangeKey = Depends(page_range),
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
) -> Response:
    start, end = await report_service.get_range(db, range_key, today)
    summary = await report_service.get_summary_report(db, start, end, today)
    monthly = await report_service.get_monthly_report(db, start, end, today)
    resp = templates.TemplateResponse(
        request,
        "reports/overview.html",
        {
            "summary": summary.model_dump(mode="json"),
            "monthly": monthly_payload(monthly),
            "has_payments": summary.has_payments,
            "paid_this_month": summary.paid_this_month,
            "paid_this_month_count": summary.paid_this_month_count,
            "last_month": summary.last_month,
            "projected_next_month": summary.projected_next_month,
            "monthly_average": summary.monthly_average,
            "range_key": range_key,
            "range_labels": RANGE_LABELS,
            "range_phrase": _RANGE_PHRASES[range_key],
            "active_tab": "overview",
        },
    )
    remember_range(request, resp, range_key)
    return resp


@web_router.get("/reports/monthly", response_class=HTMLResponse)
async def monthly_page(
    request: Request,
    range_key: RangeKey = Depends(page_range),
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
) -> Response:
    start, end = await report_service.get_range(db, range_key, today)
    monthly = await report_service.get_monthly_report(db, start, end, today)
    resp = templates.TemplateResponse(
        request,
        "reports/monthly.html",
        {
            "monthly": monthly_payload(monthly),
            "range_key": range_key,
            "range_labels": RANGE_LABELS,
            "active_tab": "monthly",
        },
    )
    remember_range(request, resp, range_key)
    return resp


def clean_q(q: str | None) -> str | None:
    """Trim the search text; blank means no search."""
    return (q or "").strip() or None


def parse_category(category: str | None) -> BillCategory | None:
    """Query value to category: empty means All; anything unknown is a 422."""
    if not category:
        return None
    try:
        return BillCategory(category)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid category") from None


async def _list_context(
    request: Request,
    db: AsyncDatabase,
    today: date,
    q: str | None,
    category: str | None,
    sort: BillSort,
    archived: bool,
    bill: str | None,
    range_key: RangeKey,
) -> dict[str, Any]:
    rows = await report_service.get_bill_rows(
        db,
        today,
        q=clean_q(q),
        category=parse_category(category),
        sort=sort,
        include_archived=archived,
    )
    return {
        "rows": rows,
        "active_count": sum(1 for r in rows if not r.archived),
        "selected_id": bill,
        "params": request.query_params,
        "range_key": range_key,
        "range_labels": RANGE_LABELS,
    }


@web_router.get("/reports/bills", response_class=HTMLResponse)
async def bills_page(
    request: Request,
    bill: str | None = None,
    q: str | None = None,
    category: str | None = None,
    sort: BillSort = "name",
    archived: bool = False,
    range_key: RangeKey = Depends(page_range),
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
) -> Response:
    ctx = await _list_context(request, db, today, q, category, sort, archived, bill, range_key)
    bill_id = bill or await report_service.default_bill_id(db)
    detail: BillDetail | None = None
    if bill_id is not None:
        start, end = await report_service.get_range(db, range_key, today)
        detail = await report_service.get_bill_detail(db, bill_id, start, end, today)
        if detail is None:
            raise HTTPException(status_code=404, detail="Bill not found")
    ctx.update(
        {
            "selected_id": bill_id,
            "detail": detail,
            "detail_json": detail.model_dump(mode="json") if detail else None,
            "range_labels": RANGE_LABELS,
            "active_tab": "bills",
            "categories": [(c.value, category_label(c)) for c in CATEGORY_ORDER],
            "q": clean_q(q) or "",
            "category": category or "",
            "sort": sort,
            "archived": archived,
            "oob": False,
        }
    )
    resp = templates.TemplateResponse(request, "reports/bills.html", ctx)
    remember_range(request, resp, range_key)
    return resp


@web_router.get("/reports/bills/list", response_class=HTMLResponse)
async def bills_list(
    request: Request,
    bill: str | None = None,
    q: str | None = None,
    category: str | None = None,
    sort: BillSort = "name",
    archived: bool = False,
    range_key: RangeKey = Depends(page_range),
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
) -> Response:
    ctx = await _list_context(request, db, today, q, category, sort, archived, bill, range_key)
    ctx["oob"] = True
    resp = templates.TemplateResponse(request, "reports/_bill_list.html", ctx)
    pushed = {k: v for k, v in request.query_params.items() if v != ""}
    resp.headers["HX-Push-Url"] = "/reports/bills" + query_with(pushed)
    return resp


api_router = APIRouter(prefix="/reports", tags=["reports-api"])


@api_router.get("/summary", response_model=SummaryReport)
async def api_summary(
    range: RangeKey = Query("12m"),
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
) -> SummaryReport:
    start, end = await report_service.get_range(db, range, today)
    return await report_service.get_summary_report(db, start, end, today)


@api_router.get("/monthly", response_model=MonthlyReport)
async def api_monthly(
    range: RangeKey = Query("12m"),
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
) -> MonthlyReport:
    start, end = await report_service.get_range(db, range, today)
    return await report_service.get_monthly_report(db, start, end, today)


@api_router.get("/bills", response_model=list[BillRow])
async def api_bills(
    q: str | None = None,
    category: BillCategory | None = None,
    sort: BillSort = "name",
    archived: bool = False,
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
) -> list[BillRow]:
    return await report_service.get_bill_rows(
        db, today, q=clean_q(q), category=category, sort=sort, include_archived=archived
    )


@api_router.get("/bills/{bill_id}", response_model=BillDetail)
async def api_bill_detail(
    bill_id: str,
    range: RangeKey = Query("12m"),
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
) -> BillDetail:
    start, end = await report_service.get_range(db, range, today)
    detail = await report_service.get_bill_detail(db, bill_id, start, end, today)
    if detail is None:
        raise HTTPException(status_code=404, detail="Bill not found")
    return detail
