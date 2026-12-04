from datetime import date

from pydantic import BaseModel

from app.models.bill import BillCategory

CATEGORY_ORDER: list[BillCategory] = [
    BillCategory.rent,
    BillCategory.loan,
    BillCategory.utilities,
    BillCategory.insurance,
    BillCategory.subscription,
    BillCategory.other,
]

CATEGORY_COLORS: dict[BillCategory, str] = {
    BillCategory.rent: "#257de0",
    BillCategory.loan: "#f2a600",
    BillCategory.utilities: "#f47230",
    BillCategory.insurance: "#00b894",
    BillCategory.subscription: "#ee7fac",
    BillCategory.other: "#008a17",
}


def category_label(c: BillCategory) -> str:
    return c.value.title()


class MonthPoint(BaseModel):
    month: date
    label: str
    paid: float
    projected: float
    is_current: bool
    is_future: bool
    paid_by_category: dict[BillCategory, float]
    projected_by_category: dict[BillCategory, float]


class CategoryRow(BaseModel):
    category: BillCategory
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
