"""STEP 1 · run by the FRIEND, not by Toni.

Generates a fresh healthcare dataset with a secret random seed and secret, randomized problem rates,
then locks the answer key with a password only the friend knows. Nothing about the rates or counts is
printed.

    python3 blind/plant.py --out /Volumes/SSD/data/blind-test/round-1
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import getpass
import io
import json
import runpy
import secrets
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import KEY_FILES, ROOT, dumps, fingerprint, lock  # noqa: E402

GEN = ROOT / "data/generators/healthcare.py"


def draw_profile(r: secrets.SystemRandom) -> tuple[dict, dict]:
    """Per-type rates, each sometimes switched off entirely (to test for false alarms when a problem is absent)."""
    def maybe(lo, hi, off=0.15):
        return 0.0 if r.random() < off else r.uniform(lo, hi)
    rates = dict(short=maybe(.001, .012), over=maybe(.0005, .005), timing=maybe(.0005, .004), noise=r.uniform(.002, .008))
    k = dict(denial_scale=r.uniform(.4, 1.8),
             short_to=rates["short"],
             over_to=rates["short"] + rates["over"],
             timing_to=rates["short"] + rates["over"] + rates["timing"],
             noise_to=rates["short"] + rates["over"] + rates["timing"] + rates["noise"],
             appeal_won=r.uniform(.15, .65), reversal=maybe(.0005, .008), duplicate=maybe(.0003, .004),
             lost_per=r.randint(50, 500), dup_rows_per=r.randint(80, 600))
    return k, rates


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, help="new folder for this round, e.g. /Volumes/SSD/data/blind-test/round-1")
    a = ap.parse_args()
    out = Path(a.out)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} already has files. Pick a new folder for each round.")

    print("Choose a password for the answer key. Toni must NOT see it. You'll need it again to score.")
    while True:
        pw = getpass.getpass("Password (8+ characters): ")
        if len(pw) >= 8 and pw == getpass.getpass("Same password again: "):
            break
        print("Too short or didn't match. Try again.")

    r = secrets.SystemRandom()
    knobs, rates = draw_profile(r)
    seed, clinics = secrets.randbelow(2**31), r.randint(10, 20)
    data = out / "data"
    data.mkdir(parents=True)
    print("Planting problems (about a minute)...")
    with tempfile.TemporaryDirectory() as tmp:
        prof = Path(tmp) / "profile.json"
        prof.write_text(json.dumps(knobs))
        argv = sys.argv
        sys.argv = [str(GEN), "--out", str(data), "--seed", str(seed), "--clinics", str(clinics), "--profile", str(prof)]
        try:
            with contextlib.redirect_stdout(io.StringIO()):      # the generator's summary line would reveal counts
                runpy.run_path(str(GEN), run_name="__main__")
        finally:
            sys.argv = argv

    key = {}
    for name in KEY_FILES:
        p = data / name
        key[name] = p.read_bytes()
        p.unlink()
    key["round.json"] = dumps({"created": dt.datetime.now().isoformat(timespec="seconds"), "seed": seed,
                               "clinics": clinics, "knobs": knobs, "rates": rates,
                               "data_fingerprint": fingerprint(data)})
    lock(key, pw, out / "key.locked")
    (out / "HANDOFF.txt").write_text(
        "Blind accuracy test round.\n\n"
        "Toni: run   python3 blind/run.py --round " + str(out) + "\n"
        "Friend: keep the password. To score:   python3 blind/score.py --round " + str(out) + "\n")
    print(f"\nDone. Dataset: {data}\nLocked answer key: {out / 'key.locked'}\n"
          "Nothing about the planted problems was shown. Keep your password private until scoring.")


if __name__ == "__main__":
    main()
