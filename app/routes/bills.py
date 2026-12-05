from datetime import datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from pymongo.asynchronous.database import AsyncDatabase

from app.database import get_database
from app.models.bill import (
    BillCreate,
    BillFrequency,
    BillSortKey,
    BillStatus,
    BillUpdate,
    SortDir,
)
from app.models.category import OTHER_KEY
from app.models.payment import PaymentMethod
from app.services import bill_service, category_service
from app.views import templates

# ---------------------------------------------------------------------------
# Web (HTML) routes
# ---------------------------------------------------------------------------

web_router = APIRouter(tags=["bills-web"])


async def _table_context(
    db: AsyncDatabase,
    status: str | None,
    archived: bool,
    q: str | None,
    sort: BillSortKey,
    sort_dir: SortDir,
) -> dict:
    bills = await bill_service.get_all_bills(db, status=status, archived=archived)
    names = await category_service.category_names(db)
    bills = bill_service.sort_and_filter(
        bills, q=q, sort=sort, dir=sort_dir, paid_view=(status == "paid"), names=names
    )
    any_exist = (
        await bill_service.any_bills_exist(db)
        if status == "overdue" and not bills and not archived
        else None
    )
    return {
        "bills": bills,
        "cat_names": names,
        "active_status": status,
        "any_bills_exist": any_exist,
        "archived_view": archived,
        "q": (q or "").strip(),
        "sort": sort.value,
        "sort_dir": sort_dir.value,
    }


async def _resolve_category(db: AsyncDatabase, typed: str) -> str:
    """Typed name to key, creating the category if new. Call only after other input is validated."""
    try:
        return await category_service.resolve_or_create(db, typed)
    except category_service.CategoryError:
        raise HTTPException(status_code=422, detail="Invalid category name") from None


@web_router.get("/bills", response_class=HTMLResponse)
async def bills_list(
    request: Request,
    status: str | None = None,
    archived: bool = False,
    db: AsyncDatabase = Depends(get_database),
):
    ctx = await _table_context(db, status, archived, None, BillSortKey.due, SortDir.asc)
    response = templates.TemplateResponse(
        request, "bills/list.html", {**ctx, "statuses": BillStatus}
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@web_router.get("/bills/table", response_class=HTMLResponse)
async def bills_table(
    request: Request,
    q: str | None = None,
    sort: BillSortKey = BillSortKey.due,
    dir: SortDir = SortDir.asc,
    status: str | None = None,
    archived: bool = False,
    db: AsyncDatabase = Depends(get_database),
):
    ctx = await _table_context(db, status, archived, q, sort, dir)
    return templates.TemplateResponse(request, "bills/_table.html", ctx)


@web_router.get("/bills/new", response_class=HTMLResponse)
async def bills_new(request: Request, db: AsyncDatabase = Depends(get_database)):
    return templates.TemplateResponse(
        request,
        "bills/form.html",
        {
            "bill": None,
            "categories": await category_service.list_categories(db),
            "cat_names": await category_service.category_names(db),
            "statuses": BillStatus,
            "frequencies": BillFrequency,
            "methods": PaymentMethod,
            "action": "/bills",
            "title": "Add Bill",
            "submit_label": "Add Bill",
        },
    )


@web_router.post("/bills", response_class=HTMLResponse)
async def bills_create(
    name: str = Form(...),
    amount: float = Form(...),
    due_date: str = Form(...),
    category: str = Form(""),
    status: BillStatus = Form(BillStatus.upcoming),
    recurring: str = Form("off"),
    frequency: str | None = Form(None),
    autopay: str = Form("off"),
    autopay_method: str | None = Form(None),
    notes: str | None = Form(None),
    db: AsyncDatabase = Depends(get_database),
):
    try:
        due_dt = datetime.fromisoformat(due_date)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid date format")

    is_recurring = recurring == "on"
    is_autopay = autopay == "on"
    freq = BillFrequency(frequency) if frequency in [f.value for f in BillFrequency] else None
    ap_method = (
        PaymentMethod(autopay_method)
        if is_autopay and autopay_method in [m.value for m in PaymentMethod]
        else None
    )

    try:
        bill_data = BillCreate(
            name=name,
            amount=amount,
            due_date=due_dt,
            category=OTHER_KEY,
            status=status,
            recurring=is_recurring,
            frequency=freq,
            autopay=is_autopay,
            autopay_method=ap_method,
            notes=notes or None,
        )
    except ValidationError as exc:
        detail = exc.errors(include_url=False, include_context=False)
        raise HTTPException(status_code=422, detail=detail) from None
    bill_data.category = await _resolve_category(db, category)
    await bill_service.create_bill(db, bill_data)
    return RedirectResponse(url="/bills", status_code=303)


@web_router.get("/bills/{bill_id}", response_class=HTMLResponse)
async def bills_detail(
    request: Request,
    bill_id: str,
    db: AsyncDatabase = Depends(get_database),
):
    bill = await bill_service.get_bill(db, bill_id)
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    has_payments = await bill_service.bill_has_payments(db, bill_id)
    return templates.TemplateResponse(
        request,
        "bills/detail.html",
        {
            "bill": bill,
            "has_payments": has_payments,
            "cat_names": await category_service.category_names(db),
        },
    )


@web_router.get("/bills/{bill_id}/edit", response_class=HTMLResponse)
async def bills_edit_form(
    request: Request,
    bill_id: str,
    db: AsyncDatabase = Depends(get_database),
):
    bill = await bill_service.get_bill(db, bill_id)
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    return templates.TemplateResponse(
        request,
        "bills/form.html",
        {
            "bill": bill,
            "categories": await category_service.list_categories(db),
            "cat_names": await category_service.category_names(db),
            "statuses": BillStatus,
            "frequencies": BillFrequency,
            "methods": PaymentMethod,
            "action": f"/bills/{bill_id}/edit",
            "title": "Edit Bill",
            "submit_label": "Save Changes",
        },
    )


@web_router.post("/bills/{bill_id}/edit")
async def bills_update(
    bill_id: str,
    name: str = Form(...),
    amount: float = Form(...),
    due_date: str = Form(...),
    category: str = Form(""),
    category_original: str | None = Form(None),
    status: BillStatus = Form(BillStatus.upcoming),
    recurring: str = Form("off"),
    frequency: str | None = Form(None),
    autopay: str = Form("off"),
    autopay_method: str | None = Form(None),
    notes: str | None = Form(None),
    db: AsyncDatabase = Depends(get_database),
):
    try:
        due_dt = datetime.fromisoformat(due_date)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid date format")

    is_autopay = autopay == "on"
    freq = BillFrequency(frequency) if frequency in [f.value for f in BillFrequency] else None
    ap_method = (
        PaymentMethod(autopay_method)
        if is_autopay and autopay_method in [m.value for m in PaymentMethod]
        else None
    )

    update_data = BillUpdate(
        name=name,
        amount=amount,
        due_date=due_dt,
        category=None,
        status=status,
        recurring=recurring == "on",
        frequency=freq,
        autopay=is_autopay,
        autopay_method=ap_method,
        notes=notes or None,
    )
    if not await bill_service.get_bill(db, bill_id):
        raise HTTPException(status_code=404, detail="Bill not found")
    # An untouched field means "keep the bill's category": the name it was
    # rendered with may since have been merged or renamed, and re-resolving
    # it would resurrect the old category.
    if category != category_original:
        update_data.category = await _resolve_category(db, category)
    await bill_service.update_bill(db, bill_id, update_data)
    return RedirectResponse(url=f"/bills/{bill_id}", status_code=303)


@web_router.post("/bills/{bill_id}/delete")
async def bills_delete(bill_id: str, db: AsyncDatabase = Depends(get_database)):
    result = await bill_service.delete_bill(db, bill_id)
    if result == bill_service.DeleteResult.not_found:
        raise HTTPException(status_code=404, detail="Bill not found")
    if result == bill_service.DeleteResult.has_payments:
        raise HTTPException(status_code=409, detail="Bill has payments; archive it instead")
    return RedirectResponse(url="/bills", status_code=303)


@web_router.post("/bills/{bill_id}/archive")
async def bills_archive(bill_id: str, db: AsyncDatabase = Depends(get_database)):
    if not await bill_service.archive_bill(db, bill_id):
        raise HTTPException(status_code=404, detail="Bill not found")
    return RedirectResponse(url="/bills", status_code=303)


@web_router.post("/bills/{bill_id}/unarchive")
async def bills_unarchive(bill_id: str, db: AsyncDatabase = Depends(get_database)):
    if not await bill_service.unarchive_bill(db, bill_id):
        raise HTTPException(status_code=404, detail="Bill not found")
    return RedirectResponse(url=f"/bills/{bill_id}", status_code=303)


# ---------------------------------------------------------------------------
# JSON API routes
# ---------------------------------------------------------------------------

api_router = APIRouter(prefix="/bills", tags=["bills-api"])


async def _require_category(db: AsyncDatabase, key: str) -> None:
    if await category_service.get_category(db, key) is None:
        raise HTTPException(status_code=422, detail="Unknown category")


@api_router.get("", response_model=list[dict])
async def api_list_bills(
    status: str | None = None,
    archived: bool = False,
    q: str | None = None,
    sort: BillSortKey = BillSortKey.due,
    dir: SortDir = SortDir.asc,
    db: AsyncDatabase = Depends(get_database),
):
    bills = await bill_service.get_all_bills(db, status=status, archived=archived)
    bills = bill_service.sort_and_filter(
        bills,
        q=q,
        sort=sort,
        dir=dir,
        paid_view=(status == "paid"),
        names=await category_service.category_names(db),
    )
    return [b.model_dump(by_alias=False) for b in bills]


@api_router.post("", status_code=201)
async def api_create_bill(data: BillCreate, db: AsyncDatabase = Depends(get_database)):
    await _require_category(db, data.category)
    bill = await bill_service.create_bill(db, data)
    return bill.model_dump(by_alias=False)


@api_router.get("/{bill_id}")
async def api_get_bill(bill_id: str, db: AsyncDatabase = Depends(get_database)):
    bill = await bill_service.get_bill(db, bill_id)
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    return bill.model_dump(by_alias=False)


@api_router.put("/{bill_id}")
async def api_update_bill(
    bill_id: str,
    data: BillUpdate,
    db: AsyncDatabase = Depends(get_database),
):
    if data.category is not None:
        await _require_category(db, data.category)
    bill = await bill_service.update_bill(db, bill_id, data)
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    return bill.model_dump(by_alias=False)


@api_router.post("/{bill_id}/archive")
async def api_archive_bill(bill_id: str, db: AsyncDatabase = Depends(get_database)):
    bill = await bill_service.archive_bill(db, bill_id)
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    return bill.model_dump(by_alias=False)


@api_router.post("/{bill_id}/unarchive")
async def api_unarchive_bill(bill_id: str, db: AsyncDatabase = Depends(get_database)):
    bill = await bill_service.unarchive_bill(db, bill_id)
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    return bill.model_dump(by_alias=False)


@api_router.delete("/{bill_id}", status_code=204)
async def api_delete_bill(bill_id: str, db: AsyncDatabase = Depends(get_database)):
    result = await bill_service.delete_bill(db, bill_id)
    if result == bill_service.DeleteResult.not_found:
        raise HTTPException(status_code=404, detail="Bill not found")
    if result == bill_service.DeleteResult.has_payments:
        raise HTTPException(status_code=409, detail="Bill has payments; archive it instead")
