"""Matching passes, in fixed order. Every match records its pass and a score.

pass0_reference  reference_id equal (unique on the expected side)
pass1_exact      match keys + date + amount equal
pass2_tolerance  match keys, date within tolerance, amount within tolerance
pass3_group      one-to-many by group totals (never a subset search)
pass4_key        match keys, date within the timing window, nearest amount (lets short-pays pair up)
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .money import within_tolerance


@dataclass(frozen=True)
class Match:
    pass_name: str
    expected_ids: tuple[str, ...]
    actual_ids: tuple[str, ...]
    score: float


def _key(r, keys):
    return tuple(getattr(r, k) for k in keys)


def run_matching(expected, actual, mcfg):
    tol = mcfg.amount_tolerance
    E = {r.record_id: r for r in sorted(expected, key=lambda r: r.record_id)}
    A = {r.record_id: r for r in sorted(actual, key=lambda r: r.record_id)}
    matches = []

    def take(pass_name, e_ids, a_ids, score):
        for i in e_ids:
            del E[i]
        for i in a_ids:
            del A[i]
        matches.append(Match(pass_name, tuple(e_ids), tuple(a_ids), score))

    # pass 0: reference id
    counts = defaultdict(int)
    for e in E.values():
        if e.reference_id:
            counts[e.reference_id] += 1
    by_ref = {e.reference_id: e.record_id for e in E.values() if e.reference_id and counts[e.reference_id] == 1}
    for a in list(A.values()):
        eid = by_ref.get(a.reference_id) if a.reference_id else None
        if eid in E:
            take("pass0_reference", [eid], [a.record_id], 1.0)

    # pass 1: exact
    idx = defaultdict(list)
    for e in E.values():
        idx[(_key(e, mcfg.keys), e.date, e.target)].append(e.record_id)
    for a in list(A.values()):
        for eid in idx.get((_key(a, mcfg.keys), a.date, a.settled), []):
            if eid in E:
                take("pass1_exact", [eid], [a.record_id], 0.95)
                break

    def by_keys():
        d = defaultdict(list)
        for e in E.values():
            d[_key(e, mcfg.keys)].append(e)
        return d

    # pass 2: tolerance
    cand = by_keys()
    for a in list(A.values()):
        best = None
        for e in cand.get(_key(a, mcfg.keys), []):
            if e.record_id not in E:
                continue
            dd = abs((a.date - e.date).days)
            if dd <= mcfg.date_tolerance_days and within_tolerance(a.settled, e.target, tol.absolute, tol.percent):
                rank = (abs(a.settled - e.target), dd, e.record_id)
                if best is None or rank < best[0]:
                    best = (rank, e.record_id)
        if best:
            take("pass2_tolerance", [best[1]], [a.record_id], 0.85)

    # pass 3: one-to-many by group totals, both directions
    if mcfg.allow_one_to_many:
        groups = defaultdict(list)
        for e in E.values():
            if e.group_key:
                groups[(e.party, e.group_key)].append(e)
        for a in list(A.values()):
            g = groups.get((a.party, a.group_key)) if a.group_key else None
            if g and len(g) > 1 and all(e.record_id in E for e in g):
                total = sum(e.target for e in g)
                if within_tolerance(a.settled, total, tol.absolute, tol.percent):
                    take("pass3_group", [e.record_id for e in g], [a.record_id], 0.75)
        agroups = defaultdict(list)
        for a in A.values():
            if a.group_key:
                agroups[(a.party, a.group_key)].append(a)
        for e in list(E.values()):
            g = agroups.get((e.party, e.group_key)) if e.group_key else None
            if g and len(g) > 1 and all(a.record_id in A for a in g):
                total = sum(a.settled for a in g)
                if within_tolerance(total, e.target, tol.absolute, tol.percent):
                    take("pass3_group", [e.record_id], [a.record_id for a in g], 0.75)

    # pass 4: key pairing inside the timing window, nearest date then amount
    cand = by_keys()
    for a in list(A.values()):
        best = None
        for e in cand.get(_key(a, mcfg.keys), []):
            if e.record_id not in E:
                continue
            dd = abs((a.date - e.date).days)
            if dd <= mcfg.timing_window_days:
                rank = (dd, abs(a.settled - e.target), e.record_id)
                if best is None or rank < best[0]:
                    best = (rank, e.record_id)
        if best:
            take("pass4_key", [best[1]], [a.record_id], 0.6)

    return matches, list(E.values()), list(A.values())
