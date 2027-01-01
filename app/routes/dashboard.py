from fastapi import APIRouter, Cookie, Depends, Query, Request
from fastapi.responses import HTMLResponse
from pymongo.asynchronous.database import AsyncDatabase

from app.database import get_database
from app.services import bill_service, category_service
from app.views import templates

router = APIRouter(tags=["dashboard"], include_in_schema=False)

_ONE_YEAR = 365 * 24 * 60 * 60


@router.get("/", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    days: int | None = Query(default=None, ge=1, le=365),
    dashboard_days: int | None = Cookie(default=None),
    db: AsyncDatabase = Depends(get_database),
):
    effective_days = days if days is not None else (dashboard_days or 7)

    stats = await bill_service.get_dashboard_stats(db, days_out=effective_days)
    ctx = {
        **stats,
        "days": effective_days,
        "cat_names": await category_service.category_names(db),
    }
    resp = templates.TemplateResponse(request, "index.html", ctx)

    if days is not None:
        resp.set_cookie("dashboard_days", str(days), max_age=_ONE_YEAR, samesite="lax")

    return resp
