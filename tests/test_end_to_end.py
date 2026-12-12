"""End to end on small synthetic versions of all four reconciliations (same generators as the mid-size runs)."""
import csv
import datetime as dt
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from recon.engine import run

ROOT = Path(__file__).resolve().parents[1]
AS_OF = dt.date(2026, 6, 30)
SMALL = {"healthcare": ["--clinics", "2"], "freight": ["--loads-per-day", "25"], "fintech": ["--orders-per-day", "40"]}
RUNS = {"healthcare": ("healthcare", "truth.csv", "monitor_truth.csv"),
        "healthcare_deposits": ("healthcare", "truth_deposits.csv", None),
        "freight": ("freight", "truth.csv", "monitor_truth.csv"),
        "fintech": ("fintech", "truth.csv", None)}


@pytest.fixture(scope="module")
def ws(tmp_path_factory):
    w = tmp_path_factory.mktemp("w")
    shutil.copytree(ROOT / "configs", w / "configs")
    for name, args in SMALL.items():
        subprocess.run([sys.executable, str(ROOT / f"data/generators/{name}.py"), "--out", str(w / "data" / name), *args],
                       check=True, capture_output=True)
    return w


def go(w, cfg, out="out"):
    data, truth, mtruth = RUNS[cfg]
    return run(w / f"configs/{cfg}.yaml", AS_OF, w / out / cfg, w / "store", w / "data" / data / truth,
               w / "data" / data / mtruth if mtruth else None)


@pytest.mark.parametrize("cfg", list(RUNS))
def test_answer_key_scores(ws, cfg):
    k = go(ws, cfg)["answer_key"]
    assert k["missed"] == [] and k["false_positives"] == [], k
    assert k["precision"] == 1.0 and k["recall"] == 1.0


def test_healthcare_realities(ws):
    s = go(ws, "healthcare")
    assert s["records_in"]["duplicate_files_skipped"], "identical re-delivered 835 must be skipped"
    assert s["records_in"]["excluded_out_of_scope"]["expected"] > 0, "self-pay must be excluded"
    assert s["label_counts"]["reversal"] > 0 and s["label_counts"]["pending"] > 0
    assert s["monitor"]["score"]["false_alarms"] == 0 and s["monitor"]["score"]["missed"] == 0


def test_rerun_is_identical_and_store_does_not_grow(ws):
    go(ws, "fintech", "o1")
    manifest = (ws / "store/manifest.jsonl").read_text()
    go(ws, "fintech", "o2")
    assert (ws / "store/manifest.jsonl").read_text() == manifest
    for f in ("findings.csv", "breaks.csv", "quarantine.csv", "matches.csv", "summary.json", "contract/breaks.csv"):
        assert (ws / "o1/fintech" / f).read_bytes() == (ws / "o2/fintech" / f).read_bytes(), f


def test_every_break_drills_to_a_real_source_row(ws):
    from recon.ingest import read_rows
    go(ws, "healthcare")
    out = ws / "out/healthcare"
    inputs = json.loads((out / "inputs.json").read_text())
    with open(out / "breaks.csv") as f:
        breaks = list(csv.DictReader(f))[:200]
    cache = {}
    for b in breaks:
        for ev in b["evidence"].split("|"):
            name, row = ev.rsplit(":", 1)
            meta = inputs[name]
            if name not in cache:
                cache[name] = {r["_row"] for r in read_rows(Path(meta["stored_as"]), meta["format"], meta.get("x12_table", "lines"))}
            assert row in cache[name], ev


def test_breaks_ranked_by_dollars(ws):
    go(ws, "freight")
    with open(ws / "out/freight/breaks.csv") as f:
        v = [abs(float(r["variance"])) for r in csv.DictReader(f)]
    assert v == sorted(v, reverse=True)


def test_output_contract(ws):
    go(ws, "healthcare")
    c = ws / "out/healthcare/contract"
    meta = json.loads((c / "contract.json").read_text())
    assert meta["version"].startswith("1.")
    with open(c / "breaks.csv") as f:
        rows = list(csv.DictReader(f))
    assert rows and list(rows[0]) == meta["tables"]["breaks"]
    assert all(len(r["record_key"]) == 16 and not r["record_key"].startswith("lc") for r in rows)
    with open(c / "payment_lag.csv") as f:
        lag = list(csv.DictReader(f))
    by = {}
    for r in lag:
        by.setdefault((r["party"], r["service_month"]), []).append(float(r["share_of_paid"]))
    assert all(abs(sum(v) - 1) < 0.001 for v in by.values())
