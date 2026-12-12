import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from recon.engine import run
import datetime as dt

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def workspace(tmp_path_factory):
    w = tmp_path_factory.mktemp("w")
    shutil.copytree(ROOT / "configs", w / "configs")
    subprocess.run([sys.executable, str(ROOT / "data/generate_healthcare.py"), "--out", str(w / "data/healthcare")], check=True, capture_output=True)
    return w


def go(w, out):
    return run(w / "configs/healthcare.yaml", dt.date(2026, 6, 30), w / out, w / "store", w / "data/healthcare/truth.csv")


def test_answer_key_scores(workspace):
    s = go(workspace, "out1")
    k = s["answer_key"]
    assert k["missed"] == [] and k["false_positives"] == [], k
    assert k["precision"] == 1.0 and k["recall"] == 1.0
    assert s["label_counts"]["reversal"] == 4 and s["label_counts"]["pending"] == 10


def test_rerun_is_identical_and_store_does_not_grow(workspace):
    go(workspace, "out1")
    manifest = (workspace / "store/manifest.jsonl").read_text()
    go(workspace, "out2")
    assert (workspace / "store/manifest.jsonl").read_text() == manifest
    for f in ("findings.csv", "breaks.csv", "quarantine.csv", "matches.csv", "summary.json"):
        assert (workspace / "out1" / f).read_bytes() == (workspace / "out2" / f).read_bytes(), f


def test_every_break_drills_to_source_rows(workspace):
    go(workspace, "out1")
    inputs = json.loads((workspace / "out1/inputs.json").read_text())
    with open(workspace / "out1/breaks.csv") as f:
        breaks = list(csv.DictReader(f))
    assert breaks
    for b in breaks:
        for ev in b["evidence"].split("|"):
            name, row = ev.rsplit(":", 1)
            assert name in inputs and int(row) >= 2


def test_breaks_ranked_by_dollars(workspace):
    go(workspace, "out1")
    with open(workspace / "out1/breaks.csv") as f:
        v = [abs(float(r["variance"])) for r in csv.DictReader(f)]
    assert v == sorted(v, reverse=True)
