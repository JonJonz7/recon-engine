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
        for chunk in iter(lambda: f.read(1 << 20), b""):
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


def fmt_of(path: Path, fmt: str | None) -> str:
    if fmt:
        return fmt
    suf = path.suffix.lower()
    return {".xlsx": "xlsx", ".xlsm": "xlsx", ".835": "x12_835", ".edi": "x12_835"}.get(suf, "csv")


def read_rows(path: Path, fmt: str | None = None, x12_table: str = "lines"):
    """Yield rows as text dicts, each with _row = where it sits in the file (CSV/XLSX line, or 835 segment)."""
    fmt = fmt_of(path, fmt)
    if fmt == "xlsx":
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        it = wb.active.iter_rows(values_only=True)
        header = [_cell(h).strip() for h in next(it)]
        for i, r in enumerate(it, start=2):
            row = dict(zip(header, map(_cell, r)))
            row["_row"] = str(i)
            yield row
        wb.close()
    elif fmt == "x12_835":
        from .adapters.x12_835 import parse
        yield from parse(path.read_text(encoding="utf-8", errors="strict"))[x12_table]
    else:
        with open(path, newline="", encoding="utf-8-sig") as f:
            for i, row in enumerate(csv.DictReader(f), start=2):
                row["_row"] = str(i)
                yield row


def store_raw(path: Path, store: Path) -> dict:
    """Copy the file into store/raw/<sha><ext> once, and record it in store/manifest.jsonl."""
    digest = sha256(path)
    raw_dir = store / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    stored = raw_dir / f"{digest}{path.suffix.lower()}"
    manifest = store / "manifest.jsonl"
    entry = {"file": path.name, "sha256": digest, "bytes": path.stat().st_size, "stored_as": str(stored)}
    if not stored.exists():
        shutil.copyfile(path, stored)
        stored.chmod(0o444)
        with open(manifest, "a") as f:
            f.write(json.dumps({**entry, "first_loaded_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}) + "\n")
    return entry
