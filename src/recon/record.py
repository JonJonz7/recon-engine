"""The common record every source is normalized into. Core logic reads only these fields."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field, fields
from decimal import Decimal

SOURCES = ("expected", "actual")
MONEY_FIELDS = ("amount", "expected_amount", "other_party_amount")


class RecordError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Record:
    record_id: str
    source: str
    party: str
    item_code: str
    date: dt.date
    amount: Decimal | None = None             # actual side: what was paid/charged
    expected_amount: Decimal | None = None    # expected side: what the actual should be
    units: Decimal = Decimal(1)
    other_party_amount: Decimal = Decimal("0.00")  # legitimately owed by someone else (e.g. patient copay)
    currency: str = "USD"
    group_key: str | None = None              # claim, invoice, or batch
    reference_id: str | None = None           # trace / claim-line / payout id; pass 0 matches on it
    reason_codes: tuple[str, ...] = ()        # e.g. CO-45, PR-3, CO-197
    settle_date: dt.date | None = None        # when the money actually moved (835 BPR16, payout date)
    raw_ref: str = ""                         # file:row, for drill-through
    extra: dict = field(default_factory=dict, compare=False, hash=False)

    def __post_init__(self):
        for name in ("record_id", "party", "item_code"):
            v = getattr(self, name)
            if not isinstance(v, str) or not v.strip():
                raise RecordError(f"{name} is required")
        if self.source not in SOURCES:
            raise RecordError(f"source must be one of {SOURCES}, got {self.source!r}")
        if not isinstance(self.date, dt.date):
            raise RecordError("date must be a datetime.date")
        for name in (*MONEY_FIELDS, "units"):
            v = getattr(self, name)
            if v is not None and not isinstance(v, Decimal):
                raise RecordError(f"{name} must be Decimal, got {type(v).__name__}")
        if self.source == "actual" and self.amount is None:
            raise RecordError("actual records need amount")
        if self.source == "expected" and self.target is None:
            raise RecordError("expected records need expected_amount or amount")
        if self.units <= 0:
            raise RecordError("units must be positive")
        if len(self.currency) != 3:
            raise RecordError("currency must be a 3-letter code")
        if self.settle_date is not None and not isinstance(self.settle_date, dt.date):
            raise RecordError("settle_date must be a datetime.date")
        if not isinstance(self.reason_codes, tuple):
            raise RecordError("reason_codes must be a tuple")

    @property
    def target(self) -> Decimal | None:
        """Expected side: the amount the actual side should total."""
        return self.expected_amount if self.expected_amount is not None else self.amount

    @property
    def settled(self) -> Decimal:
        """Actual side: amount plus what another party legitimately owes."""
        return self.amount + self.other_party_amount


RECORD_FIELDS = {f.name for f in fields(Record)} - {"source", "raw_ref", "extra"}
