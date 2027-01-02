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
        "filters": {k: v for k, v in params.items() if k in ("bill_id", "account", "q")},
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
                    "method": b.autopay_method or "",
                }
                for b in bills
                if b.account_id or b.autopay_method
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


def _posted_params(
    bill_id: str | None = Form(None),
    account: str | None = Form(None),
    q: str | None = Form(None),
    sort: PaymentSortKey = Form(PaymentSortKey.date),
    dir: SortDir = Form(SortDir.desc),
    page: int = Form(1, ge=1),
) -> dict[str, str]:
    return _view_params(bill_id, account, q, sort, dir, page)


async def _posted_ids(request: Request) -> str | None:
    """The selected payments, or None for a form without a selection. Read from
    the form itself: FastAPI can't tell an empty selection from none."""
    ids = (await request.form()).get("ids")
    return ids if isinstance(ids, str) else None


def _split(ids: str) -> set[str]:
    return {i for i in ids.split(",") if i}


async def _plan(
    db: AsyncDatabase, params: dict[str, str], to: str, replace: bool, ids: str | None = None
) -> payment_service.BulkPlan:
    """The bulk change for the selected payments, wherever they are now, or for
    everything the list would show, on every page."""
    gone = 0
    if ids is None:
        payments = payment_service.sort_and_filter(
            await payment_service.get_all_payments(
                db, bill_id=params.get("bill_id"), account=params.get("account")
            ),
            q=params.get("q"),
        )
    else:
        selected = _split(ids)
        payments = [p for p in await payment_service.get_all_payments(db) if p.id in selected]
        gone = len(selected) - len(payments)
    try:
        plan = await payment_service.plan_bulk_account(db, payments, to, replace)
    except AccountError as err:
        raise account_http_error(err) from None
    plan.skipped["gone"] = gone
    return plan


def _confirm_page(
    request: Request,
    plan: payment_service.BulkPlan,
    params: dict[str, str],
    to: str,
    replace: bool,
    ids: str | None = None,
    stale: bool = False,
) -> Response:
    response = templates.TemplateResponse(
        request,
        "payments/set_account.html",
        {
            "plan": plan,
            "params": params,
            "to": to,
            "replace": replace,
            "ids": ids,
            "selected": len(_split(ids or "")),
            "stale": stale,
        },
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


@web_router.post("/payments/set-account/review", response_class=HTMLResponse)
async def set_account_review(
    request: Request,
    to: str = Form(""),
    replace: bool = Form(False),
    params: dict[str, str] = Depends(_posted_params),
    ids: str | None = Depends(_posted_ids),
    db: AsyncDatabase = Depends(get_database),
):
    """Confirm a selection. Posted, as hundreds of ids don't fit in an address."""
    ids = ids or ""
    plan = await _plan(db, params, to, replace, ids)
    return _confirm_page(request, plan, params, to, replace, ids)


@web_router.post("/payments/set-account")
async def set_account_apply(
    request: Request,
    to: str = Form(""),
    replace: bool = Form(False),
    fingerprint: str = Form(""),
    params: dict[str, str] = Depends(_posted_params),
    ids: str | None = Depends(_posted_ids),
    db: AsyncDatabase = Depends(get_database),
):
    plan = await _plan(db, params, to, replace, ids)
    if plan.fingerprint != fingerprint:
        return _confirm_page(request, plan, params, to, replace, ids, stale=True)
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
