"""Matching credit card charges to the card payments that cover them."""

from datetime import date

import pytest

from app.services.card_offsets import CardPayment, Charge, Offset, match_charges, net


def d(month: int, day: int) -> date:
    return date(2026, month, day)


def charge(month: int, day: int, amount: float, category: str) -> Charge:
    return Charge(d(month, day), amount, category)


def pay(month: int, day: int, amount: float, projected: bool = False) -> CardPayment:
    return CardPayment(d(month, day), amount, projected)


def off(month: int, day: int, category: str, amount: float) -> Offset:
    return Offset(d(month, day), category, amount, False)


def test_earlier_charge_reduces_payment() -> None:
    got = match_charges([charge(3, 20, 120, "utilities")], [pay(4, 5, 500)])
    assert got == [off(4, 5, "utilities", 120)]


def test_same_day_charge_counts() -> None:
    got = match_charges([charge(4, 5, 20, "utilities")], [pay(4, 5, 50)])
    assert got == [off(4, 5, "utilities", 20)]


def test_later_charge_waits() -> None:
    got = match_charges([charge(3, 20, 30, "utilities")], [pay(4, 5, 100), pay(3, 5, 100)])
    assert got == [off(4, 5, "utilities", 30)]


def test_remainder_carries_forward() -> None:
    got = match_charges(
        [charge(3, 1, 1200, "insurance")], [pay(3, 10, 500), pay(4, 10, 500), pay(5, 10, 500)]
    )
    assert got == [
        off(3, 10, "insurance", 500),
        off(4, 10, "insurance", 500),
        off(5, 10, "insurance", 200),
    ]


def test_oldest_charge_first() -> None:
    got = match_charges([charge(3, 2, 60, "medical"), charge(3, 1, 60, "rent")], [pay(3, 10, 80)])
    assert got == [off(3, 10, "rent", 60), off(3, 10, "medical", 20)]


def test_old_charges_ignored() -> None:
    got = match_charges([charge(2, 9, 70, "rent"), charge(2, 10, 30, "medical")], [pay(3, 10, 500)])
    assert got == [off(3, 10, "medical", 30)]


def test_no_payments() -> None:
    assert match_charges([charge(3, 1, 50, "rent")], []) == []


def test_projected_flag_follows_payment() -> None:
    got = match_charges([charge(3, 1, 50, "rent")], [pay(3, 10, 80, projected=True)])
    assert got == [Offset(d(3, 10), "rent", 50, True)]


def test_zero_payment_does_not_set_start() -> None:
    assert match_charges([charge(1, 5, 70, "rent")], [pay(1, 10, 0), pay(3, 10, 100)]) == []


def test_cents_leave_no_sliver_behind() -> None:
    charges = [charge(3, 1, 0.1, "rent"), charge(3, 1, 0.2, "medical")]
    got = match_charges(charges, [pay(3, 10, 0.3), pay(4, 10, 5)])
    assert [(o.day, o.category) for o in got] == [(d(3, 10), "rent"), (d(3, 10), "medical")]
    assert sum(o.amount for o in got) == pytest.approx(0.3)


def test_net_never_negative() -> None:
    assert str(net(0.3, 0.1 + 0.2)) == "0.0"
    assert net(500, 120) == 380


def test_actual_payment_skips_projected_charge() -> None:
    expected = Charge(d(3, 1), 80, "utilities", projected=True)
    got = match_charges(
        [expected, charge(3, 2, 30, "rent")], [pay(3, 10, 500), pay(4, 10, 500, projected=True)]
    )
    assert got == [off(3, 10, "rent", 30), Offset(d(4, 10), "utilities", 80, True)]


def test_projected_payment_covers_what_actual_ones_left() -> None:
    got = match_charges([charge(3, 1, 120, "rent")], [pay(3, 10, 100), pay(4, 10, 500, True)])
    assert got == [off(3, 10, "rent", 100), Offset(d(4, 10), "rent", 20, True)]
