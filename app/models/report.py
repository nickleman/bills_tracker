from datetime import date
from typing import Literal

from pydantic import BaseModel

# Temporary: Task 4 replaces these with user-managed categories.
CATEGORY_ORDER: list[str] = ["rent", "loan", "utilities", "insurance", "subscription", "other"]

CATEGORY_COLORS: dict[str, str] = {
    "rent": "#257de0",
    "loan": "#f2a600",
    "utilities": "#f47230",
    "insurance": "#00b894",
    "subscription": "#ee7fac",
    "other": "#008a17",
}


def category_label(c: str) -> str:
    return c.title()


class MonthPoint(BaseModel):
    month: date
    label: str
    paid: float
    projected: float
    is_current: bool
    is_future: bool
    paid_by_category: dict[str, float]
    projected_by_category: dict[str, float]


class CategoryRow(BaseModel):
    category: str
    label: str
    color: str
    last_month: float
    monthly_average: float
    total: float
    next_projected: float


class MonthlyReport(BaseModel):
    start: date
    end: date
    months: list[MonthPoint]
    categories: list[CategoryRow]
    has_payments: bool


class NamedAmount(BaseModel):
    name: str
    amount: float


class WeekPoint(BaseModel):
    week_start: date
    label: str
    total: float


class NamedCount(BaseModel):
    name: str
    count: int


class SummaryReport(BaseModel):
    paid_this_month: float
    paid_this_month_count: int
    last_month: float
    projected_next_month: float
    monthly_average: float
    category_totals: list[NamedAmount]
    weekly: list[WeekPoint]
    methods: list[NamedCount]
    has_payments: bool


BillSort = Literal["name", "change", "spend", "recent"]


class BillRow(BaseModel):
    id: str
    name: str
    category: str
    category_label: str
    archived: bool
    last_payment_amount: float | None
    last_payment_date: date | None
    trailing_12: float
    prior_12: float
    change_pct: int | None


class PaymentPoint(BaseModel):
    date: date
    amount: float


class RecentPayment(BaseModel):
    date: date
    amount: float
    method: str


class BillDetail(BaseModel):
    row: BillRow
    frequency: str | None
    autopay: bool
    autopay_method: str | None
    average: float | None
    highest: PaymentPoint | None
    lowest: PaymentPoint | None
    count: int
    points: list[PaymentPoint]
    recent: list[RecentPayment]
