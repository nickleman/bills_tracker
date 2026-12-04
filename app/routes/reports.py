from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pymongo.asynchronous.database import AsyncDatabase

from app.database import get_database
from app.models.bill import BillCategory
from app.models.report import (
    BillDetail,
    BillRow,
    BillSort,
    MonthlyReport,
    SummaryReport,
)
from app.services import report_service
from app.services.report_service import RangeKey


def get_today() -> date:
    return date.today()


web_router = APIRouter(tags=["reports-web"])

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
        db, today, q=q, category=category, sort=sort, include_archived=archived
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
