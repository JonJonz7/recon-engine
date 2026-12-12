"""CLI: `python -m recon run ...` and `python -m recon trace ...`."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
import time
from pathlib import Path

from .engine import run
from .ingest import read_rows


def _run(a):
    t0 = time.perf_counter()
    s = run(a.config, dt.date.fromisoformat(a.as_of), Path(a.out), Path(a.store), Path(a.truth) if a.truth else None,
            Path(a.monitor_truth) if a.monitor_truth else None)
    secs = time.perf_counter() - t0
    print(f"run {s['run_id']}  industry={s['industry']}  records={s['records_in']}")
    print(f"dollars flagged  ${s['dollars_flagged']}")
    print(f"breaks           {s['breaks']}")
    print(f"quarantined      {s['quarantined_rows']}")
    if s["answer_key"]:
        k = s["answer_key"]
        print(f"precision        {k['precision']:.1%}  ({k['true_positives']}/{k['flagged']})  [synthetic answer key]")
        print(f"recall           {k['recall']:.1%}  ({k['true_positives']}/{k['injected']})")
    if s["monitor"]["score"]:
        m = s["monitor"]["score"]
        print(f"monitor          {m['detected']}/{m['injected_shifts']} shifts, median lag {m['median_lag_weeks']} wk, {m['false_alarms']} false alarms")
    print(f"excluded         {s['records_in']['excluded_out_of_scope']}   files {s['records_in']['files']}, "
          f"{len(s['records_in']['duplicate_files_skipped'])} re-delivered duplicates skipped")
    print(f"runtime          {secs:.1f}s")
    print(f"outputs          {a.out}/report.md, breaks.csv, findings.csv, quarantine.csv, summary.json")


def _trace(a):
    out = Path(a.out)
    with open(out / "breaks.csv" if a.top else out / "findings.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    if a.top:
        rows = rows[: a.top]
    else:
        rows = [r for r in rows if a.record_id in (r["record_id"], *r["expected_ids"].split("|"), *r["actual_ids"].split("|"))]
    if not rows:
        sys.exit(f"no finding for {a.record_id}")
    inputs = json.loads((out / "inputs.json").read_text())
    for r in rows:
        print(f"\n{r['industry_label']} ({r['label']})  record {r['record_id']}  variance {r['variance']}  pass {r['match_pass']}")
        print(f"  expected {r['expected_amount']}  actual {r['actual_amount']}  party {r['party']}  item {r['item_code']}  age {r['age_days']}d")
        for ev in r["evidence"].split("|"):
            name, row_no = ev.rsplit(":", 1)
            meta = inputs[name]
            src = next(x for x in read_rows(Path(meta["stored_as"]), meta["format"], meta.get("x12_table", "lines")) if x["_row"] == row_no)
            src = {k: v for k, v in src.items() if k != "_row"}
            print(f"  source {ev}: {src}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="recon")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a reconciliation")
    r.add_argument("--config", required=True)
    r.add_argument("--as-of", required=True, help="YYYY-MM-DD; ages and missing-payment delays count from here")
    r.add_argument("--out", required=True)
    r.add_argument("--store", default="store", help="content-addressed raw copies + manifest")
    r.add_argument("--truth", help="answer key CSV, to report precision and recall")
    r.add_argument("--monitor-truth", help="injected payer-behavior shifts CSV, to score the monitor")
    t = sub.add_parser("trace", help="drill from a finding to its source rows")
    t.add_argument("--out", required=True)
    g = t.add_mutually_exclusive_group(required=True)
    g.add_argument("--record-id")
    g.add_argument("--top", type=int, help="trace the N largest breaks")
    a = p.parse_args(argv)
    (_run if a.cmd == "run" else _trace)(a)


if __name__ == "__main__":
    main()
