"""Synthetic mid-size shipper: one year of TMS-rated loads (what each charge should be) vs. carrier freight
invoices (what carriers billed). Fictional carriers and numbers; fixed seed.

Messy on purpose:
- Carrier names differ per file (SCAC, legal name, short name). One new variant is not in the alias file.
- Charge descriptions differ by carrier ("LINEHAUL", "Line Haul", "FREIGHT CHARGES"...): alias file maps them.
- BOL formats differ ("BOL1234567", "1234567", "BOL# 1234567"); date formats differ by carrier.
- One carrier sends XLSX, the rest CSV. Monthly invoice files. Credits written as "($123.45)".
- One carrier bills on delivery date, not ship date (inside the 7-day tolerance: not a break).
- SNWY applies last week's fuel index plus 1.5 points from March 1 (systemic fuel overcharge).
- PKFR bills liftgate at $95 instead of the contracted $75 all year (systemic, so no "shift" to detect).
- Detention and reweigh charges nobody approved; reweigh/reclass linehaul increases.
- Duplicate invoices under a new invoice number; credit-and-rebill pairs; loads never invoiced.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import random
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

C = Decimal("0.01")
START, END, AS_OF = dt.date(2025, 7, 1), dt.date(2026, 6, 26), dt.date(2026, 6, 30)
TOL_ABS, TOL_PCT, DATE_TOL, DELAY = Decimal("1.00"), Decimal("0.01"), 7, 60


def q(x):
    return Decimal(x).quantize(C, ROUND_HALF_UP)


def within(a, t):
    return abs(a - t) <= max(TOL_ABS, (abs(t) * TOL_PCT).quantize(C, ROUND_HALF_UP))


CARRIERS = {
    "bltx": dict(names=["BLTX", "Bluegrass Transport LLC", "BLUEGRASS TRANSPORT"], fmt="%m/%d/%Y", bol="BOL{n}", share=.20),
    "snwy": dict(names=["SNWY", "Snowy Ridge Freight", "SNOWY RIDGE FRT"], fmt="%Y-%m-%d", bol="{n}", share=.16),
    "pkfr": dict(names=["PKFR", "Parkfield Freight Inc."], fmt="%d-%b-%Y", bol="BOL# {n}", share=.14, xlsx=True),
    "mtnl": dict(names=["MTNL", "Mountain Line Carriers"], fmt="%m/%d/%Y", bol="BOL{n}", share=.12),
    "cstl": dict(names=["CSTL", "Coastline Logistics"], fmt="%Y-%m-%d", bol="BOL{n}", share=.12),
    "rvrb": dict(names=["RVRB", "Riverbend Express"], fmt="%m/%d/%Y", bol="{n}", share=.10),
    "oktr": dict(names=["OKTR", "Oak Trail Trucking"], fmt="%Y-%m-%d", bol="BOL{n}", share=.10, delivery_date=True),
    "lksd": dict(names=["LKSD", "Lakeside Carriers"], fmt="%m/%d/%Y", bol="BOL{n}", share=.06),
}
DESC = {"LH": ["LINEHAUL", "Line Haul", "FREIGHT CHARGES"], "FSC": ["FUEL SURCHARGE", "FSC", "Fuel"],
        "LIFT": ["LIFTGATE", "Lift Gate Delivery"], "RES": ["RESIDENTIAL", "Residential Delivery"],
        "APPT": ["APPOINTMENT", "Appt Fee"], "INS": ["INSIDE DELIVERY", "Inside Del"],
        "DET": ["DETENTION", "Detention Time"], "RWGH": ["REWEIGH/RECLASS", "Reweigh"]}
ACC = {"LIFT": ("75.00", .15), "RES": ("95.00", .10), "APPT": ("35.00", .08), "INS": ("120.00", .03)}
ORIGINS = ["303", "302", "301", "352", "370", "372", "282", "292"]
DESTS = ["606", "100", "750", "770", "900", "981", "331", "481", "212", "441", "553", "631", "641", "802", "850", "972"]
UNKNOWN = "Bluegrass Trnsprt"


def fuel_index(d):  # weekly fuel surcharge rate, drifting
    wk = (d - START).days // 7
    return Decimal("0.24") + Decimal(((wk * 37) % 23) - 11) / Decimal("1000")


def net(events):
    """Credits cancel the earliest bill of equal size. Returns remaining (id, amount, kind, date, quarantined)."""
    events = sorted(events, key=lambda x: x[0])
    used = set()
    for c in events:
        if c[2] != "credit":
            continue
        for b in events:
            if b[0] not in used and b[2] in ("bill", "rebill") and b[1] == -c[1]:
                used.update((b[0], c[0]))
                break
    return [x for x in events if x[0] not in used]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--loads-per-day", type=float, default=380.0, help="380 ≈ 100k loads a year (mid-size shipper)")
    a = ap.parse_args()
    rng = random.Random(a.seed)
    out = Path(a.out)
    (out / "invoices").mkdir(parents=True, exist_ok=True)
    for old in (out / "invoices").glob("*"):
        old.unlink()
    lane_rate = {(o, d_): Decimal(rng.randrange(1800, 6500)) / 100 for o in ORIGINS for d_ in DESTS}  # $/cwt
    carriers = list(CARRIERS)
    tms, inv, truth = [], defaultdict(list), []
    exp_lines, billed = {}, defaultdict(list)
    load_n, inv_n = 0, 9000000
    d = START
    while d <= END:
        if d.weekday() >= 5:
            d += dt.timedelta(days=1)
            continue
        for _ in range(max(0, round(rng.gauss(a.loads_per_day, a.loads_per_day ** .5)))):
            load_n += 1
            car = rng.choices(carriers, [CARRIERS[c]["share"] for c in carriers])[0]
            lane = (rng.choice(ORIGINS), rng.choice(DESTS))
            wt = rng.randrange(150, 9000)
            lh = max(q(lane_rate[lane] * wt / 100), Decimal("145.00"))
            bol = f"{4000000 + load_n}"
            charges = [("LH", lh), ("FSC", q(lh * fuel_index(d)))]
            charges += [(c, Decimal(v)) for c, (v, p) in ACC.items() if rng.random() < p]
            for code, amt in charges:
                lid = f"L{load_n:07d}-{code}"
                tms.append({"charge_line_id": lid, "load_id": f"L{load_n:07d}", "bol": f"BOL{bol}", "carrier_scac": car.upper(),
                            "ship_date": f"{d.month}/{d.day}/{d.year}", "lane": f"{lane[0]}-{lane[1]}", "charge_code": code,
                            "expected_amount": str(amt), "weight_lbs": str(wt)})
                exp_lines[lid] = {"amt": amt, "date": d}
            if rng.random() < .006:
                continue                                                    # never invoiced
            inv_date = d + dt.timedelta(days=rng.randrange(3, 25))
            if inv_date > AS_OF:
                continue
            billed_date = d + dt.timedelta(days=rng.randrange(1, 6)) if CARRIERS[car].get("delivery_date") else d
            if rng.random() < .002 and d + dt.timedelta(days=21) <= AS_OF:
                billed_date = d + dt.timedelta(days=rng.randrange(10, 21))   # wrong date
            lines = []
            for code, amt in charges:
                bill = amt
                if code == "FSC" and car == "snwy" and d >= dt.date(2026, 3, 1):
                    bill = q(lh * (fuel_index(d - dt.timedelta(days=7)) + Decimal("0.015")))
                if code == "LIFT" and car == "pkfr":
                    bill = Decimal("95.00")
                r = rng.random()
                if code == "LH" and r < .015:
                    bill = q(amt * Decimal(rng.choice(["1.08", "1.15", "1.3"])))     # reweigh/reclass
                elif code == "LH" and r < .018:
                    bill = q(amt * Decimal("0.9"))                                   # undercharge
                elif r < .03:
                    bill = amt + q(Decimal(rng.randrange(-80, 81)) / 100)            # rounding noise
                lines.append((code, bill, f"L{load_n:07d}-{code}"))
            if rng.random() < .02:
                lines.append(("DET", Decimal(rng.choice(["75.00", "150.00", "225.00"])), f"X{bol}-DET"))
            if rng.random() < .008:
                lines.append(("RWGH", Decimal(rng.choice(["45.00", "85.00"])), f"X{bol}-RWGH"))
            variant = rng.choice(CARRIERS[car]["names"])
            if car == "bltx" and inv_date.month == 2 and rng.random() < .02:
                variant = UNKNOWN
            events = [("bill", inv_date, lines)]
            if rng.random() < .005:
                events.append(("dup", inv_date + dt.timedelta(days=rng.randrange(20, 40)), lines))
            elif rng.random() < .004:
                rb = inv_date + dt.timedelta(days=rng.randrange(10, 30))
                events.append(("credit", rb, [(c, -b, k) for c, b, k in lines]))
                events.append(("rebill", rb, [(c, b if rng.random() < .7 else q(b * Decimal("1.1")), k) for c, b, k in lines]))
            for kind, idate, ls in events:
                if idate > AS_OF:
                    continue
                inv_n += 1
                for n, (code, bill, key) in enumerate(ls, 1):
                    rid = f"{car.upper()}-{inv_n}-{n}"
                    inv[(car, idate.strftime("%Y-%m"))].append({
                        "invoice_no": f"{inv_n}", "invoice_line": str(n), "line_id": rid, "carrier": variant,
                        "bol": CARRIERS[car]["bol"].format(n=bol), "pro": f"{car[:2].upper()}{inv_n}",
                        "ship_date": billed_date.strftime(CARRIERS[car]["fmt"]), "charge_desc": rng.choice(DESC[code]),
                        "amount": f"${bill:,.2f}" if bill >= 0 else f"(${-bill:,.2f})", "invoice_date": idate.isoformat()})
                    billed[key].append((rid, bill, kind, billed_date, variant == UNKNOWN or billed_date > AS_OF))
        d += dt.timedelta(days=1)

    # answer key, by the business rules the config states
    for key in sorted(set(exp_lines) | set(billed)):
        b = billed.get(key, [])
        q_ = [x for x in b if x[4]]
        truth += [("actual", f"q:{x[0]}", "quarantine") for x in q_]
        rest = net([x for x in b if not x[4]])
        dups = [x for x in rest if x[2] == "dup"]
        truth += [("actual", x[0], "duplicate") for x in dups]
        bills = [x for x in rest if x[2] in ("bill", "rebill")]
        e = exp_lines.get(key)
        if e is None:                                        # charge nobody approved
            truth += [("actual", x[0], "missing_expected") for x in bills]
            continue
        if not bills:
            if (AS_OF - e["date"]).days > DELAY:
                truth.append(("expected", key, "missing_actual"))
            continue
        x = bills[-1]
        if within(x[1], e["amt"]):
            if abs((x[3] - e["date"]).days) > DATE_TOL:
                truth.append(("actual", x[0], "timing"))
        else:
            truth.append(("actual", x[0], "short_pay" if x[1] < e["amt"] else "overpay"))

    with open(out / "tms_rated_charges.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(tms[0]))
        w.writeheader()
        w.writerows(tms)
    fields = ["invoice_no", "invoice_line", "line_id", "carrier", "bol", "pro", "ship_date", "charge_desc", "amount", "invoice_date"]
    for (car, mth), rows in sorted(inv.items()):
        if CARRIERS[car].get("xlsx"):
            from openpyxl import Workbook
            wb = Workbook()
            wb.active.append(fields)
            for r in rows:
                wb.active.append([r[k] for k in fields])
            wb.save(out / "invoices" / f"invoices_{car}_{mth}.xlsx")
        else:
            with open(out / "invoices" / f"invoices_{car}_{mth}.csv", "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=fields)
                w.writeheader()
                w.writerows(rows)
    with open(out / "carrier_aliases.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["raw", "canonical"])
        for c, v in CARRIERS.items():
            for n in v["names"]:
                w.writerow([n, c])
    with open(out / "charge_aliases.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["raw", "canonical"])
        for code, names in DESC.items():
            for n in names + [code]:
                w.writerow([n, code.lower()])
    with open(out / "truth.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["source", "record_id", "label"])
        w.writerows(truth)
    with open(out / "monitor_truth.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["party", "item_code", "start_date", "measurable"])
        w.writerows([("snwy", "fsc", "2026-03-01", "1")])
    print(f"{len(tms):,} TMS charge lines, {sum(len(v) for v in inv.values()):,} invoice lines in {len(inv)} files, "
          f"{len(truth):,} problems -> {out}")


if __name__ == "__main__":
    main()
