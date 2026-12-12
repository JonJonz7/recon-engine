"""Normalize source rows into Records using the config. Out-of-scope rows are excluded and counted;
bad rows are quarantined with a reason."""
from __future__ import annotations

import csv
import datetime as dt
import re
import sys
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from .config import Side
from .money import money
from .record import MONEY_FIELDS, Record, RecordError

KEY_FIELDS = ("party", "item_code", "group_key", "reference_id")
DATE_FIELDS = ("date", "settle_date")


def clean_key(v: str) -> str:
    """Trim, lowercase, collapse spaces, and drop an Excel '.0' suffix so 99214.0 == 99214."""
    v = " ".join(v.split()).lower()
    return v[:-2] if re.fullmatch(r"\d+\.0", v) else v


class Prep:
    """Per-side cleaning: cleaners, key cleanup, aliases, dates, exclusions."""

    def __init__(self, side: Side, cfg):
        self.side = side
        self.formats = side.date_formats or cfg.date_formats
        self.cleaners = {f: [(c, re.compile(c.regex_sub[0], re.I) if c.regex_sub else
                              re.compile(c.regex_extract, re.I) if c.regex_extract else None) for c in cs]
                         for f, cs in side.clean.items()}
        self.aliases = {}
        for fld, rel in side.aliases.items():
            with open(cfg.path(rel), newline="", encoding="utf-8-sig") as fh:
                self.aliases[fld] = {clean_key(r["raw"]): sys.intern(r["canonical"].strip().lower()) for r in csv.DictReader(fh)}
        self.excludes = [(x.column, {clean_key(v) for v in (x.equals or [])}, x.blank,
                          re.compile(x.pattern, re.I) if x.pattern else None) for x in side.exclude]
        self.excluded = 0

    def value(self, fld: str, v: str | None) -> str | None:
        if v is None:
            return None
        for c, rx in self.cleaners.get(fld, ()):
            if c.regex_sub:
                v = rx.sub(c.regex_sub[1], v)
            elif c.regex_extract:
                m = rx.search(v)
                v = (next((g for g in m.groups() if g), "") if m.groups() else m.group(0)) if m else ""
            else:
                v = v.zfill(c.zfill)
            v = v.strip()
            if not v:
                return None
        if fld in KEY_FIELDS:
            v = clean_key(v)
            if fld in self.aliases:
                if v not in self.aliases[fld]:
                    raise RecordError(f"unknown {fld} {v!r}: add it to the alias file")
                v = self.aliases[fld][v]
            return sys.intern(v)
        return v

    def date(self, v: str) -> dt.date:
        for f in self.formats:
            try:
                return dt.datetime.strptime(v, f).date()
            except ValueError:
                continue
        raise RecordError(f"date {v!r} matches none of {self.formats}")

    def excluded_row(self, row) -> bool:
        for col, values, blank, rx in self.excludes:
            raw = (row.get(col) or "").strip()
            if (blank and not raw) or (values and clean_key(raw) in values) or (rx and rx.search(raw)):
                self.excluded += 1
                return True
        return False


def _get(row: dict, col: str | list[str]) -> str | None:
    if isinstance(col, list):
        parts = [(row.get(c) or "").strip() for c in col]
        return None if any(p == "" for p in parts) else ":".join(parts)
    if col.startswith("="):
        return col[1:]
    v = (row.get(col) or "").strip()
    return v or None


def load_rates(rows, rt, prep: Prep) -> dict:
    """key tuple -> list of (effective_from, effective_to, rate)."""
    out = defaultdict(list)
    for row in rows:
        key = tuple(prep.value(fld, row[col]) for fld, col in rt.keys.items())
        start = prep.date(row[rt.effective_from]) if rt.effective_from and row.get(rt.effective_from) else dt.date.min
        end = prep.date(row[rt.effective_to]) if rt.effective_to and row.get(rt.effective_to) else dt.date.max
        out[key].append((start, end, Decimal(row[rt.rate_column].strip())))
    return out


def _rate(rates, key, on: dt.date):
    for start, end, r in rates.get(key, ()):
        if start <= on <= end:
            return r
    return None


def normalize(rows, side: Side, source: str, label: str, prep: Prep, rates: dict | None = None):
    """Returns (records, quarantine)."""
    records, quarantine = [], []
    rid_col = side.map["record_id"]
    keep = side.keep_columns
    for row in rows:
        raw_ref = f"{label}:{row['_row']}"
        if prep.excluded_row(row):
            continue
        try:
            kw = {}
            for fld, col in side.map.items():
                v = prep.value(fld, _get(row, col))
                if v is None:
                    continue
                if fld in MONEY_FIELDS:
                    kw[fld] = money(v)
                elif fld == "units":
                    kw[fld] = Decimal(v)
                elif fld in DATE_FIELDS:
                    kw[fld] = prep.date(v)
                elif fld == "reason_codes":
                    kw[fld] = tuple(c.upper() for c in re.split(r"[;,\s]+", v) if c)
                else:
                    kw[fld] = v
            if "date" not in kw:
                raise RecordError("date is required")
            if side.rate_table and "expected_amount" not in kw:
                key = tuple(kw.get(f) for f in side.rate_table.keys)
                r = _rate(rates, key, kw["date"])
                if r is None:
                    raise RecordError(f"no rate for {dict(zip(side.rate_table.keys, key))} on {kw['date']}")
                kw["expected_amount"] = money(r * kw.get("units", Decimal(1)))
            extra = {k: row[k] for k in keep if k in row}
            records.append(Record(source=source, raw_ref=raw_ref, extra=extra, **kw))
        except (RecordError, ValueError, TypeError, InvalidOperation) as e:
            rid = (row.get(rid_col) or "").strip() if isinstance(rid_col, str) and not rid_col.startswith("=") else ""
            quarantine.append({"source": source, "raw_ref": raw_ref, "record_id": rid, "reason": str(e) or type(e).__name__})
    return records, quarantine
