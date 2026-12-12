"""Ingest: keep an untouched, content-addressed copy of every input and a manifest.
Loading the same bytes twice stores nothing new, so re-runs are idempotent."""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import shutil
from pathlib import Path


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):  # Excel numbers: keep as text so money never sees a float
        return repr(v)
    if isinstance(v, (dt.datetime, dt.date)):
        return v.strftime("%Y-%m-%d")
    return str(v)


def read_rows(path: Path) -> list[dict[str, str]]:
    """Rows as text, each with _row = its 1-based line in the file (header is row 1)."""
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        ws = load_workbook(path, read_only=True, data_only=True).active
        it = ws.iter_rows(values_only=True)
        header = [_cell(h).strip() for h in next(it)]
        rows = [dict(zip(header, map(_cell, r))) for r in it]
    else:
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
    for i, r in enumerate(rows, start=2):
        r["_row"] = str(i)
    return rows


def store_raw(path: Path, store: Path) -> dict:
    """Copy the file into store/raw/<sha><ext> once, and record it in store/manifest.jsonl."""
    digest = sha256(path)
    raw_dir = store / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    stored = raw_dir / f"{digest}{path.suffix.lower()}"
    manifest = store / "manifest.jsonl"
    if not stored.exists():
        shutil.copyfile(path, stored)
        stored.chmod(0o444)
        entry = {"file": path.name, "sha256": digest, "rows": len(read_rows(stored)),
                 "stored_as": str(stored), "first_loaded_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
        with open(manifest, "a") as f:
            f.write(json.dumps(entry) + "\n")
        return entry
    for line in manifest.read_text().splitlines():
        e = json.loads(line)
        if e["sha256"] == digest:
            return e
    raise RuntimeError(f"{stored} exists but is missing from the manifest")
