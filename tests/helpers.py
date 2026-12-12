import datetime as dt
from decimal import Decimal

from recon.config import Config
from recon.record import Record

D = dt.date(2026, 3, 1)


def rec(rid, source="actual", amount=None, expected=None, party="p", item="99213", date=D, group=None, ref=None, codes=(), other="0.00"):
    return Record(record_id=rid, source=source, party=party, item_code=item, date=date,
                  amount=Decimal(amount) if amount is not None else None,
                  expected_amount=Decimal(expected) if expected is not None else None,
                  other_party_amount=Decimal(other), group_key=group, reference_id=ref, reason_codes=tuple(codes))


def exp(rid, target, **kw):
    return rec(rid, source="expected", expected=target, **kw)


def cfg(**match):
    m = {"keys": ["party", "item_code"], "amount_tolerance": {"absolute": "1.00", "percent": "0.01"}, **match}
    return Config.model_validate({"industry": "t", "inputs": {
        "expected": {"file": "e.csv", "map": {"record_id": "id"}},
        "actual": {"file": "a.csv", "map": {"record_id": "id"}}},
        "match": m, "classify": {"non_denial_codes": ["CO-45", "PR-"]}})
