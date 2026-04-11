from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from pymongo.asynchronous.database import AsyncDatabase

from app.database import get_database
from app.services import bill_service
from app.views import templates

router = APIRouter(tags=["dashboard"])


@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, db: AsyncDatabase = Depends(get_database)):
    stats = await bill_service.get_dashboard_stats(db)
    return templates.TemplateResponse(request, "index.html", {**stats})
