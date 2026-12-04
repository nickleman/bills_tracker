from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlencode

from fastapi.templating import Jinja2Templates

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")


def _currency(value: float) -> str:
    return f"${value:,.2f}"


def _date_fmt(dt) -> str:
    if dt is None:
        return ""
    return dt.strftime("%b %d, %Y")


def _date_input(dt) -> str:
    """Format a datetime for use in <input type='date'>."""
    if dt is None:
        return ""
    return dt.strftime("%Y-%m-%d")


templates.env.filters["currency"] = _currency
templates.env.filters["date_fmt"] = _date_fmt
templates.env.filters["date_input"] = _date_input


def query_with(params: Mapping[str, str], **overrides: str | None) -> str:
    """Return a query string of `params` with overrides applied (None removes a key)."""
    merged: dict[str, str] = dict(params)
    for key, value in overrides.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    return "?" + urlencode(merged) if merged else ""


templates.env.globals["query_with"] = query_with  # ty: ignore[invalid-assignment]
