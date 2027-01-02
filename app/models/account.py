from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.models.base import PyObjectId


class AccountType(StrEnum):
    bank = "bank"
    credit_card = "credit_card"
    other = "other"

    @property
    def label(self) -> str:
        return {"bank": "Bank account", "credit_card": "Credit card", "other": "Other"}[self.value]


class AccountCreate(BaseModel):
    name: str = Field(..., description="Account name, never its number")
    type: AccountType = Field(AccountType.bank, description="Kind of account")
    notes: str | None = Field(None, max_length=500, description="Optional notes")
    card_bill_id: PyObjectId | None = Field(
        None, description="For a credit card: the bill its card company sends"
    )


class AccountUpdate(BaseModel):
    """Only the fields that were sent change; null clears notes and card_bill_id."""

    name: str | None = None
    type: AccountType | None = None
    notes: str | None = Field(None, max_length=500)
    card_bill_id: PyObjectId | None = None


class Account(AccountCreate):
    id: PyObjectId = Field(alias="_id")
    created_at: datetime
    archived_at: datetime | None = None

    model_config = {"populate_by_name": True}
