"""Match bills paid by credit card to the later payments of the card itself.

A bill paid by credit card is spent once in its own category and again when the
card's bill is paid. The offsets say how much of each card payment to leave out.
"""

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date

from dateutil.relativedelta import relativedelta

CREDIT_CARD_KEY = "credit_card"

_HALF_CENT = 0.005


@dataclass(frozen=True)
class Charge:
    """A bill outside the Credit Card category, paid by credit card."""

    day: date
    amount: float
    category: str
    projected: bool = False


@dataclass(frozen=True)
class CardPayment:
    """A payment on a bill in the Credit Card category."""

    day: date
    amount: float
    projected: bool = False


@dataclass(frozen=True)
class Offset:
    """The part of a card payment that covers charges from one category."""

    day: date
    category: str
    amount: float
    projected: bool


def _cover(charges: list[Charge], payments: list[CardPayment]) -> tuple[list[Offset], list[Charge]]:
    """Offsets for the payments, and the charges (or parts of them) left uncovered."""
    waiting = deque(sorted(charges, key=lambda c: c.day))
    out: list[Offset] = []
    for payment in sorted(payments, key=lambda p: p.day):
        left = payment.amount
        while waiting and waiting[0].day <= payment.day and left >= _HALF_CENT:
            charge = waiting.popleft()
            amount = min(left, charge.amount)
            if amount > 0:
                out.append(Offset(payment.day, charge.category, amount, payment.projected))
            left -= amount
            if charge.amount - amount >= _HALF_CENT:
                waiting.appendleft(replace(charge, amount=charge.amount - amount))
    return out, list(waiting)


def match_charges(charges: Iterable[Charge], payments: Iterable[CardPayment]) -> list[Offset]:
    """Cover charges, oldest first, with the card payments made on or after their day.

    What a payment can't cover carries forward to the next one. A payment already
    made never covers a charge that is only expected. Charges more than a month
    before the first payment are left out: that card wasn't tracked yet.
    """
    payments = [p for p in payments if p.amount > 0]
    if not payments:
        return []
    start = min(p.day for p in payments) - relativedelta(months=1)
    charges = [c for c in charges if c.day >= start]
    made, left = _cover(
        [c for c in charges if not c.projected], [p for p in payments if not p.projected]
    )
    expected, _ = _cover(
        left + [c for c in charges if c.projected], [p for p in payments if p.projected]
    )
    return made + expected


def net(gross: float, offset: float) -> float:
    """Gross less offset, in cents; never negative, nor a float's -0.0."""
    return max(0.0, round(gross - offset, 2)) or 0.0
