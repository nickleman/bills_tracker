from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.models.base import PyObjectId


class PaymentMethod(StrEnum):
    cash = "cash"
    card = "card"
    debit_card = "debit_card"
    check = "check"
    bank_transfer = "bank_transfer"
    paypal_venmo = "paypal_venmo"
    other = "other"

    @property
    def label(self) -> str:
        return {
            "cash": "Cash",
            "card": "Credit Card",
            "debit_card": "Debit Card",
            "check": "Check",
            "bank_transfer": "Bank Transfer",
            "paypal_venmo": "PayPal/Venmo",
            "other": "Other",
        }[self.value]


class PaymentSortKey(StrEnum):
    bill = "bill"
    date = "date"
    amount = "amount"
    method = "method"


class PaymentBase(BaseModel):
    bill_id: PyObjectId = Field(..., description="ID of the bill being paid")
    amount_paid: float = Field(..., ge=0, description="Amount paid in USD")
    paid_date: datetime = Field(..., description="Date payment was made")
    payment_method: PaymentMethod = Field(PaymentMethod.other, description="Payment method used")
    account_id: PyObjectId | None = Field(None, description="Account this was paid from")
    notes: str | None = Field(None, max_length=500, description="Optional notes")


class PaymentCreate(PaymentBase):
    pass


class Payment(PaymentBase):
    id: PyObjectId = Field(alias="_id")
    bill_name: str | None = Field(None, description="Denormalized bill name for display")
    account_name: str | None = Field(None, description="Account name for display")
    created_at: datetime

    model_config = {"populate_by_name": True}
