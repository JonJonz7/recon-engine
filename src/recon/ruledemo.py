"""Five rule-change pull requests on small synthetic healthcare data, scored.

Each is a realistic one-line YAML edit someone might make to "clean up the
queue". The expected verdict is what a controller reviewing it should want.
"""
from __future__ import annotations

import datetime as dt
import subprocess
import sys
import tempfile
from pathlib import Path

from . import rulediff

ROOT = Path(__file__).resolve().parents[2]
AS_OF = dt.date(2026, 6, 30)

CHANGES = [
    ("widen amount tolerance from $1 to $25", "block",
     'absolute: "1.00", percent: "0.01"', 'absolute: "25.00", percent: "0.01"'),
    ("treat every CO code as 'not a denial'", "block",
     'non_denial_codes: ["CO-45", "PR-"]', 'non_denial_codes: ["CO-", "PR-"]'),
    ("call claims unpaid after 30 days instead of 45", "block",
     "delay_days_before_missing: 45", "delay_days_before_missing: 30"),
    ("raise the payer monitor threshold z 4 -> 8", "warn",
     "  z: 4.0", "  z: 8.0"),
    ("rename the underpayment label for the report", "pass",
     "short_pay: underpayment", "short_pay: underpaid_line"),
]


def workspace() -> Path:
    w = Path(tempfile.mkdtemp(prefix="recon-ruledemo-"))
    (w / "configs").mkdir()
    (w / "configs" / "healthcare.yaml").write_text((ROOT / "configs" / "healthcare.yaml").read_text())
    subprocess.run([sys.executable, str(ROOT / "data/generators/healthcare.py"), "--out", str(w / "data/healthcare"),
                    "--clinics", "2"], check=True, capture_output=True)
    return w


def run(verbose: bool = True, w: Path | None = None) -> dict:
    w = w or workspace()
    base = (w / "configs" / "healthcare.yaml").read_text()
    results = []
    for i, (title, expected, old, new) in enumerate(CHANGES, 1):
        assert base.count(old) == 1, (title, old)
        head = w / "configs" / f"pr{i}.yaml"
        head.write_text(base.replace(old, new))
        r = rulediff.diff(head, AS_OF, base, w / "store", w / "data/healthcare/truth.csv", w / f"out/pr{i}")
        ok = r["verdict"] == expected
        results.append({"change": title, "expected": expected, "got": r["verdict"], "ok": ok,
                        "records_changed": r["records_changed"], "reasons": r["reasons"]})
        if verbose:
            print(f"{'ok  ' if ok else 'MISS'} [{r['verdict']:<5}] {title}  ({r['records_changed']:,} records change)")
            for x in r["reasons"]:
                print(f"         {x}")
    return {"changes": len(results), "correct": sum(x["ok"] for x in results), "results": results}
