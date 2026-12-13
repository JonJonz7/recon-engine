"""STEP 2 · run by TONI. Runs both healthcare reconciliations on the blind dataset, with no answer key.

    python3 blind/run.py --round /Volumes/SSD/data/blind-test/round-1

Results go to <round>/results/. A receipt (sha256 of the results) is written so the results can't be
quietly changed after scoring.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AS_OF = "2026-06-30"
RUNS = {"lines": "healthcare.yaml", "deposits": "healthcare_deposits.yaml"}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--round", required=True)
    a = ap.parse_args()
    rnd = Path(a.round).resolve()
    data = rnd / "data"
    if not data.is_dir():
        raise SystemExit(f"No dataset at {data}. The friend runs blind/plant.py first.")
    if (rnd / "results" / "RECEIPT.txt").exists():
        raise SystemExit("This round already has submitted results. Use a new round.")
    cfg_dir = rnd / "configs"
    cfg_dir.mkdir(exist_ok=True)
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    receipt = []
    for name, cfg in RUNS.items():
        text = (ROOT / "configs" / cfg).read_text().replace("../data/healthcare", str(data))
        (cfg_dir / cfg).write_text(text)
        out = rnd / "results" / name
        print(f"Running {name} reconciliation...")
        subprocess.run([sys.executable, "-m", "recon", "run", "--config", str(cfg_dir / cfg), "--as-of", AS_OF,
                        "--out", str(out), "--store", str(rnd / "store")], check=True, env=env, cwd=ROOT)
        for f in ("findings.csv", "quarantine.csv", "summary.json"):
            receipt.append(f"{hashlib.sha256((out / f).read_bytes()).hexdigest()}  {name}/{f}")
    (rnd / "results" / "RECEIPT.txt").write_text("\n".join(receipt) + "\n")
    print(f"\nSubmitted. Results: {rnd / 'results'}\nReceipt written. Now hand the round back to your friend to score.")


if __name__ == "__main__":
    main()
