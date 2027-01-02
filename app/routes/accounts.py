from dataclasses import asdict
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import ValidationError
from pymongo.asynchronous.database import AsyncDatabase

from app.database import get_database
from app.models.account import Account, AccountCreate, AccountType, AccountUpdate
from app.models.bill import BillUpdate
from app.models.payment import PaymentMethod
from app.routes.reports import get_today
from app.services import account_service, bill_service
from app.services.account_report_service import get_account_report
from app.services.account_service import AccountError, Usage
from app.services.card_offsets import CREDIT_CARD_KEY
from app.views import templates

_STATUS: dict[str, int] = {"not_found": 404, "duplicate": 409, "in_use": 409, "conflict": 409}


def account_http_error(err: AccountError) -> HTTPException:
    return HTTPException(status_code=_STATUS.get(err.code, 422), detail=err.message)


async def _require_account(db: AsyncDatabase, account_id: str) -> Account:
    account = await account_service.get_account(db, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    return account


# ---------------------------------------------------------------------------
# Web (HTML) routes
# ---------------------------------------------------------------------------

web_router = APIRouter(tags=["accounts-web"], include_in_schema=False)


async def _form_page(
    request: Request,
    db: AsyncDatabase,
    values: dict[str, Any],
    account: Account | None = None,
    error: str | None = None,
) -> Response:
    bills = await bill_service.get_all_bills(db) + await bill_service.get_all_bills(
        db, archived=True
    )
    # A linked bill stays on offer after it moves to another category.
    linked = account.card_bill_id if account else None
    card_bills = [b for b in bills if b.category == CREDIT_CARD_KEY or b.id == linked]
    return templates.TemplateResponse(
        request,
        "accounts/form.html",
        {
            "account": account,
            "values": values,
            "types": AccountType,
            "card_bills": sorted(card_bills, key=lambda b: b.name.casefold()),
            "error_message": error,
        },
        status_code=422 if error else 200,
    )


def _form_values(
    name: str = Form(""),
    type: AccountType = Form(AccountType.bank),
    notes: str = Form(""),
    card_bill_id: str = Form(""),
) -> dict[str, Any]:
    return {
        "name": name,
        "type": type,
        "notes": notes or None,
        "card_bill_id": card_bill_id or None,
    }


def _validation_message(exc: ValidationError) -> str:
    if exc.errors()[0]["loc"] == ("notes",):
        return "Notes can be up to 500 characters."
    return "Check the details and try again."


@web_router.get("/accounts", response_class=HTMLResponse)
async def accounts_list(
    request: Request, archived: bool = False, db: AsyncDatabase = Depends(get_database)
):
    usage = await account_service.usage(db)
    accounts = await account_service.list_accounts(db, archived=archived)
    response = templates.TemplateResponse(
        request,
        "accounts/list.html",
        {
            "rows": [(a, usage.get(a.id, Usage())) for a in accounts],
            "archived_view": archived,
        },
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@web_router.get("/accounts/new", response_class=HTMLResponse)
async def accounts_new(request: Request, db: AsyncDatabase = Depends(get_database)):
    return await _form_page(request, db, {"type": AccountType.bank})


@web_router.post("/accounts")
async def accounts_create(
    request: Request,
    values: dict[str, Any] = Depends(_form_values),
    db: AsyncDatabase = Depends(get_database),
):
    try:
        await account_service.create_account(db, AccountCreate(**values))
    except ValidationError as exc:
        return await _form_page(request, db, values, error=_validation_message(exc))
    except AccountError as err:
        return await _form_page(request, db, values, error=err.message)
    return RedirectResponse(url="/accounts", status_code=303)


@web_router.get("/accounts/{account_id}", response_class=HTMLResponse)
async def accounts_detail(
    request: Request,
    account_id: str,
    error: str | None = None,
    db: AsyncDatabase = Depends(get_database),
    today: date = Depends(get_today),
):
    account = await _require_account(db, account_id)
    report = await get_account_report(db, account, today)
    card_bill = (
        await bill_service.get_bill(db, account.card_bill_id) if account.card_bill_id else None
    )
    pays_card = (
        await account_service.get_account(db, card_bill.account_id)
        if card_bill and card_bill.account_id
        else None
    )
    response = templates.TemplateResponse(
        request,
        "accounts/detail.html",
        {
            "account": account,
            "report": report,
            "card_bill": card_bill,
            "pays_card": pays_card,
            "monthly": {
                "months": [asdict(m) for m in report.months],
                "has_payments": any(m.paid or m.projected for m in report.months),
            },
            "error_message": account_service.MESSAGES.get(error or ""),
        },
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@web_router.post("/accounts/{account_id}/bills/{bill_id}")
async def accounts_set_usual(
    account_id: str,
    bill_id: str,
    method: PaymentMethod | None = Form(None),
    db: AsyncDatabase = Depends(get_database),
):
    """Make this the bill's usual account, and `method` its usual payment method."""
    account = await _require_account(db, account_id)
    url = f"/accounts/{account_id}"
    try:
        data = BillUpdate(account_id=account.id)
        if method:
            data.autopay_method = method
        bill = await bill_service.update_bill(db, bill_id, data)
    except AccountError as err:
        return RedirectResponse(url=f"{url}?error={err.code}", status_code=303)
    if bill is None:
        raise HTTPException(status_code=404, detail="Bill not found")
    return RedirectResponse(url=url, status_code=303)


@web_router.get("/accounts/{account_id}/edit", response_class=HTMLResponse)
async def accounts_edit_form(
    request: Request, account_id: str, db: AsyncDatabase = Depends(get_database)
):
    account = await _require_account(db, account_id)
    return await _form_page(request, db, account.model_dump(), account)


@web_router.post("/accounts/{account_id}/edit")
async def accounts_update(
    request: Request,
    account_id: str,
    values: dict[str, Any] = Depends(_form_values),
    db: AsyncDatabase = Depends(get_database),
):
    account = await _require_account(db, account_id)
    try:
        await account_service.update_account(db, account_id, AccountUpdate(**values))
    except ValidationError as exc:
        return await _form_page(request, db, values, account, _validation_message(exc))
    except AccountError as err:
        return await _form_page(request, db, values, account, err.message)
    return RedirectResponse(url="/accounts", status_code=303)


@web_router.post("/accounts/{account_id}/archive")
async def accounts_archive(account_id: str, db: AsyncDatabase = Depends(get_database)):
    await _require_account(db, account_id)
    await account_service.set_archived(db, account_id, True)
    return RedirectResponse(url="/accounts", status_code=303)


@web_router.post("/accounts/{account_id}/unarchive")
async def accounts_unarchive(account_id: str, db: AsyncDatabase = Depends(get_database)):
    await _require_account(db, account_id)
    await account_service.set_archived(db, account_id, False)
    return RedirectResponse(url="/accounts", status_code=303)


@web_router.post("/accounts/{account_id}/delete")
async def accounts_delete(account_id: str, db: AsyncDatabase = Depends(get_database)):
    try:
        await account_service.delete_account(db, account_id)
    except AccountError as err:
        raise account_http_error(err) from None
    return RedirectResponse(url="/accounts", status_code=303)


# ---------------------------------------------------------------------------
# JSON API routes
# ---------------------------------------------------------------------------

api_router = APIRouter(prefix="/accounts", tags=["accounts-api"])


async def _payload(
    db: AsyncDatabase, account: Account, usage: dict[str, Usage] | None = None
) -> dict[str, Any]:
    if usage is None:
        usage = await account_service.usage(db)
    used = usage.get(account.id, Usage())
    return {
        **account.model_dump(),
        "active_bills": used.active_bills,
        "last_paid": used.last_paid,
    }


@api_router.get("")
async def api_list_accounts(archived: bool = False, db: AsyncDatabase = Depends(get_database)):
    accounts = await account_service.list_accounts(db, archived=archived)
    usage = await account_service.usage(db)
    return [await _payload(db, a, usage) for a in accounts]


@api_router.post("", status_code=201)
async def api_create_account(data: AccountCreate, db: AsyncDatabase = Depends(get_database)):
    try:
        account = await account_service.create_account(db, data)
    except AccountError as err:
        raise account_http_error(err) from None
    return await _payload(db, account)


@api_router.get("/{account_id}")
async def api_get_account(account_id: str, db: AsyncDatabase = Depends(get_database)):
    return await _payload(db, await _require_account(db, account_id))


@api_router.patch("/{account_id}")
async def api_update_account(
    account_id: str, data: AccountUpdate, db: AsyncDatabase = Depends(get_database)
):
    try:
        account = await account_service.update_account(db, account_id, data)
    except AccountError as err:
        raise account_http_error(err) from None
    return await _payload(db, account)


@api_router.post("/{account_id}/archive")
async def api_archive_account(account_id: str, db: AsyncDatabase = Depends(get_database)):
    await _require_account(db, account_id)
    return await _payload(db, await account_service.set_archived(db, account_id, True))


@api_router.post("/{account_id}/unarchive")
async def api_unarchive_account(account_id: str, db: AsyncDatabase = Depends(get_database)):
    await _require_account(db, account_id)
    return await _payload(db, await account_service.set_archived(db, account_id, False))


@api_router.delete("/{account_id}", status_code=204)
async def api_delete_account(account_id: str, db: AsyncDatabase = Depends(get_database)):
    try:
        await account_service.delete_account(db, account_id)
    except AccountError as err:
        raise account_http_error(err) from None
