from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pymongo.asynchronous.database import AsyncDatabase

from app.database import get_database
from app.models.category import PALETTE, Category, CategoryCreate, CategoryUpdate, MergeRequest
from app.services import category_service
from app.services.category_service import CategoryError
from app.views import templates

ERROR_MESSAGES: dict[str, str] = {
    "invalid": "Names must be 1–40 characters.",
    "duplicate": "A category with that name already exists.",
    "protected": "Other can't be deleted or merged away.",
    "same": "Pick a different category to merge into.",
    "not_found": "That category no longer exists.",
}
COLOR_ERROR = "Pick one of the palette colours."

# ---------------------------------------------------------------------------
# Web (HTML) routes
# ---------------------------------------------------------------------------

web_router = APIRouter(tags=["categories-web"], include_in_schema=False)


def _error_message(error: str | None, count: int | str | None, field: str | None) -> str | None:
    if error == "invalid" and field == "color":
        return COLOR_ERROR
    if error == "in_use":
        n = int(count) if isinstance(count, str) and count.isascii() and count.isdigit() else count
        if not isinstance(n, int):
            return "That category is in use — merge it instead."
        return f"That category is used by {n} bill{'' if n == 1 else 's'} — merge it instead."
    return ERROR_MESSAGES.get(error or "")


def _redirect(err: CategoryError | None = None, field: str | None = None) -> RedirectResponse:
    url = "/categories"
    if err is not None:
        params: dict[str, str] = {"error": err.code}
        if err.code == "in_use":
            params["count"] = str(err.count or 0)
        if field:
            params["field"] = field
        url += "?" + urlencode(params)
    return RedirectResponse(url=url, status_code=303)


@web_router.get("/categories", response_class=HTMLResponse)
async def categories_page(
    request: Request,
    error: str | None = None,
    count: str | None = None,
    field: str | None = None,
    db: AsyncDatabase = Depends(get_database),
):
    counts = await category_service.bill_counts(db)
    cats = await category_service.list_categories(db)
    response = templates.TemplateResponse(
        request,
        "categories/list.html",
        {
            "rows": [(c, counts.get(c.key, 0)) for c in cats],
            "categories": cats,
            "palette": PALETTE,
            "error_message": _error_message(error, count, field),
        },
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@web_router.post("/categories")
async def categories_create(name: str = Form(""), db: AsyncDatabase = Depends(get_database)):
    try:
        await category_service.create_category(db, name)
    except CategoryError as err:
        return _redirect(err)
    return _redirect()


@web_router.post("/categories/{key}/rename")
async def categories_rename(
    key: str, name: str = Form(""), db: AsyncDatabase = Depends(get_database)
):
    try:
        await category_service.update_category(db, key, name=name)
    except CategoryError as err:
        return _redirect(err)
    return _redirect()


@web_router.post("/categories/{key}/color")
async def categories_color(
    key: str, color: str = Form(""), db: AsyncDatabase = Depends(get_database)
):
    try:
        await category_service.update_category(db, key, color=color)
    except CategoryError as err:
        return _redirect(err, field="color")
    return _redirect()


@web_router.post("/categories/{key}/merge")
async def categories_merge(
    key: str, into: str = Form(""), db: AsyncDatabase = Depends(get_database)
):
    try:
        await category_service.merge_category(db, key, into)
    except CategoryError as err:
        return _redirect(err)
    return _redirect()


@web_router.post("/categories/{key}/delete")
async def categories_delete(key: str, db: AsyncDatabase = Depends(get_database)):
    try:
        await category_service.delete_category(db, key)
    except CategoryError as err:
        return _redirect(err)
    return _redirect()


# ---------------------------------------------------------------------------
# JSON API routes
# ---------------------------------------------------------------------------

api_router = APIRouter(prefix="/categories", tags=["categories-api"])

_STATUS: dict[str, int] = {
    "invalid": 422,
    "duplicate": 409,
    "not_found": 404,
    "in_use": 409,
    "protected": 422,
    "same": 422,
}


def _http_error(err: CategoryError) -> HTTPException:
    detail = _error_message(err.code, err.count, None) or err.code
    return HTTPException(status_code=_STATUS[err.code], detail=detail)


def _payload(cat: Category, count: int) -> dict:
    return {"key": cat.key, "name": cat.name, "color": cat.color, "bill_count": count}


@api_router.get("")
async def api_list_categories(db: AsyncDatabase = Depends(get_database)):
    counts = await category_service.bill_counts(db)
    cats = await category_service.list_categories(db)
    return [_payload(c, counts.get(c.key, 0)) for c in cats]


@api_router.post("", status_code=201)
async def api_create_category(data: CategoryCreate, db: AsyncDatabase = Depends(get_database)):
    try:
        cat = await category_service.create_category(db, data.name, data.color)
    except CategoryError as err:
        raise _http_error(err) from None
    return _payload(cat, 0)


@api_router.patch("/{key}")
async def api_update_category(
    key: str, data: CategoryUpdate, db: AsyncDatabase = Depends(get_database)
):
    try:
        cat = await category_service.update_category(db, key, data.name, data.color)
    except CategoryError as err:
        raise _http_error(err) from None
    counts = await category_service.bill_counts(db)
    return _payload(cat, counts.get(cat.key, 0))


@api_router.post("/{key}/merge")
async def api_merge_category(
    key: str, data: MergeRequest, db: AsyncDatabase = Depends(get_database)
):
    try:
        moved = await category_service.merge_category(db, key, data.into)
    except CategoryError as err:
        raise _http_error(err) from None
    return {"moved": moved}


@api_router.delete("/{key}", status_code=204)
async def api_delete_category(key: str, db: AsyncDatabase = Depends(get_database)):
    try:
        await category_service.delete_category(db, key)
    except CategoryError as err:
        raise _http_error(err) from None
