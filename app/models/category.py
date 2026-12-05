from datetime import datetime

from pydantic import BaseModel

PALETTE: list[str] = [
    "#257de0",
    "#f47230",
    "#00b894",
    "#f2a600",
    "#ee7fac",
    "#008a17",
    "#6a4ce2",
    "#ec4647",
]

OTHER_KEY = "other"


class Category(BaseModel):
    key: str
    name: str
    color: str
    created_at: datetime


class CategoryCreate(BaseModel):
    name: str
    color: str | None = None


class CategoryUpdate(BaseModel):
    name: str | None = None
    color: str | None = None


class MergeRequest(BaseModel):
    into: str


class CategoryNames(dict[str, str]):
    """key -> display name; unknown keys resolve to the Other category's name."""

    def __missing__(self, key: str) -> str:
        return self.get(OTHER_KEY, "Other")
