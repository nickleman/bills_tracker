from datetime import datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pymongo.asynchronous.database import AsyncDatabase

from app.database import get_database
from app.models.bill import BillStatus, SortDir
from app.models.payment import PaymentCreate, PaymentMethod, PaymentSortKey
from app.services import bill_service, payment_service
from app.views import query_with, templates

# ---------------------------------------------------------------------------
# Web (HTML) routes
# ---------------------------------------------------------------------------

web_router = APIRouter(tags=["payments-web"], include_in_schema=False)


def _view_params(
    bill_id: str | None = None,
    q: str | None = None,
    sort: PaymentSortKey = PaymentSortKey.date,
    dir: SortDir = SortDir.desc,
    page: int = Query(1, ge=1),
) -> dict[str, str]:
    """The list view's state as query parameters, leaving out defaults."""
    params: dict[str, str] = {}
    if bill_id:
        params["bill_id"] = bill_id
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
        await payment_service.get_all_payments(db, bill_id=params.get("bill_id")),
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


@web_router.get("/payments/new", response_class=HTMLResponse)
async def payments_new(
    request: Request,
    bill_id: str | None = None,
    db: AsyncDatabase = Depends(get_database),
):
    bills = await bill_service.get_all_bills(db)
    due = [b for b in bills if b.status != BillStatus.paid]
    # Paid bills can be paid again: some recur without a regular schedule.
    paid = sorted(
        (b for b in bills if b.status == BillStatus.paid), key=lambda b: b.name.casefold()
    )
    return templates.TemplateResponse(
        request,
        "payments/form.html",
        {
            "due_bills": due,
            "paid_bills": paid,
            "methods": PaymentMethod,
            "preselected_bill_id": bill_id,
        },
    )


@web_router.post("/payments")
async def payments_create(
    bill_id: str = Form(...),
    amount_paid: float = Form(...),
    paid_date: str = Form(...),
    payment_method: PaymentMethod = Form(PaymentMethod.other),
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
    if await payment_service.create_payment(db, data) is None:
        raise HTTPException(status_code=404, detail="Bill not found")
    return RedirectResponse(url="/", status_code=303)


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
    db: AsyncDatabase = Depends(get_database),
):
    payments = await payment_service.get_all_payments(db, bill_id=bill_id)
    return [p.model_dump(by_alias=False) for p in payments]


@api_router.post("", status_code=201)
async def api_create_payment(data: PaymentCreate, db: AsyncDatabase = Depends(get_database)):
    payment = await payment_service.create_payment(db, data)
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
