"""Matching passes, in fixed order. Every match records its pass and a score.

pass0_reference  reference_id equal (unique on the expected side)
pass1_exact      match keys + date + amount equal
pass2_tolerance  match keys, date within tolerance, amount within tolerance
pass3_group      one-to-many by group totals (never a subset search)
pass4_key        match keys, date within the timing window, nearest amount (lets short-pays pair up)
pass5_attach     a leftover actual joins an existing one-to-one match on the same keys inside the timing
                 window (an appeal paid after a denial, a second remit for the same line without a reference)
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


def _conflict(e, a):
    """Two different references (trace numbers, line control numbers) are never the same item."""
    return bool(e.reference_id and a.reference_id and e.reference_id != a.reference_id)


def run_matching(expected, actual, mcfg):
    tol = mcfg.amount_tolerance
    E = {r.record_id: r for r in sorted(expected, key=lambda r: r.record_id)}
    exp_index = dict(E)
    A = {r.record_id: r for r in sorted(actual, key=lambda r: r.record_id)}
    matches = []

    def take(pass_name, e_ids, a_ids, score):
        for i in e_ids:
            del E[i]
        for i in a_ids:
            del A[i]
        matches.append(Match(pass_name, tuple(e_ids), tuple(a_ids), score))

    # pass 0: reference id. Every actual carrying the reference joins the match, so a denial
    # followed by a paid appeal on the same line is judged on its total.
    counts = defaultdict(int)
    for e in E.values():
        if e.reference_id:
            counts[e.reference_id] += 1
    by_ref = {e.reference_id: e.record_id for e in E.values() if e.reference_id and counts[e.reference_id] == 1}
    a_by_ref = defaultdict(list)
    for a in A.values():
        if a.reference_id and a.reference_id in by_ref:
            a_by_ref[a.reference_id].append(a.record_id)
    for ref, a_ids in a_by_ref.items():
        take("pass0_reference", [by_ref[ref]], a_ids, 1.0)

    # pass 1: exact
    idx = defaultdict(list)
    for e in E.values():
        idx[(_key(e, mcfg.keys), e.date, e.target)].append(e.record_id)
    for a in list(A.values()):
        for eid in idx.get((_key(a, mcfg.keys), a.date, a.settled), []):
            if eid in E and not _conflict(E[eid], a):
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
            if e.record_id not in E or _conflict(e, a):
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
            # only a summary or batch line (its code is none of the group's codes) can pay for several items
            if g and len(g) > 1 and all(e.record_id in E for e in g) and a.item_code not in {e.item_code for e in g}:
                total = sum(e.target for e in g)
                if within_tolerance(a.settled, total, tol.absolute, tol.percent):
                    take("pass3_group", [e.record_id for e in g], [a.record_id], 0.75)
        # split payments: several actuals for ONE expected item must carry that item's code
        agroups = defaultdict(list)
        for a in A.values():
            if a.group_key:
                agroups[(a.party, a.group_key, a.item_code)].append(a)
        for e in list(E.values()):
            g = agroups.get((e.party, e.group_key, e.item_code)) if e.group_key else None
            if g and len(g) > 1 and all(a.record_id in A for a in g):
                total = sum(a.settled for a in g)
                if within_tolerance(total, e.target, tol.absolute, tol.percent):
                    take("pass3_group", [e.record_id], [a.record_id for a in g], 0.75)

    # pass 4: key pairing inside the timing window, nearest date then amount
    cand = by_keys()
    for a in list(A.values()):
        best = None
        for e in cand.get(_key(a, mcfg.keys), []):
            if e.record_id not in E or _conflict(e, a):
                continue
            dd = abs((a.date - e.date).days)
            if dd <= mcfg.timing_window_days:
                rank = (dd, abs(a.settled - e.target), e.record_id)
                if best is None or rank < best[0]:
                    best = (rank, e.record_id)
        if best:
            take("pass4_key", [best[1]], [a.record_id], 0.6)

    # pass 4b: a summary line (its code is none of the group's codes, e.g. a claim-level payment) takes
    # whatever is still unmatched in its group, even when the total is off; classification then calls
    # the short or over payment. Runs after pass 4 so line-level pairs are never stolen.
    if mcfg.allow_one_to_many:
        groups = defaultdict(list)
        for e in E.values():
            if e.group_key:
                groups[(e.party, e.group_key)].append(e)
        for a in list(A.values()):
            g = groups.get((a.party, a.group_key)) if a.group_key else None
            if g and len(g) > 1 and all(e.record_id in E for e in g) and a.item_code not in {e.item_code for e in g}:
                take("pass4b_summary", [e.record_id for e in g], [a.record_id], 0.7)

    # pass 5: attach secondary actuals to existing matches
    if A:
        Eall = {}
        for i, m in enumerate(matches):
            if len(m.expected_ids) == 1:
                Eall.setdefault(m.expected_ids[0], i)
        by_key = defaultdict(list)
        for eid, i in Eall.items():
            e = exp_index[eid]
            by_key[_key(e, mcfg.keys)].append((e, i))
        for a in list(A.values()):
            best = None
            for e, i in by_key.get(_key(a, mcfg.keys), ()):
                if _conflict(e, a):
                    continue
                dd = abs((a.date - e.date).days)
                if dd <= mcfg.timing_window_days and (best is None or (dd, e.record_id) < best[0]):
                    best = ((dd, e.record_id), i)
            if best:
                m = matches[best[1]]
                matches[best[1]] = Match(m.pass_name if m.pass_name.endswith("+attach") else m.pass_name + "+attach",
                                         m.expected_ids, m.actual_ids + (a.record_id,), m.score)
                del A[a.record_id]
    return matches, list(E.values()), list(A.values())
