from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field
from app.models.base import PyObjectId


class PaymentMethod(str, Enum):
    cash = "cash"
    card = "card"
    bank_transfer = "bank_transfer"
    other = "other"


class PaymentBase(BaseModel):
    bill_id: PyObjectId = Field(..., description="ID of the bill being paid")
    amount_paid: float = Field(..., gt=0, description="Amount paid in USD")
    paid_date: datetime = Field(..., description="Date payment was made")
    payment_method: PaymentMethod = Field(PaymentMethod.other, description="Payment method used")
    notes: str | None = Field(None, max_length=500, description="Optional notes")


class PaymentCreate(PaymentBase):
    pass


class Payment(PaymentBase):
    id: PyObjectId = Field(alias="_id")
    bill_name: str | None = Field(None, description="Denormalized bill name for display")
    created_at: datetime

    model_config = {"populate_by_name": True}
