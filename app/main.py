from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.database import close_db, connect_db, get_database
from app.routes import accounts, bills, categories, dashboard, payments, reports
from app.services.category_service import ensure_categories


@asynccontextmanager
async def lifespan(app: FastAPI):
    await connect_db()
    await ensure_categories(get_database())
    yield
    await close_db()


app = FastAPI(
    title=settings.app_name,
    description="Track and manage recurring bills and payments.",
    version=version("bills-tracker"),
    lifespan=lifespan,
)

app.mount(
    "/static",
    StaticFiles(directory=Path(__file__).parent / "static"),
    name="static",
)

app.include_router(dashboard.router)
app.include_router(bills.web_router)
app.include_router(categories.web_router)
app.include_router(accounts.web_router)
app.include_router(payments.web_router)
app.include_router(reports.web_router)
app.include_router(bills.api_router, prefix="/api/v1")
app.include_router(categories.api_router, prefix="/api/v1")
app.include_router(accounts.api_router, prefix="/api/v1")
app.include_router(payments.api_router, prefix="/api/v1")
app.include_router(reports.api_router, prefix="/api/v1")
