from pathlib import Path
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
