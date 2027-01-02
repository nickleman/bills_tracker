from datetime import datetime
from enum import StrEnum

from dateutil.relativedelta import relativedelta
from pydantic import BaseModel, Field, field_validator

from app.models.base import PyObjectId
from app.models.payment import PaymentMethod


class BillStatus(StrEnum):
    upcoming = "upcoming"
    paid = "paid"
    overdue = "overdue"


class BillSortKey(StrEnum):
    name = "name"
    category = "category"
    due = "due"
    amount = "amount"
    status = "status"


class SortDir(StrEnum):
    asc = "asc"
    desc = "desc"


class BillFrequency(StrEnum):
    weekly = "weekly"
    monthly = "monthly"
    quarterly = "quarterly"
    biannual = "biannual"
    yearly = "yearly"
    biennial = "biennial"

    def as_delta(self) -> relativedelta:
        match self:
            case BillFrequency.weekly:
                return relativedelta(weeks=1)
            case BillFrequency.monthly:
                return relativedelta(months=1)
            case BillFrequency.quarterly:
                return relativedelta(months=3)
            case BillFrequency.biannual:
                return relativedelta(months=6)
            case BillFrequency.yearly:
                return relativedelta(years=1)
            case BillFrequency.biennial:
                return relativedelta(years=2)


class BillBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100, description="Bill name")
    amount: float = Field(..., gt=0, description="Amount due in USD")
    due_date: datetime = Field(..., description="Date the bill is due")
    category: str = Field("other", description="Bill category key")
    status: BillStatus = Field(BillStatus.upcoming, description="Current bill status")
    recurring: bool = Field(False, description="Whether the bill repeats")
    frequency: BillFrequency | None = Field(None, description="Recurrence frequency")
    autopay: bool = Field(False, description="Whether this bill is paid automatically")
    autopay_method: PaymentMethod | None = Field(
        None, description="Method this is usually paid by, with or without autopay"
    )
    account_id: PyObjectId | None = Field(None, description="Account this is usually paid from")
    notes: str | None = Field(None, max_length=500, description="Optional notes")

    @field_validator("frequency")
    @classmethod
    def frequency_required_if_recurring(cls, v: BillFrequency | None, info) -> BillFrequency | None:
        if info.data.get("recurring") and v is None:
            raise ValueError("frequency is required when recurring is True")
        return v


class BillCreate(BillBase):
    pass


class BillUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    amount: float | None = Field(None, gt=0)
    due_date: datetime | None = None
    category: str | None = None
    status: BillStatus | None = None
    recurring: bool | None = None
    frequency: BillFrequency | None = None
    autopay: bool | None = None
    autopay_method: PaymentMethod | None = None  # null clears it; leave it out to keep it
    account_id: PyObjectId | None = None  # null clears it; leave it out to keep it
    notes: str | None = Field(None, max_length=500)  # null clears it


class Bill(BillBase):
    id: PyObjectId = Field(alias="_id")
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None = None

    model_config = {"populate_by_name": True}
