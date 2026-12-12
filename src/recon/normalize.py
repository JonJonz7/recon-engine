"""Normalize source rows into Records using the config's column map. Bad rows are quarantined."""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal, InvalidOperation

from .config import Side
from .money import money
from .record import MONEY_FIELDS, Record, RecordError

KEY_FIELDS = ("party", "item_code", "group_key", "reference_id")


def clean_key(v: str) -> str:
    """Trim, lowercase, and drop an Excel '.0' suffix so 99214.0 == 99214."""
    v = v.strip().lower()
    return v[:-2] if re.fullmatch(r"\d+\.0", v) else v


def _get(row: dict, col: str | list[str]) -> str | None:
    if isinstance(col, list):
        parts = [(row.get(c) or "").strip() for c in col]
        return None if any(p == "" for p in parts) else ":".join(parts)
    v = (row.get(col) or "").strip()
    return v or None


def normalize(rows, side: Side, source: str, label: str, date_format: str, rates: dict | None = None):
    """Returns (records, quarantine). rates maps a key tuple -> rate (Decimal) when the side uses a rate table."""
    records, quarantine = [], []
    mapped = {c for col in side.map.values() for c in ([col] if isinstance(col, str) else col)}
    for row in rows:
        raw_ref = f"{label}:{row['_row']}"
        try:
            kw = {}
            for fld, col in side.map.items():
                v = _get(row, col)
                if v is None:
                    continue
                if fld in MONEY_FIELDS:
                    kw[fld] = money(v)
                elif fld == "units":
                    kw[fld] = Decimal(v)
                elif fld == "date":
                    kw[fld] = dt.datetime.strptime(v, date_format).date()
                elif fld == "reason_codes":
                    kw[fld] = tuple(c.upper() for c in re.split(r"[;,\s]+", v) if c)
                elif fld in KEY_FIELDS:
                    kw[fld] = clean_key(v)
                elif fld == "record_id":
                    kw[fld] = clean_key(v) if v.endswith(".0") else v
                else:
                    kw[fld] = v
            if side.rate_table and "expected_amount" not in kw:
                key = tuple(kw.get(f) for f in side.rate_table.keys)
                if key not in rates:
                    raise RecordError(f"no rate for {dict(zip(side.rate_table.keys, key))}")
                kw["expected_amount"] = money(rates[key] * kw.get("units", Decimal(1)))
            if "date" not in kw:
                raise RecordError("date is required")
            extra = {k: v for k, v in row.items() if k not in mapped and k != "_row"}
            records.append(Record(source=source, raw_ref=raw_ref, extra=extra, **kw))
        except (RecordError, ValueError, TypeError, InvalidOperation) as e:
            quarantine.append({"source": source, "raw_ref": raw_ref,
                               "record_id": (row.get(side.map["record_id"]) or "") if isinstance(side.map["record_id"], str) else "",
                               "reason": str(e) or type(e).__name__})
    return records, quarantine


def load_rates(rows, rt) -> dict:
    out = {}
    for row in rows:
        key = tuple(clean_key(row[col]) for col in rt.keys.values())
        out[key] = Decimal(row[rt.rate_column].strip())
    return out
