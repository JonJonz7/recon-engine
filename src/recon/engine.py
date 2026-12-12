"""Pipeline: ingest -> normalize -> validate -> net reversals -> duplicates -> match -> classify -> monitor -> report."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

from .classify import classify, find_duplicates, net_reversals
from .config import load_config
from .contract import write_contract
from .ingest import fmt_of, read_rows, sha256, store_raw
from .match import run_matching
from .monitor import detect, score_alarms, weekly_ratios
from .normalize import Prep, load_rates, normalize
from .report import score, write_outputs
from .validate import validate


def run(config_path, as_of: dt.date, out: Path, store: Path = Path("store"), truth: Path | None = None,
        monitor_truth: Path | None = None):
    cfg = load_config(config_path)
    inputs, recs, quarantine, skipped, excluded, shas = {}, {}, [], [], {}, []
    for source in ("expected", "actual"):
        side = cfg.inputs[source]
        prep = Prep(side, cfg)
        rates = None
        if side.rate_table:
            rpath = cfg.path(side.rate_table.file)
            re_ = store_raw(rpath, store)
            shas.append(re_["sha256"])
            inputs[rpath.name] = {"sha256": re_["sha256"], "stored_as": re_["stored_as"], "format": fmt_of(rpath, None)}
            rates = load_rates(read_rows(Path(re_["stored_as"]), fmt_of(rpath, None)), side.rate_table, prep)
        seen, records = {}, []
        for path in cfg.files(side.file):
            entry = store_raw(path, store)
            if entry["sha256"] in seen:  # the same bytes delivered twice under another name
                skipped.append({"file": path.name, "same_as": seen[entry["sha256"]]})
                continue
            seen[entry["sha256"]] = path.name
            shas.append(entry["sha256"])
            fmt = fmt_of(path, side.format)
            inputs[path.name] = {"sha256": entry["sha256"], "stored_as": entry["stored_as"], "format": fmt, "x12_table": side.x12_table}
            rows = read_rows(Path(entry["stored_as"]), fmt, side.x12_table)  # read the stored copy, never the live file
            r, q = normalize(rows, side, source, path.name, prep, rates)
            records += r
            quarantine += q
        records, q2 = validate(records, as_of, allow_negative_expected=cfg.classify.allow_negative_expected)
        quarantine += q2
        recs[source] = records
        excluded[source] = prep.excluded

    run_id = hashlib.sha256(json.dumps({"config": sha256(Path(config_path)), "as_of": as_of.isoformat(),
                                        "inputs": sorted(shas)}).encode()).hexdigest()[:12]
    E = {r.record_id: r for r in recs["expected"]}
    A = {r.record_id: r for r in recs["actual"]}
    reversals, remaining = net_reversals(recs["actual"])
    duplicates, remaining = find_duplicates(remaining, cfg.classify.duplicate_keys)
    matches, ue, ua = run_matching(recs["expected"], remaining, cfg.match)
    findings = classify(matches, ue, ua, reversals, duplicates, E, A, cfg, as_of)
    scoring = score(findings, quarantine, truth) if truth else None
    alarms, monitor_score = [], None
    if cfg.monitor:
        alarms = detect(weekly_ratios(matches, E, A, cfg.monitor.group_by), cfg.monitor)
        if monitor_truth:
            monitor_score = score_alarms(alarms, monitor_truth, cfg.monitor.group_by)
    out = Path(out)
    contract = write_contract(out, cfg, run_id, findings, matches, E, A)
    counts = {"expected": len(recs["expected"]), "actual": len(recs["actual"]),
              "excluded_out_of_scope": excluded, "files": len(inputs), "duplicate_files_skipped": skipped}
    return write_outputs(out, cfg, run_id, findings, quarantine, matches, inputs, scoring, counts,
                         alarms=alarms, monitor_score=monitor_score, contract=contract)
