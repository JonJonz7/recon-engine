"""Report: ranked breaks, headline metrics, answer-key scoring, and output files."""
from __future__ import annotations

import csv
import json
from collections import Counter
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

from .config import BREAK_LABELS


def rank(findings):
    breaks = [f for f in findings if f.label in BREAK_LABELS]
    return sorted(breaks, key=lambda f: (-abs(f.variance), -f.age_days, f.record_id))


def score(findings, quarantine, truth_path: Path):
    """Exact-label precision and recall against the generator's answer key."""
    truth = {}
    with open(truth_path, newline="") as f:
        for row in csv.DictReader(f):
            truth[(row["source"], row["record_id"])] = row["label"]
    pred = {(f.source, f.record_id): f.label for f in findings if f.label in BREAK_LABELS}
    # quarantined rows are keyed q:<record_id> when the row has an id, else by file:row
    pred.update({(q["source"], f"q:{q['record_id']}" if q["record_id"] else q["raw_ref"]): "quarantine" for q in quarantine})
    tp = sum(1 for k, v in pred.items() if truth.get(k) == v)
    per_label = {}
    for lab in sorted(set(truth.values()) | set(pred.values())):
        t = {k for k, v in truth.items() if v == lab}
        p = {k for k, v in pred.items() if v == lab}
        per_label[lab] = {"truth": len(t), "flagged": len(p), "correct": len(t & p)}
    return {
        "precision": round(tp / len(pred), 4) if pred else None,
        "recall": round(tp / len(truth), 4) if truth else None,
        "true_positives": tp, "flagged": len(pred), "injected": len(truth),
        "false_positives": sorted(f"{k[0]}:{k[1]}={v} (truth {truth.get(k)})" for k, v in pred.items() if truth.get(k) != v)[:50],
        "missed": sorted(f"{k[0]}:{k[1]}={v} (got {pred.get(k)})" for k, v in truth.items() if pred.get(k) != v)[:50],
        "per_label": per_label,
    }


def _row(f, cfg):
    d = asdict(f)
    d["industry_label"] = cfg.label(f.label)
    for k in ("expected_ids", "actual_ids", "evidence"):
        d[k] = "|".join(d[k])
    return d


def _write_csv(path, rows, fields):
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


def write_outputs(out: Path, cfg, run_id, findings, quarantine, matches, inputs, scoring, counts_in,
                  alarms=(), monitor_score=None, contract=None):
    out.mkdir(parents=True, exist_ok=True)
    fields = ["label", "industry_label", "record_id", "source", "party", "item_code", "date", "expected_amount",
              "actual_amount", "variance", "age_days", "match_pass", "expected_ids", "actual_ids", "evidence"]
    ordered = sorted(findings, key=lambda f: (f.label, f.record_id))
    _write_csv(out / "findings.csv", [_row(f, cfg) for f in ordered], fields)
    ranked = rank(findings)
    _write_csv(out / "breaks.csv", [_row(f, cfg) for f in ranked], fields)
    _write_csv(out / "quarantine.csv", sorted(quarantine, key=lambda q: q["raw_ref"]), ["source", "raw_ref", "record_id", "reason"])
    _write_csv(out / "matches.csv", [{"pass": m.pass_name, "expected_ids": "|".join(m.expected_ids),
                                      "actual_ids": "|".join(m.actual_ids), "score": m.score} for m in matches],
               ["pass", "expected_ids", "actual_ids", "score"])
    labels = Counter(f.label for f in findings)
    flagged = sum((abs(f.variance) for f in ranked), Decimal("0.00"))
    summary = {
        "run_id": run_id, "industry": cfg.industry, "inputs": inputs, "records_in": counts_in,
        "label_counts": dict(sorted(labels.items())),
        "match_passes": dict(sorted(Counter(m.pass_name for m in matches).items())),
        "breaks": len(ranked), "dollars_flagged": str(flagged), "quarantined_rows": len(quarantine),
        "answer_key": scoring,
        "monitor": {"alarms": [{**a, "group": " / ".join(a["group"]), "first_week": a["first_week"].isoformat()} for a in alarms],
                    "score": monitor_score},
        "contract": contract,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out / "inputs.json").write_text(json.dumps(inputs, indent=2) + "\n")
    (out / "report.md").write_text(_markdown(cfg, summary, ranked))
    return summary


def _markdown(cfg, s, ranked):
    lines = [f"# Reconciliation report: {cfg.industry}", "", f"Run `{s['run_id']}`", "",
             "| Headline | Value |", "|---|---|",
             f"| Dollars flagged | ${Decimal(s['dollars_flagged']):,.2f} |",
             f"| Breaks | {s['breaks']} |", f"| Quarantined rows | {s['quarantined_rows']} |"]
    lines.append(f"| Out-of-scope rows excluded | {s['records_in']['excluded_out_of_scope']} |")
    if s["records_in"]["duplicate_files_skipped"]:
        lines.append(f"| Files skipped (same bytes delivered twice) | {len(s['records_in']['duplicate_files_skipped'])} |")
    if s["monitor"]["score"]:
        m = s["monitor"]["score"]
        lines.append(f"| Payer-behavior shifts detected (synthetic) | {m['detected']}/{m['injected_shifts']}, "
                     f"median lag {m['median_lag_weeks']} wk, {m['false_alarms']} false alarms |")
    if s["answer_key"]:
        a = s["answer_key"]
        lines += [f"| Precision (synthetic answer key) | {a['precision']:.1%} |",
                  f"| Recall (synthetic answer key) | {a['recall']:.1%} |"]
    lines += ["", "## Label counts", "", "| Label | Name in this industry | Count |", "|---|---|---|"]
    lines += [f"| {k} | {cfg.label(k)} | {v} |" for k, v in s["label_counts"].items()]
    if s["monitor"]["alarms"]:
        lines += ["", "## Monitor alarms (pay ratio vs. trailing baseline)", "", "| Group | First week | Ratio | Baseline |", "|---|---|---|---|"]
        lines += [f"| {a['group']} | {a['first_week']} | {a['ratio']} | {a['baseline']} |" for a in s["monitor"]["alarms"]]
    lines += ["", f"## Top {cfg.report.top_n} breaks (by dollars, then age)", "",
              "| # | Label | Record | Party | Item | Expected | Actual | Variance | Age | Evidence |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for i, f in enumerate(ranked[: cfg.report.top_n], 1):
        lines.append(f"| {i} | {cfg.label(f.label)} | {f.record_id} | {f.party} | {f.item_code} | "
                     f"{f.expected_amount} | {f.actual_amount} | {f.variance} | {f.age_days} | {' '.join(f.evidence)} |")
    lines += ["", "Answer-key scores come from synthetic data with injected breaks. Real data will score lower.", ""]
    return "\n".join(lines)
