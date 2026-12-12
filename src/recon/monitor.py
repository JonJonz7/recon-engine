"""Monitor: watch how much each party pays against expected, week by week, and alarm on real shifts.

For each group (default party + item code), the weekly pay ratio is sum(actual) / sum(expected) over
matched, non-zero lines, by week of service. A week is unusual when it sits at least `z` standard
deviations and `min_change` away from the trailing `min_weeks` baseline. An alarm needs `consecutive`
unusual weeks in a row, which cuts false alarms from one noisy week. The baseline is robust (median and
MAD over unflagged weeks), so a single bad week or the shift itself cannot hide the shift. One alarm per group; a real system
would re-baseline after someone acknowledges it.
"""
from __future__ import annotations

import csv
import datetime as dt
import statistics
from collections import defaultdict
from decimal import Decimal


def week_of(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=d.weekday())


def weekly_ratios(matches, E, A, group_by):
    acc = defaultdict(lambda: [Decimal(0), Decimal(0), 0])
    for m in matches:
        if len(m.expected_ids) != 1:
            continue
        e = E[m.expected_ids[0]]
        paid = sum(A[i].settled for i in m.actual_ids)
        if paid == 0 or e.target <= 0:
            continue
        a = acc[(tuple(getattr(e, g) for g in group_by), week_of(e.date))]
        a[0] += e.target
        a[1] += paid
        a[2] += 1
    series = defaultdict(list)
    for (g, wk), (exp, paid, n) in sorted(acc.items()):
        series[g].append((wk, float(paid / exp), n))
    return series


def detect(series, mcfg):
    """Robust baseline: median and MAD of the last `min_weeks` weeks that were NOT flagged, so a
    shift cannot drag its own baseline toward it and hide itself."""
    alarms = []
    for g, pts in sorted(series.items()):
        pts = [p for p in pts if p[2] >= mcfg.min_lines]
        clean, streak = [], []
        for wk, r, n in pts:
            if len(clean) >= mcfg.min_weeks:
                base = clean[-mcfg.min_weeks:]
                med = statistics.median(base)
                mad = statistics.median(abs(x - med) for x in base) * 1.4826
                sd = max(mad, 0.005)
                if abs(r - med) >= mcfg.min_change and abs(r - med) / sd >= mcfg.z:
                    streak.append((wk, r, med))
                    if len(streak) >= mcfg.consecutive:
                        alarms.append({"group": g, "first_week": streak[0][0], "ratio": round(streak[0][1], 4),
                                       "baseline": round(streak[0][2], 4)})
                        break
                    continue
            streak = []
            clean.append(r)
    return alarms


def score_alarms(alarms, truth_path, group_by):
    """Truth rows: group columns, start_date, measurable (enough weekly volume to detect at all).
    Lag = weeks from the shift to the alarm. Misses count only measurable shifts."""
    truth, measurable = {}, set()
    with open(truth_path, newline="") as f:
        for row in csv.DictReader(f):
            k = tuple(row[g] for g in group_by)
            truth[k] = week_of(dt.date.fromisoformat(row["start_date"]))
            if row.get("measurable", "1") == "1":
                measurable.add(k)
    hits, false_alarms, found = [], [], set()
    for a in alarms:
        start = truth.get(a["group"])
        if start is not None and a["first_week"] >= start:
            hits.append((a["first_week"] - start).days // 7)
            found.add(a["group"])
        else:
            false_alarms.append(a)
    return {"injected_shifts": len(measurable), "not_measurable": len(truth) - len(measurable),
            "detected": len(found & measurable), "missed": len(measurable - found),
            "detected_low_volume": len(found - measurable),
            "false_alarms": len(false_alarms),
            "median_lag_weeks": statistics.median(hits) if hits else None,
            "false_alarm_groups": [" / ".join(a["group"]) for a in false_alarms][:20]}
