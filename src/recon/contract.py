"""Output contract read by downstream systems (the FP&A build). Versioned; a breaking change bumps MAJOR.
Record ids are hashed: downstream needs stable keys, not claim or account numbers."""
from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from .config import BREAK_LABELS

VERSION = "1.0.0"
BREAKS_COLUMNS = ["run_id", "config_industry", "party", "item_code", "service_month", "payment_month", "primary_label",
                  "industry_label", "expected_amount", "actual_amount", "variance_amount", "age_days", "evidence_ids",
                  "record_key", "status"]
LAG_COLUMNS = ["run_id", "party", "service_month", "days_bucket", "paid_amount", "share_of_paid"]
BUCKETS = [(0, 14), (15, 30), (31, 45), (46, 60), (61, 90), (91, 10**6)]


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()[:16]


def _bucket(days: int) -> str:
    for lo, hi in BUCKETS:
        if lo <= days <= hi:
            return f"{lo}+" if hi > 10**5 else f"{lo}-{hi}"
    return "negative"


def write_contract(out: Path, cfg, run_id, findings, matches, E, A):
    d = out / "contract"
    d.mkdir(parents=True, exist_ok=True)
    rows = []
    for f in findings:
        if f.label not in BREAK_LABELS:
            continue
        settle = [A[i].settle_date for i in f.actual_ids if A[i].settle_date]
        rows.append({"run_id": run_id, "config_industry": cfg.industry, "party": f.party, "item_code": f.item_code,
                     "service_month": f.date.strftime("%Y-%m"), "payment_month": max(settle).strftime("%Y-%m") if settle else "",
                     "primary_label": f.label, "industry_label": cfg.label(f.label), "expected_amount": str(f.expected_amount),
                     "actual_amount": str(f.actual_amount), "variance_amount": str(f.variance), "age_days": f.age_days,
                     "evidence_ids": "|".join(f.evidence), "record_key": _h(f.record_id), "status": "open"})
    rows.sort(key=lambda r: (r["service_month"], r["party"], r["record_key"]))
    lag = defaultdict(Decimal)
    for m in matches:
        if len(m.expected_ids) != 1:
            continue
        e = E[m.expected_ids[0]]
        for i in m.actual_ids:
            a = A[i]
            if a.settle_date and a.amount > 0:
                lag[(e.party, e.date.strftime("%Y-%m"), _bucket((a.settle_date - e.date).days))] += a.amount
    totals = defaultdict(Decimal)
    for (p, mth, _), v in lag.items():
        totals[(p, mth)] += v
    lag_rows = [{"run_id": run_id, "party": p, "service_month": mth, "days_bucket": b, "paid_amount": str(v),
                 "share_of_paid": str((v / totals[(p, mth)]).quantize(Decimal("0.0001")))}
                for (p, mth, b), v in sorted(lag.items())]
    for name, data, cols in (("breaks", rows, BREAKS_COLUMNS), ("payment_lag", lag_rows, LAG_COLUMNS)):
        with open(d / f"{name}.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            w.writerows(data)
    parquet = False
    try:
        import duckdb
        con = duckdb.connect()
        for name in ("breaks", "payment_lag"):
            con.execute(f"COPY (SELECT * FROM read_csv_auto('{d / (name + '.csv')}', all_varchar=true)) TO '{d / (name + '.parquet')}' (FORMAT parquet)")
        parquet = True
    except ImportError:
        pass
    (d / "contract.json").write_text(json.dumps({"version": VERSION, "run_id": run_id, "parquet": parquet,
                                                 "tables": {"breaks": BREAKS_COLUMNS, "payment_lag": LAG_COLUMNS},
                                                 "money": "decimal strings, 2 places", "record_key": "sha256(record_id)[:16]"}, indent=2) + "\n")
    return {"breaks_rows": len(rows), "payment_lag_rows": len(lag_rows)}
