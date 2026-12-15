"""CLI: `python -m recon run | trace | test-rules | diff`."""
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


def _test_rules(a):
    from .ruletest import run_file
    failed = total = 0
    for f in a.files:
        cfg, results = run_file(f)
        print(f"{f}  ({cfg})")
        for r in results:
            total += 1
            failed += not r.ok
            print(f"  {'ok  ' if r.ok else 'FAIL'} {r.name}")
            for p in r.problems:
                print(f"         {p}")
    print(f"{total - failed}/{total} rule cases pass")
    return 1 if failed else 0


def _diff(a):
    import os
    from . import rulediff
    config = Path(a.config)
    if a.base_config:
        base_text, label = Path(a.base_config).read_text(), "base"
    else:
        base_text, label = rulediff.config_at_ref(config, a.base_ref), a.base_ref
    r = rulediff.diff(config, dt.date.fromisoformat(a.as_of), base_text, Path(a.store),
                      Path(a.truth) if a.truth else None, Path(a.out) if a.out else None, label)
    md = rulediff.markdown(r)
    if a.format == "md":
        print(md)
    else:
        print(f"rule change: {r['verdict'].upper()}  ({r['records_changed']:,} records change label)")
        for x in r["reasons"]:
            print(f"  - {x}")
        for t in r["transitions"][:10]:
            print(f"    {t['from']:>18} -> {t['to']:<18} {t['records']:,}")
        print(f"change record: {r['work_dir']}/change_record.json")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md + "\n")
    if a.comment:
        from . import github
        repo, number = github.pr_from_env()
        action, cid = github.upsert_comment(md, rulediff.MARKER, repo, number, os.environ.get("GITHUB_TOKEN", ""))
        print(f"PR comment {action} ({cid})", file=sys.stderr)
    return 1 if r["verdict"] == "block" or (a.fail_on_warn and r["verdict"] == "warn") else 0


def _demo_rules(a):
    from . import ruledemo
    r = ruledemo.run()
    print(f"{r['correct']}/{r['changes']} verdicts as a reviewer would want")
    return 0 if r["correct"] == r["changes"] else 1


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
    tr = sub.add_parser("test-rules", help="run rule unit cases (YAML)")
    tr.add_argument("files", nargs="+")
    d = sub.add_parser("diff", help="what a rule change does to real results, before merge")
    d.add_argument("--config", required=True, help="the changed config (the PR's version)")
    g2 = d.add_mutually_exclusive_group(required=True)
    g2.add_argument("--base-ref", help="git ref holding the old config, e.g. origin/main")
    g2.add_argument("--base-config", help="or: a file holding the old config")
    d.add_argument("--as-of", required=True)
    d.add_argument("--store", default="store")
    d.add_argument("--truth", help="answer key CSV: block if precision or recall drops")
    d.add_argument("--out", help="keep both runs and change_record.json here")
    d.add_argument("--format", choices=["text", "md"], default="text")
    d.add_argument("--comment", action="store_true", help="post/update the PR comment (GitHub Actions)")
    d.add_argument("--fail-on-warn", action="store_true")
    sub.add_parser("demo-rules", help="5 rule-change PRs on small synthetic data, scored")
    a = p.parse_args(argv)
    fn = {"demo-rules": _demo_rules, "run": _run, "trace": _trace, "test-rules": _test_rules, "diff": _diff}[a.cmd]
    code = fn(a)
    if code:
        sys.exit(code)


if __name__ == "__main__":
    main()
