"""Match bills paid by credit card to the later payments of the card itself.

A bill paid by credit card is spent once in its own category and again when the
card's bill is paid. The offsets say how much of each card payment to leave out.
"""

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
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


def match_charges(charges: Iterable[Charge], payments: Iterable[CardPayment]) -> list[Offset]:
    """Cover charges, oldest first, with the card payments made on or after their day.

    What a payment can't cover carries forward to the next one. Charges more than
    a month before the first payment are left out: that card wasn't tracked yet.
    """
    ordered = sorted((p for p in payments if p.amount > 0), key=lambda p: p.day)
    if not ordered:
        return []
    start = ordered[0].day - relativedelta(months=1)
    waiting = deque(sorted((c for c in charges if c.day >= start), key=lambda c: c.day))
    covered = 0.0  # of the oldest waiting charge
    out: list[Offset] = []
    for payment in ordered:
        left = payment.amount
        while waiting and waiting[0].day <= payment.day and left >= _HALF_CENT:
            charge = waiting[0]
            amount = min(left, charge.amount - covered)
            if amount > 0:
                out.append(Offset(payment.day, charge.category, amount, payment.projected))
            left -= amount
            covered += amount
            if charge.amount - covered < _HALF_CENT:
                waiting.popleft()
                covered = 0.0
    return out


def net(gross: float, offset: float) -> float:
    """Gross less offset, in cents; never negative, nor a float's -0.0."""
    return max(0.0, round(gross - offset, 2)) or 0.0
