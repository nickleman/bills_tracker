from datetime import date, datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import ValidationError
from pymongo.asynchronous.database import AsyncDatabase

from app.database import get_database
from app.models.base import PyObjectId
from app.models.bill import (
    BillBase,
    BillCreate,
    BillFrequency,
    BillSortKey,
    BillStatus,
    BillUpdate,
    SortDir,
)
from app.models.category import OTHER_KEY
from app.models.payment import PaymentMethod
from app.routes.accounts import account_http_error
from app.services import account_service, bill_service, category_service, payment_service
from app.services.account_service import AccountError
from app.views import templates

# ---------------------------------------------------------------------------
# Web (HTML) routes
# ---------------------------------------------------------------------------

web_router = APIRouter(tags=["bills-web"], include_in_schema=False)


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


async def _require_category(db: AsyncDatabase, key: str) -> None:
    if await category_service.get_category(db, key) is None:
        raise HTTPException(status_code=422, detail="Unknown category")


async def _form_page(
    request: Request,
    db: AsyncDatabase,
    bill: BillBase | None,
    bill_id: str | None = None,
    error: str | None = None,
    category_original: str | None = None,
) -> Response:
    """The add form, or the edit form when there is a bill_id."""
    return templates.TemplateResponse(
        request,
        "bills/form.html",
        {
            "bill": bill,
            "categories": await category_service.list_categories(db),
            "cat_names": await category_service.category_names(db),
            "accounts": await account_service.choices(db, bill.account_id if bill else None),
            "statuses": BillStatus,
            "frequencies": BillFrequency,
            "methods": PaymentMethod,
            "action": f"/bills/{bill_id}/edit" if bill_id else "/bills",
            "title": "Edit Bill" if bill_id else "Add Bill",
            "submit_label": "Save Changes" if bill_id else "Add Bill",
            "error_message": error,
            "category_original": category_original,
        },
        status_code=422 if error else 200,
    )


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
    return await _form_page(request, db, None)


@web_router.post("/bills", response_class=HTMLResponse)
async def bills_create(
    request: Request,
    name: str = Form(...),
    amount: float = Form(...),
    due_date: str = Form(...),
    category: str = Form(OTHER_KEY),
    status: BillStatus = Form(BillStatus.upcoming),
    recurring: str = Form("off"),
    frequency: str | None = Form(None),
    autopay: str = Form("off"),
    autopay_method: str | None = Form(None),
    account_id: str | None = Form(None),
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
        if autopay_method in [m.value for m in PaymentMethod]
        else None
    )

    try:
        bill_data = BillCreate(
            name=name,
            amount=amount,
            due_date=due_dt,
            category=category,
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
    await _require_category(db, category)
    bill_data.account_id = PyObjectId(account_id) if account_id else None
    try:
        await bill_service.create_bill(db, bill_data)
    except AccountError as err:
        return await _form_page(request, db, bill_data, error=err.message)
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
    year_totals = await payment_service.totals_by_year(db, bill_id)
    return templates.TemplateResponse(
        request,
        "bills/detail.html",
        {
            "bill": bill,
            "account": (
                await account_service.get_account(db, bill.account_id) if bill.account_id else None
            ),
            "year_totals": year_totals,
            "current_year": date.today().year,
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
    return await _form_page(request, db, bill, bill_id)


@web_router.post("/bills/{bill_id}/edit")
async def bills_update(
    request: Request,
    bill_id: str,
    name: str = Form(...),
    amount: float = Form(...),
    due_date: str = Form(...),
    category: str = Form(OTHER_KEY),
    category_original: str | None = Form(None),
    status: BillStatus = Form(BillStatus.upcoming),
    recurring: str = Form("off"),
    frequency: str | None = Form(None),
    autopay: str = Form("off"),
    autopay_method: str | None = Form(None),
    account_id: str | None = Form(None),
    notes: str | None = Form(None),
    db: AsyncDatabase = Depends(get_database),
):
    try:
        due_dt = datetime.fromisoformat(due_date)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid date format")

    freq = BillFrequency(frequency) if frequency in [f.value for f in BillFrequency] else None
    ap_method = (
        PaymentMethod(autopay_method)
        if autopay_method in [m.value for m in PaymentMethod]
        else None
    )

    # FastAPI reads an empty field as missing; only a form without it keeps the value.
    form = await request.form()
    try:
        update_data = BillUpdate(
            name=name,
            amount=amount,
            due_date=due_dt,
            category=None,
            status=status,
            recurring=recurring == "on",
            frequency=freq,
            autopay=autopay == "on",
            **({"notes": notes or None} if "notes" in form else {}),
        )
    except ValidationError as exc:
        detail = exc.errors(include_url=False, include_context=False)
        raise HTTPException(status_code=422, detail=detail) from None
    bill = await bill_service.get_bill(db, bill_id)
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    if "autopay_method" in form:
        update_data.autopay_method = ap_method
    if "account_id" in form:
        update_data.account_id = PyObjectId(account_id) if account_id else None
    # An untouched dropdown means "keep the bill's category": the one it was
    # rendered with may since have been merged into another and no longer exist.
    if category != category_original:
        await _require_category(db, category)
        update_data.category = category
    try:
        await bill_service.update_bill(db, bill_id, update_data)
    except AccountError as err:
        sent = update_data.model_fields_set
        kept = {"account_id", "autopay_method", "notes"} - sent
        typed = update_data.model_dump(exclude={"category", *kept}) | {"category": category}
        return await _form_page(
            request, db, bill.model_copy(update=typed), bill_id, err.message, category_original
        )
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
    try:
        bill = await bill_service.create_bill(db, data)
    except AccountError as err:
        raise account_http_error(err) from None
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
    try:
        bill = await bill_service.update_bill(db, bill_id, data)
    except AccountError as err:
        raise account_http_error(err) from None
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
