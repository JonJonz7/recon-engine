"""Data-quality checks before matching. Failing records go to quarantine with a reason; nothing is dropped silently."""
from __future__ import annotations

import datetime as dt


def validate(records, as_of: dt.date, earliest: dt.date = dt.date(2000, 1, 1), allow_negative_expected=False):
    good, quarantine, seen = [], [], {}
    for r in records:
        reason = None
        if r.record_id in seen:
            reason = f"duplicate record_id {r.record_id} (first seen at {seen[r.record_id]})"
        elif r.date > as_of:
            reason = f"date {r.date} is after the as-of date {as_of}"
        elif r.date < earliest:
            reason = f"date {r.date} is before {earliest}"
        elif r.source == "expected" and r.target < 0 and not allow_negative_expected:
            reason = "expected amount is negative"
        if reason:
            quarantine.append({"source": r.source, "raw_ref": r.raw_ref, "record_id": r.record_id, "reason": reason})
        else:
            seen[r.record_id] = r.raw_ref
            good.append(r)
    return good, quarantine
