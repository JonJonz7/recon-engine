"""Classification. Each record gets exactly one primary label, applied in a fixed order:

reversal -> duplicate -> missing_actual / pending -> missing_expected -> denial -> timing -> short_pay -> overpay -> within_tolerance

Reversals and duplicates are found on the actual side before matching, so a reversed-and-reposted
payment is netted instead of being called a duplicate, and a duplicate cannot consume an expected record.
Variance is always actual minus expected: negative means paid less than expected.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from .money import within_tolerance

ZERO = Decimal("0.00")


@dataclass(frozen=True)
class Finding:
    label: str
    record_id: str          # anchor record: actual side, or the expected record when nothing was paid
    source: str
    party: str
    item_code: str
    date: dt.date
    expected_amount: Decimal
    actual_amount: Decimal
    variance: Decimal
    age_days: int
    match_pass: str
    expected_ids: tuple[str, ...]
    actual_ids: tuple[str, ...]
    evidence: tuple[str, ...]


def net_reversals(actual):
    """Pair each negative actual with the earliest positive actual of equal size on the same
    party, item, group, and reference. Returns (pairs, remaining)."""
    pool = sorted(actual, key=lambda r: r.record_id)
    k = lambda r, amt: (r.party, r.item_code, r.group_key, r.reference_id, amt)
    positives = defaultdict(list)
    for r in pool:
        if r.amount > 0:
            positives[k(r, r.amount)].append(r)
    used, pairs = set(), []
    for neg in (r for r in pool if r.amount < 0):
        for pos in positives.get(k(neg, -neg.amount), ()):
            if pos.record_id not in used:
                used.update((pos.record_id, neg.record_id))
                pairs.append((pos, neg))
                break
    return pairs, [r for r in pool if r.record_id not in used]


def find_duplicates(actual, keys):
    """First record (by id) of each identical key is the original; the rest are duplicates."""
    seen, dups, keep = set(), [], []
    for r in sorted(actual, key=lambda r: r.record_id):
        k = tuple(getattr(r, f) for f in keys)
        (dups if k in seen else keep).append(r)
        seen.add(k)
    return dups, keep


def _is_denial(actuals, non_denial_codes):
    """Nothing paid on any remit for the line, and at least one code that is not contractual or patient share."""
    if any(a.amount != ZERO for a in actuals):
        return False
    return any(not any(c.startswith(p) for p in non_denial_codes) for a in actuals for c in a.reason_codes)


def classify(matches, unmatched_e, unmatched_a, reversals, duplicates, E, A, cfg, as_of):
    tol, ccfg = cfg.match.amount_tolerance, cfg.classify
    out = []

    def add(label, anchor, exp_amt, act_amt, mpass, e_ids, a_ids):
        recs = [E[i] for i in e_ids] + [A[i] for i in a_ids]
        out.append(Finding(label, anchor.record_id, anchor.source, anchor.party, anchor.item_code, anchor.date,
                           exp_amt, act_amt, act_amt - exp_amt, (as_of - anchor.date).days, mpass,
                           tuple(e_ids), tuple(a_ids), tuple(r.raw_ref for r in recs)))

    for pos, neg in reversals:
        add("reversal", neg, ZERO, ZERO, "netted", [], [pos.record_id, neg.record_id])
    for d in duplicates:
        add("duplicate", d, ZERO, d.amount, "pre-match", [], [d.record_id])
    for e in unmatched_e:
        label = "missing_actual" if (as_of - e.date).days > ccfg.delay_days_before_missing else "pending"
        add(label, e, e.target, ZERO, "unmatched", [e.record_id], [])
    for a in unmatched_a:
        add("missing_expected", a, ZERO, a.settled, "unmatched", [], [a.record_id])
    for m in matches:
        es, as_ = [E[i] for i in m.expected_ids], [A[i] for i in m.actual_ids]
        exp_amt, act_amt = sum(e.target for e in es), sum(a.settled for a in as_)
        anchor = max(as_, key=lambda a: a.record_id) if len(as_) > 1 and len(es) == 1 else as_[0]
        if len(es) == 1 and _is_denial(as_, ccfg.non_denial_codes) and exp_amt > act_amt:
            label = "denial"
        elif within_tolerance(act_amt, exp_amt, tol.absolute, tol.percent):
            dd = max(abs((a.date - e.date).days) for a in as_ for e in es)
            label = "timing" if dd > cfg.match.date_tolerance_days else "within_tolerance"
        else:
            label = "short_pay" if act_amt < exp_amt else "overpay"
        add(label, anchor, exp_amt, act_amt, m.pass_name, m.expected_ids, m.actual_ids)
    return out
