"""Blind-test kit: the answer-key lock and the generator's problem-rate profile."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "blind"))
from _common import fingerprint, lock, unlock  # noqa: E402


def test_lock_roundtrip_and_wrong_password(tmp_path):
    files = {"truth.csv": b"source,record_id,label\nactual,x,denial\n", "round.json": b"{}"}
    lock(files, "correct horse", tmp_path / "key.locked")
    assert b"denial" not in (tmp_path / "key.locked").read_bytes()
    assert unlock(tmp_path / "key.locked", "correct horse") == files
    with pytest.raises(SystemExit):
        unlock(tmp_path / "key.locked", "wrong password")


def test_fingerprint_sees_any_change(tmp_path):
    (tmp_path / "a.csv").write_text("1\n")
    before = fingerprint(tmp_path)
    (tmp_path / "a.csv").write_text("2\n")
    assert fingerprint(tmp_path) != before


def test_generator_rejects_unknown_profile_keys(tmp_path):
    prof = tmp_path / "p.json"
    prof.write_text(json.dumps({"not_a_knob": 1}))
    r = subprocess.run([sys.executable, str(ROOT / "data/generators/healthcare.py"), "--out", str(tmp_path / "d"),
                        "--clinics", "1", "--profile", str(prof)], capture_output=True, text=True)
    assert r.returncode != 0 and "unknown profile keys" in (r.stderr + r.stdout)
