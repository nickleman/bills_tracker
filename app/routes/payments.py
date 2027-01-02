from datetime import datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pymongo.asynchronous.database import AsyncDatabase

from app.database import get_database
from app.models.base import PyObjectId
from app.models.bill import BillStatus, SortDir
from app.models.payment import PaymentCreate, PaymentMethod, PaymentSortKey
from app.routes.accounts import account_http_error
from app.services import account_service, bill_service, payment_service
from app.services.account_service import AccountError
from app.views import query_with, templates

# ---------------------------------------------------------------------------
# Web (HTML) routes
# ---------------------------------------------------------------------------

web_router = APIRouter(tags=["payments-web"], include_in_schema=False)


def _view_params(
    bill_id: str | None = None,
    account: str | None = None,
    q: str | None = None,
    sort: PaymentSortKey = PaymentSortKey.date,
    dir: SortDir = SortDir.desc,
    page: int = Query(1, ge=1),
) -> dict[str, str]:
    """The list view's state as query parameters, leaving out defaults."""
    params: dict[str, str] = {}
    if bill_id:
        params["bill_id"] = bill_id
    if account:
        params["account"] = account
    if q and q.strip():
        params["q"] = q.strip()
    if (sort, dir) != (PaymentSortKey.date, SortDir.desc):
        params |= {"sort": sort.value, "dir": dir.value}
    if page > 1:
        params["page"] = str(page)
    return params


async def _table_context(db: AsyncDatabase, params: dict[str, str]) -> dict:
    sort = PaymentSortKey(params.get("sort", PaymentSortKey.date))
    sort_dir = SortDir(params.get("dir", SortDir.desc))
    payments = payment_service.sort_and_filter(
        await payment_service.get_all_payments(
            db, bill_id=params.get("bill_id"), account=params.get("account")
        ),
        q=params.get("q"),
        sort=sort,
        dir=sort_dir,
    )
    page = payment_service.paginate(payments, int(params.get("page", 1)))
    return {
        "payments": page.items,
        "page": page,
        "page_links": payment_service.page_links(page.page, page.pages),
        "params": params,
        "q": params.get("q", ""),
        "bill_id": params.get("bill_id"),
        "account": params.get("account", ""),
        "accounts": await account_service.list_accounts(db),
        "sort": sort.value,
        "sort_dir": sort_dir.value,
    }


@web_router.get("/payments", response_class=HTMLResponse)
async def payments_list(
    request: Request,
    params: dict[str, str] = Depends(_view_params),
    db: AsyncDatabase = Depends(get_database),
):
    response = templates.TemplateResponse(
        request, "payments/list.html", await _table_context(db, params)
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@web_router.get("/payments/table", response_class=HTMLResponse)
async def payments_table(
    request: Request,
    params: dict[str, str] = Depends(_view_params),
    db: AsyncDatabase = Depends(get_database),
):
    response = templates.TemplateResponse(
        request, "payments/_table.html", await _table_context(db, params)
    )
    # Keeps search, sort and page across a refresh, the back button and deletes.
    response.headers["HX-Replace-Url"] = "/payments" + query_with(params)
    return response


async def _form_page(
    request: Request,
    db: AsyncDatabase,
    bill_id: str | None,
    typed: PaymentCreate | None = None,
    error: str | None = None,
) -> Response:
    """The Record Payment form; after an error, with what was typed."""
    bills = await bill_service.get_all_bills(db)
    due = [b for b in bills if b.status != BillStatus.paid]
    # Paid bills can be paid again: some recur without a regular schedule.
    paid = sorted(
        (b for b in bills if b.status == BillStatus.paid), key=lambda b: b.name.casefold()
    )
    # An archived account is offered while a bill still uses it.
    used = {b.account_id for b in bills} | {typed.account_id if typed else None}
    return templates.TemplateResponse(
        request,
        "payments/form.html",
        {
            "due_bills": due,
            "paid_bills": paid,
            "methods": PaymentMethod,
            "preselected_bill_id": bill_id,
            "accounts": [
                a
                for a in await account_service.list_accounts(db)
                if a.archived_at is None or a.id in used
            ],
            "bill_defaults": {
                b.id: {
                    "account": b.account_id or "",
                    "method": (b.autopay and b.autopay_method) or "",
                }
                for b in bills
                if b.account_id or b.autopay
            },
            "typed": typed,
            "error_message": error,
        },
        status_code=422 if error else 200,
    )


@web_router.get("/payments/new", response_class=HTMLResponse)
async def payments_new(
    request: Request,
    bill_id: str | None = None,
    db: AsyncDatabase = Depends(get_database),
):
    return await _form_page(request, db, bill_id)


@web_router.post("/payments")
async def payments_create(
    request: Request,
    bill_id: str = Form(...),
    amount_paid: float = Form(...),
    paid_date: str = Form(...),
    payment_method: PaymentMethod = Form(PaymentMethod.other),
    account_id: str | None = Form(None),
    notes: str | None = Form(None),
    db: AsyncDatabase = Depends(get_database),
):
    try:
        paid_dt = datetime.fromisoformat(paid_date)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid date format")

    data = PaymentCreate(
        bill_id=bill_id,
        amount_paid=amount_paid,
        paid_date=paid_dt,
        payment_method=payment_method,
        notes=notes or None,
    )
    data.account_id = PyObjectId(account_id) if account_id else None
    try:
        payment = await payment_service.create_payment(db, data)
    except AccountError as err:
        return await _form_page(request, db, bill_id, data, err.message)
    if payment is None:
        raise HTTPException(status_code=404, detail="Bill not found")
    return RedirectResponse(url="/", status_code=303)


async def _plan(
    db: AsyncDatabase, params: dict[str, str], to: str, replace: bool
) -> payment_service.BulkPlan:
    """The bulk change for everything the list would show, on every page."""
    payments = payment_service.sort_and_filter(
        await payment_service.get_all_payments(
            db, bill_id=params.get("bill_id"), account=params.get("account")
        ),
        q=params.get("q"),
    )
    try:
        return await payment_service.plan_bulk_account(db, payments, to, replace)
    except AccountError as err:
        raise account_http_error(err) from None


def _confirm_page(
    request: Request,
    plan: payment_service.BulkPlan,
    params: dict[str, str],
    to: str,
    replace: bool,
    stale: bool = False,
) -> Response:
    response = templates.TemplateResponse(
        request,
        "payments/set_account.html",
        {"plan": plan, "params": params, "to": to, "replace": replace, "stale": stale},
        status_code=409 if stale else 200,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@web_router.get("/payments/set-account", response_class=HTMLResponse)
async def set_account_confirm(
    request: Request,
    to: str = "",
    replace: bool = False,
    params: dict[str, str] = Depends(_view_params),
    db: AsyncDatabase = Depends(get_database),
):
    return _confirm_page(request, await _plan(db, params, to, replace), params, to, replace)


@web_router.post("/payments/set-account")
async def set_account_apply(
    request: Request,
    to: str = Form(""),
    replace: bool = Form(False),
    fingerprint: str = Form(""),
    bill_id: str | None = Form(None),
    account: str | None = Form(None),
    q: str | None = Form(None),
    db: AsyncDatabase = Depends(get_database),
):
    params = {k: v for k, v in (("bill_id", bill_id), ("account", account), ("q", q)) if v}
    plan = await _plan(db, params, to, replace)
    if plan.fingerprint != fingerprint:
        return _confirm_page(request, plan, params, to, replace, stale=True)
    await payment_service.apply_bulk_account(db, plan)
    return RedirectResponse(url="/payments" + query_with(params), status_code=303)


@web_router.post("/payments/{payment_id}/delete")
async def payments_delete(
    payment_id: str,
    params: dict[str, str] = Depends(_view_params),
    db: AsyncDatabase = Depends(get_database),
):
    if not await payment_service.delete_payment(db, payment_id):
        raise HTTPException(status_code=404, detail="Payment not found")
    return RedirectResponse(url="/payments" + query_with(params), status_code=303)


# ---------------------------------------------------------------------------
# JSON API routes
# ---------------------------------------------------------------------------

api_router = APIRouter(prefix="/payments", tags=["payments-api"])


@api_router.get("", response_model=list[dict])
async def api_list_payments(
    bill_id: str | None = None,
    account_id: str | None = Query(None, description="An account's id, or none for no account"),
    db: AsyncDatabase = Depends(get_database),
):
    payments = await payment_service.get_all_payments(db, bill_id=bill_id, account=account_id)
    return [p.model_dump(by_alias=False) for p in payments]


@api_router.post("", status_code=201)
async def api_create_payment(data: PaymentCreate, db: AsyncDatabase = Depends(get_database)):
    try:
        payment = await payment_service.create_payment(db, data)
    except AccountError as err:
        raise account_http_error(err) from None
    if payment is None:
        raise HTTPException(status_code=404, detail="Bill not found")
    return payment.model_dump(by_alias=False)


@api_router.get("/{payment_id}")
async def api_get_payment(payment_id: str, db: AsyncDatabase = Depends(get_database)):
    payment = await payment_service.get_payment(db, payment_id)
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")
    return payment.model_dump(by_alias=False)


@api_router.delete("/{payment_id}", status_code=204)
async def api_delete_payment(payment_id: str, db: AsyncDatabase = Depends(get_database)):
    if not await payment_service.delete_payment(db, payment_id):
        raise HTTPException(status_code=404, detail="Payment not found")
