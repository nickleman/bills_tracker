from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field, field_validator
from dateutil.relativedelta import relativedelta
from app.models.base import PyObjectId
from app.models.payment import PaymentMethod


class BillCategory(str, Enum):
    utilities = "utilities"
    rent = "rent"
    insurance = "insurance"
    subscription = "subscription"
    loan = "loan"
    other = "other"


class BillStatus(str, Enum):
    upcoming = "upcoming"
    paid = "paid"
    overdue = "overdue"


class BillSortKey(str, Enum):
    name = "name"
    category = "category"
    due = "due"
    amount = "amount"
    status = "status"


class SortDir(str, Enum):
    asc = "asc"
    desc = "desc"


class BillFrequency(str, Enum):
    weekly = "weekly"
    monthly = "monthly"
    quarterly = "quarterly"
    biannual = "biannual"
    yearly = "yearly"
    biennial = "biennial"

    def as_delta(self) -> relativedelta:
        match self:
            case BillFrequency.weekly:    return relativedelta(weeks=1)
            case BillFrequency.monthly:   return relativedelta(months=1)
            case BillFrequency.quarterly: return relativedelta(months=3)
            case BillFrequency.biannual:  return relativedelta(months=6)
            case BillFrequency.yearly:    return relativedelta(years=1)
            case BillFrequency.biennial:  return relativedelta(years=2)


class BillBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100, description="Bill name")
    amount: float = Field(..., gt=0, description="Amount due in USD")
    due_date: datetime = Field(..., description="Date the bill is due")
    category: BillCategory = Field(BillCategory.other, description="Bill category")
    status: BillStatus = Field(BillStatus.upcoming, description="Current bill status")
    recurring: bool = Field(False, description="Whether the bill repeats")
    frequency: BillFrequency | None = Field(None, description="Recurrence frequency")
    autopay: bool = Field(False, description="Whether this bill is paid automatically")
    autopay_method: PaymentMethod | None = Field(None, description="Payment method used for autopay")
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
    category: BillCategory | None = None
    status: BillStatus | None = None
    recurring: bool | None = None
    frequency: BillFrequency | None = None
    autopay: bool | None = None
    autopay_method: PaymentMethod | None = None
    notes: str | None = Field(None, max_length=500)


class Bill(BillBase):
    id: PyObjectId = Field(alias="_id")
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None = None

    model_config = {"populate_by_name": True}
