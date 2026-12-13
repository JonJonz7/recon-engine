"""ROUND 2 · run by the FRIEND after hand-editing the dataset (see blind/README.md, "Round 2").

Locks your edit log with the same password as the answer key and records the edited dataset's fingerprint,
then deletes the plain-text log so Toni can't read it.

    python3 blind/seal.py --round /Volumes/SSD/data/blind-test/round-2 --log my_edits.csv
"""
from __future__ import annotations

import argparse
import csv
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import dumps, fingerprint, lock, unlock  # noqa: E402

FIELDS = ["file", "line", "id", "what_i_did"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--round", required=True)
    ap.add_argument("--log", required=True, help="CSV with columns: file, line, id, what_i_did")
    a = ap.parse_args()
    rnd, log = Path(a.round).resolve(), Path(a.log)
    if (rnd / "results" / "RECEIPT.txt").exists():
        raise SystemExit("Toni already submitted results for this round. Edits must be sealed before he runs.")
    with open(log, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or set(FIELDS) - set(rows[0]):
        raise SystemExit(f"The log needs a header row with: {', '.join(FIELDS)}")
    pw = getpass.getpass("Answer-key password (the same one you used to plant): ")
    unlock(rnd / "key.locked", pw)                  # refuses a different password
    lock({"edits.json": dumps({"edits": rows, "data_fingerprint": fingerprint(rnd / "data")})}, pw, rnd / "edits.locked")
    log.unlink()
    print(f"Sealed {len(rows)} hand-made problems. Your plain-text log was deleted. Toni can now run blind/run.py.")


if __name__ == "__main__":
    main()
