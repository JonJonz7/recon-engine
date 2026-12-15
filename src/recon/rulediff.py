"""Rule-change impact: what a config edit does to real results, before it merges.

Matching rules are controls. Widening a tolerance from $1 to $25 is a one-line
YAML change that can quietly turn real underpayments into "matched". In most
finance teams that change is reviewed by eyeballing a spreadsheet, if at all.

`recon diff` runs the base rules and the new rules on the *same stored inputs*
(content-addressed, so both runs read identical bytes) and reports:

- every record whose label changes, as a base→head transition table;
- breaks the change would **clear** (hide) and breaks it would **add**, in dollars;
- with an answer key, precision and recall before and after;
- a verdict: block (recall drops), warn (breaks cleared or added, or quarantine
  changes; needs sign-off), pass (no record changes label);
- a change record (JSON, hashed) for the audit trail: config hashes, input
  hashes, run ids, git commits, transitions and verdict.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import subprocess
import tempfile
from collections import Counter
from decimal import Decimal
from pathlib import Path

from .config import BREAK_LABELS
from .engine import run as run_engine

MARKER = "<!-- recon-diff -->"
ZERO = Decimal("0.00")


def config_at_ref(config: Path, ref: str, repo: Path | None = None) -> str:
    repo = repo or config.parent
    top = subprocess.run(["git", "-C", str(repo), "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True, check=True).stdout.strip()
    rel = config.resolve().relative_to(Path(top).resolve())
    return subprocess.run(["git", "-C", top, "show", f"{ref}:{rel.as_posix()}"],
                          capture_output=True, text=True, check=True).stdout


def _git_commit(path: Path, ref: str = "HEAD") -> str | None:
    try:
        return subprocess.run(["git", "-C", str(path.parent), "rev-parse", ref], capture_output=True,
                              text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def _load(out: Path):
    import csv
    with open(out / "findings.csv", newline="") as f:
        findings = list(csv.DictReader(f))
    summary = json.loads((out / "summary.json").read_text())
    by_record = {}
    for f in findings:
        for side, ids in (("E", f["expected_ids"]), ("A", f["actual_ids"])):
            for i in filter(None, ids.split("|")):
                by_record[f"{side}:{i}"] = f
    return findings, by_record, summary


def _anchor(f) -> str:
    return f"{'E' if f['source'] == 'expected' else 'A'}:{f['record_id']}"


def compare_outputs(base_out: Path, head_out: Path) -> dict:
    bf, brec, bs = _load(base_out)
    hf, hrec, hs = _load(head_out)
    transitions = Counter()
    # one unit per item: every expected record, plus actual records that stand alone (no expected
    # behind them) in either run; a matched pair is one item, not two
    alone = lambda rec, idx: rec in idx and not idx[rec]["expected_ids"]
    units = {r for r in set(brec) | set(hrec) if r.startswith("E:") or alone(r, brec) or alone(r, hrec)}
    for r in sorted(units):
        a = brec[r]["label"] if r in brec else "quarantined"
        b = hrec[r]["label"] if r in hrec else "quarantined"
        if a != b:
            transitions[(a, b)] += 1

    def label_of(rec, idx):
        return idx[rec]["label"] if rec in idx else "quarantined"

    cleared = [f for f in bf if f["label"] in BREAK_LABELS and label_of(_anchor(f), hrec) not in BREAK_LABELS]
    added = [f for f in hf if f["label"] in BREAK_LABELS and label_of(_anchor(f), brec) not in BREAK_LABELS]
    relabeled = [f for f in hf if f["label"] in BREAK_LABELS and _anchor(f) in brec
                 and brec[_anchor(f)]["label"] in BREAK_LABELS and brec[_anchor(f)]["label"] != f["label"]]
    key = lambda a: (a["group"], a["first_week"])
    ba, ha = {key(a) for a in bs["monitor"]["alarms"]}, {key(a) for a in hs["monitor"]["alarms"]}
    dollars = lambda fs: sum((abs(Decimal(f["variance"])) for f in fs), ZERO)
    return {
        "base": {"run_id": bs["run_id"], "breaks": bs["breaks"], "dollars_flagged": bs["dollars_flagged"],
                 "quarantined": bs["quarantined_rows"], "answer_key": _ak(bs)},
        "head": {"run_id": hs["run_id"], "breaks": hs["breaks"], "dollars_flagged": hs["dollars_flagged"],
                 "quarantined": hs["quarantined_rows"], "answer_key": _ak(hs)},
        "records_changed": sum(transitions.values()),
        "transitions": [{"from": a, "to": b, "records": n} for (a, b), n in transitions.most_common()],
        "breaks_cleared": {"count": len(cleared), "dollars": str(dollars(cleared)),
                           "top": [_brief(f) for f in sorted(cleared, key=lambda f: -abs(Decimal(f["variance"])))[:10]]},
        "breaks_added": {"count": len(added), "dollars": str(dollars(added)),
                         "top": [_brief(f) for f in sorted(added, key=lambda f: -abs(Decimal(f["variance"])))[:10]]},
        "breaks_relabeled": len(relabeled),
        "monitor_alarms": {"base": len(ba), "head": len(ha),
                           "lost": sorted(" ".join(k) for k in ba - ha), "new": sorted(" ".join(k) for k in ha - ba)},
    }


def _ak(s):
    a = s.get("answer_key")
    return {"precision": a["precision"], "recall": a["recall"]} if a else None


def _brief(f):
    return {"record_id": f["record_id"], "label": f["label"], "party": f["party"], "item_code": f["item_code"],
            "variance": f["variance"]}


def verdict(d: dict) -> tuple[str, list[str]]:
    reasons = []
    b, h = d["base"]["answer_key"], d["head"]["answer_key"]
    level = "pass"
    if b and h:
        if h["recall"] < b["recall"]:
            level = "block"
            reasons.append(f"recall drops {b['recall']:.2%} → {h['recall']:.2%}: the new rules miss known problems")
        if h["precision"] < b["precision"]:
            level = "block"
            reasons.append(f"precision drops {b['precision']:.2%} → {h['precision']:.2%}: the new rules flag "
                           "records that are fine")
    if d["breaks_cleared"]["count"]:
        level = "block" if level == "block" else "warn"
        reasons.append(f"clears {d['breaks_cleared']['count']:,} break(s) worth "
                       f"${Decimal(d['breaks_cleared']['dollars']):,.2f}; needs finance sign-off")
    if d["breaks_added"]["count"]:
        level = "block" if level == "block" else "warn"
        reasons.append(f"adds {d['breaks_added']['count']:,} break(s) worth "
                       f"${Decimal(d['breaks_added']['dollars']):,.2f} to the work queue")
    if d["base"]["quarantined"] != d["head"]["quarantined"]:
        level = "block" if level == "block" else "warn"
        reasons.append(f"quarantined rows {d['base']['quarantined']:,} → {d['head']['quarantined']:,}")
    m = d["monitor_alarms"]
    if m["lost"] or m["new"]:
        level = "block" if level == "block" else "warn"
        reasons.append(f"payer-behavior alarms {m['base']} → {m['head']}"
                       + (f"; silenced: {', '.join(m['lost'][:3])}" if m["lost"] else "")
                       + (f"; new: {', '.join(m['new'][:3])}" if m["new"] else ""))
    if d["breaks_relabeled"]:
        level = "block" if level == "block" else "warn"
        kinds = [t for t in d["transitions"] if t["from"] in BREAK_LABELS and t["to"] in BREAK_LABELS]
        top = ", ".join(f"{t['from']} → {t['to']} {t['records']:,}" for t in kinds[:2])
        reasons.append(f"{d['breaks_relabeled']:,} break(s) change type ({top}); changes who works them")
    return level, reasons


def diff(config: Path, as_of: dt.date, base_text: str, store: Path, truth: Path | None = None,
         work: Path | None = None, base_label: str = "base") -> dict:
    """Run base rules (as text) and head rules (the file) on the same stored inputs."""
    config = Path(config).resolve()
    work = Path(work) if work else Path(tempfile.mkdtemp(prefix="recon-diff-"))
    # The base config must sit next to the head config so its relative paths resolve the same way.
    fd, tmp = tempfile.mkstemp(prefix=f".{config.stem}.base-", suffix=".yaml", dir=config.parent)
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(base_text)
        run_engine(tmp, as_of, work / "base", store, truth)
        base_sha = hashlib.sha256(base_text.encode()).hexdigest()
    finally:
        os.unlink(tmp)
    run_engine(config, as_of, work / "head", store, truth)
    d = compare_outputs(work / "base", work / "head")
    level, reasons = verdict(d)
    head_summary = json.loads((work / "head" / "summary.json").read_text())
    record = {
        "kind": "recon-rule-change",
        "created_utc": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "config": config.name,
        "as_of": as_of.isoformat(),
        "inputs_sha256": sorted(v["sha256"] for v in head_summary["inputs"].values()),
        "verdict": level, "reasons": reasons, **d,
        "approved_by": None,
    }
    record["base"].update(ref=base_label, config_sha256=base_sha,
                          git_commit=_git_commit(config, base_label) if base_label != "base" else None)
    record["head"].update(config_sha256=hashlib.sha256(config.read_bytes()).hexdigest(),
                          git_commit=_git_commit(config))
    body = json.dumps(record, sort_keys=True, separators=(",", ":"))
    record["record_sha256"] = hashlib.sha256(body.encode()).hexdigest()
    (work / "change_record.json").write_text(json.dumps(record, indent=2) + "\n")
    record["work_dir"] = str(work)
    return record


def markdown(r: dict) -> str:
    icon = {"pass": "PASS", "warn": "NEEDS SIGN-OFF", "block": "BLOCK"}[r["verdict"]]
    b, h = r["base"], r["head"]
    lines = [MARKER, f"### Reconciliation rule change: {icon}", "",
             f"`{r['config']}` re-run on the same {len(r['inputs_sha256'])} stored input file(s), as of {r['as_of']}.", ""]
    if r["reasons"]:
        lines += [f"- {x}" for x in r["reasons"]] + [""]
    else:
        lines += ["No record changes label. Safe to merge.", ""]
    lines += ["| | Before | After |", "|---|---|---|",
              f"| Payer-behavior alarms | {r['monitor_alarms']['base']} | {r['monitor_alarms']['head']} |",
              f"| Breaks | {b['breaks']:,} | {h['breaks']:,} |",
              f"| Dollars flagged | ${Decimal(b['dollars_flagged']):,.2f} | ${Decimal(h['dollars_flagged']):,.2f} |",
              f"| Quarantined rows | {b['quarantined']:,} | {h['quarantined']:,} |"]
    if b["answer_key"] and h["answer_key"]:
        lines += [f"| Precision (answer key) | {b['answer_key']['precision']:.2%} | {h['answer_key']['precision']:.2%} |",
                  f"| Recall (answer key) | {b['answer_key']['recall']:.2%} | {h['answer_key']['recall']:.2%} |"]
    if r["transitions"]:
        lines += ["", "**Records that change label**", "", "| From | To | Records |", "|---|---|---|"]
        lines += [f"| {t['from']} | {t['to']} | {t['records']:,} |" for t in r["transitions"][:12]]
    if r["breaks_cleared"]["top"]:
        lines += ["", "<details><summary>Largest breaks this change would hide</summary>", "",
                  "| Record | Was | Party | Item | Variance |", "|---|---|---|---|---|"]
        lines += [f"| {f['record_id']} | {f['label']} | {f['party']} | {f['item_code']} | {f['variance']} |"
                  for f in r["breaks_cleared"]["top"]] + ["", "</details>"]
    lines += ["", f"Change record `{r['record_sha256'][:16]}`: config {r['base']['config_sha256'][:12]} → "
                  f"{r['head']['config_sha256'][:12]}, runs {b['run_id']} → {h['run_id']}."]
    return "\n".join(lines)
