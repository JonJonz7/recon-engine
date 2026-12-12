"""Pipeline: ingest -> normalize -> validate -> net reversals -> duplicates -> match -> classify -> report."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

from .classify import classify, find_duplicates, net_reversals
from .config import load_config
from .ingest import read_rows, sha256, store_raw
from .match import run_matching
from .normalize import load_rates, normalize
from .report import score, write_outputs
from .validate import validate


def run(config_path, as_of: dt.date, out: Path, store: Path = Path("store"), truth: Path | None = None):
    cfg = load_config(config_path)
    inputs, recs, quarantine = {}, {}, []
    for source in ("expected", "actual"):
        side = cfg.inputs[source]
        path = cfg.path(side.file)
        entry = store_raw(path, store)
        inputs[path.name] = {"sha256": entry["sha256"], "stored_as": entry["stored_as"], "rows": entry["rows"]}
        rates = None
        if side.rate_table:
            rpath = cfg.path(side.rate_table.file)
            rentry = store_raw(rpath, store)
            inputs[rpath.name] = {"sha256": rentry["sha256"], "stored_as": rentry["stored_as"], "rows": rentry["rows"]}
            rates = load_rates(read_rows(Path(rentry["stored_as"])), side.rate_table)
        rows = read_rows(Path(entry["stored_as"]))  # read the stored copy, never the live file
        records, q = normalize(rows, side, source, path.name, cfg.date_format, rates)
        records, q2 = validate(records, as_of)
        recs[source] = records
        quarantine += q + q2

    run_id = hashlib.sha256(json.dumps({"config": sha256(Path(config_path)), "as_of": as_of.isoformat(),
                                        "inputs": sorted(v["sha256"] for v in inputs.values())}).encode()).hexdigest()[:12]
    E = {r.record_id: r for r in recs["expected"]}
    A = {r.record_id: r for r in recs["actual"]}
    reversals, remaining = net_reversals(recs["actual"])
    duplicates, remaining = find_duplicates(remaining, cfg.classify.duplicate_keys)
    matches, ue, ua = run_matching(recs["expected"], remaining, cfg.match)
    findings = classify(matches, ue, ua, reversals, duplicates, E, A, cfg, as_of)
    scoring = score(findings, quarantine, truth) if truth else None
    counts = {"expected": len(recs["expected"]), "actual": len(recs["actual"])}
    return write_outputs(Path(out), cfg, run_id, findings, quarantine, matches, inputs, scoring, counts)
