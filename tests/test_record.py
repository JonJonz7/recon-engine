from decimal import Decimal

import pytest
from helpers import D, exp, rec

from recon.money import money, within_tolerance
from recon.record import Record, RecordError


def test_valid_record_and_settled_includes_other_party():
    r = rec("a1", amount="70.00", other="25.00")
    assert r.settled == Decimal("95.00")


def test_required_keys():
    with pytest.raises(RecordError, match="party"):
        rec("a1", amount="1.00", party=" ")


def test_float_money_refused():
    with pytest.raises(RecordError, match="Decimal"):
        Record(record_id="x", source="actual", party="p", item_code="i", date=D, amount=1.5)
    with pytest.raises(TypeError):
        money(1.5)


def test_sides_need_their_amounts():
    with pytest.raises(RecordError, match="actual records need amount"):
        rec("a1")
    with pytest.raises(RecordError, match="expected records"):
        rec("e1", source="expected")
    assert exp("e1", "10.00").target == Decimal("10.00")


def test_units_and_currency():
    with pytest.raises(RecordError, match="units"):
        Record(record_id="x", source="actual", party="p", item_code="i", date=D, amount=Decimal(1), units=Decimal(0))
    with pytest.raises(RecordError, match="currency"):
        Record(record_id="x", source="actual", party="p", item_code="i", date=D, amount=Decimal(1), currency="US")


def test_money_parsing():
    assert money("$1,234.565") == Decimal("1234.57")
    assert money("(12.50)") == Decimal("-12.50")
    with pytest.raises(ValueError):
        money("abc")


def test_tolerance_boundary_is_inclusive():
    t = Decimal("100.00")
    assert within_tolerance(Decimal("99.00"), t, Decimal("1.00"), Decimal("0.01"))      # exactly on the limit
    assert not within_tolerance(Decimal("98.99"), t, Decimal("1.00"), Decimal("0.01"))
    assert within_tolerance(Decimal("990.00"), Decimal("1000.00"), Decimal("1.00"), Decimal("0.01"))  # percent wins
