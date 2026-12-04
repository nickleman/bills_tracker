from datetime import datetime
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pymongo.asynchronous.database import AsyncDatabase

from app.database import get_database
from app.models.payment import PaymentCreate, PaymentMethod
from app.models.bill import BillStatus
from app.services import payment_service, bill_service
from app.views import templates

# ---------------------------------------------------------------------------
# Web (HTML) routes
# ---------------------------------------------------------------------------

web_router = APIRouter(tags=["payments-web"])


@web_router.get("/payments", response_class=HTMLResponse)
async def payments_list(
    request: Request,
    bill_id: str | None = None,
    db: AsyncDatabase = Depends(get_database),
):
    payments = await payment_service.get_all_payments(db, bill_id=bill_id)
    return templates.TemplateResponse(
        request,
        "payments/list.html",
        {"payments": payments},
    )


@web_router.get("/payments/new", response_class=HTMLResponse)
async def payments_new(
    request: Request,
    bill_id: str | None = None,
    db: AsyncDatabase = Depends(get_database),
):
    bills = await bill_service.get_all_bills(db, status=BillStatus.upcoming)
    return templates.TemplateResponse(
        request,
        "payments/form.html",
        {
            "bills": bills,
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
async def payments_delete(payment_id: str, db: AsyncDatabase = Depends(get_database)):
    if not await payment_service.delete_payment(db, payment_id):
        raise HTTPException(status_code=404, detail="Payment not found")
    return RedirectResponse(url="/payments", status_code=303)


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
async def api_create_payment(
    data: PaymentCreate, db: AsyncDatabase = Depends(get_database)
):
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
async def api_delete_payment(
    payment_id: str, db: AsyncDatabase = Depends(get_database)
):
    if not await payment_service.delete_payment(db, payment_id):
        raise HTTPException(status_code=404, detail="Payment not found")
