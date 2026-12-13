"""Shared helpers for the blind accuracy test: the password lock on the answer key, and data fingerprints."""
from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ITERATIONS = 600_000
KEY_FILES = ("truth.csv", "truth_deposits.csv", "monitor_truth.csv")
# The system `openssl` (AES-256, key from the password via PBKDF2) does the locking, so nothing extra has to
# be installed. The password reaches openssl through an environment variable, never the command line.
OPENSSL = ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", str(ITERATIONS), "-pass", "env:BLIND_PW"]


def _openssl(args: list[str], data: bytes, password: str) -> bytes:
    env = {**os.environ, "BLIND_PW": password}
    r = subprocess.run(OPENSSL + args, input=data, capture_output=True, env=env)
    if r.returncode:
        raise SystemExit("Wrong password (or the key file was changed).")
    return r.stdout


def lock(files: dict[str, bytes], password: str, path: Path) -> None:
    """Zip `files` in memory and write them encrypted."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in sorted(files.items()):
            z.writestr(name, data)
    path.write_bytes(_openssl(["-salt"], buf.getvalue(), password))


def unlock(path: Path, password: str) -> dict[str, bytes]:
    data = _openssl(["-d"], path.read_bytes(), password)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return {n: z.read(n) for n in z.namelist()}
    except zipfile.BadZipFile:
        raise SystemExit("Wrong password (or the key file was changed).") from None


def fingerprint(data_dir: Path) -> dict[str, str]:
    """sha256 of every file in the dataset, by relative path."""
    return {str(p.relative_to(data_dir)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(data_dir.rglob("*")) if p.is_file()}


def dumps(obj) -> bytes:
    return json.dumps(obj, indent=2, sort_keys=True).encode()
