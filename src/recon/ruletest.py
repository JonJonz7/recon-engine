"""Unit tests for matching rules: tiny hand-written cases, run through the real pipeline.

A config encodes business rules ("CO-45 is a contractual write-off, not a
denial"; "$1.00 off is fine, $1.01 is an underpayment"). The data-level answer
key checks them in bulk; these cases pin each rule down by name, so a config
edit that breaks one fails with a sentence, not a percentage.

Cases file (YAML):

    config: healthcare.yaml          # relative to this file
    as_of: 2026-06-30
    defaults: {party: AETNA, item_code: "99213", date: 2026-03-02}
    cases:
      - name: CO-45 zero-pay is not a denial
        expected: [{record_id: e1, amount: "100.00", group_key: c1}]
        actual:   [{record_id: a1, amount: "0.00", group_key: c1, reason_codes: [CO-45]}]
        labels: {e1: short_pay}      # record id -> label of the finding it lands in

Fields are Record fields. Money must be quoted strings (floats are refused).
A label may be the canonical name or the config's industry name.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import yaml

from .classify import classify, find_duplicates, net_reversals
from .config import LABELS, load_config
from .match import run_matching
from .record import Record

MONEY = ("amount", "expected_amount", "other_party_amount", "units")
DATES = ("date", "settle_date")


@dataclass
class CaseResult:
    name: str
    ok: bool
    problems: list[str]


def _record(raw: dict, source: str, defaults: dict, case: str) -> Record:
    d = {**defaults, **raw}
    for k in MONEY:
        if k in d:
            if isinstance(d[k], float):
                raise ValueError(f"{case}: write {k} as a quoted string, e.g. \"{d[k]:.2f}\"")
            d[k] = Decimal(str(d[k]))
    for k in DATES:
        if k in d and isinstance(d[k], str):
            d[k] = dt.date.fromisoformat(d[k])
    for k in ("record_id", "party", "item_code", "group_key", "reference_id"):
        if k in d and d[k] is not None:
            d[k] = str(d[k])
    d["reason_codes"] = tuple(d.get("reason_codes", ()))
    return Record(source=source, raw_ref=f"case:{d['record_id']}", **d)


def run_case(cfg, as_of: dt.date, case: dict, defaults: dict) -> CaseResult:
    name = case.get("name", "unnamed")
    unknown = set(case) - {"name", "expected", "actual", "labels", "why"}
    if unknown:
        raise ValueError(f"{name}: unknown keys {sorted(unknown)}")
    exp = [_record(r, "expected", defaults, name) for r in case.get("expected", [])]
    act = [_record(r, "actual", defaults, name) for r in case.get("actual", [])]
    E, A = {r.record_id: r for r in exp}, {r.record_id: r for r in act}
    reversals, remaining = net_reversals(act)
    duplicates, remaining = find_duplicates(remaining, cfg.classify.duplicate_keys)
    matches, ue, ua = run_matching(exp, remaining, cfg.match)
    findings = classify(matches, ue, ua, reversals, duplicates, E, A, cfg, as_of)
    got = {}
    for f in findings:
        for i in (*f.expected_ids, *f.actual_ids):
            got.setdefault(i, f.label)
    industry = {v: k for k, v in cfg.classify.labels.items()}
    problems = []
    for rid, want in (case.get("labels") or {}).items():
        want_c = industry.get(want, want)
        if want_c not in LABELS:
            raise ValueError(f"{name}: unknown label {want!r}")
        have = got.get(str(rid))
        if have != want_c:
            problems.append(f"{rid}: expected {want}, got {cfg.label(have) if have else 'nothing'}")
    return CaseResult(name, not problems, problems)


def run_file(path: str | Path) -> tuple[str, list[CaseResult]]:
    path = Path(path)
    spec = yaml.safe_load(path.read_text())
    cfg = load_config(path.parent / spec["config"])
    as_of = spec["as_of"] if isinstance(spec["as_of"], dt.date) else dt.date.fromisoformat(spec["as_of"])
    defaults = spec.get("defaults", {})
    return spec["config"], [run_case(cfg, as_of, c, defaults) for c in spec["cases"]]
