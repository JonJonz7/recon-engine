"""Synthetic but realistic multi-clinic urgent-care group: one year of charges (EHR export), payer
835 remittance files, the contracted fee schedule (XLSX), and the operating bank account.

Fictional payers, clinics, and amounts. Fixed seed: the same command writes the same files.

What makes it messy on purpose (each item is something real exports do):
- Payer names differ between the EHR, the 835s, the fee schedule, and the bank. An alias file maps them.
- A new plan-name variant appears in the EHR in March that is not in the alias file yet.
- The EHR export changed format on 2026-01-01 (dates M/D/YYYY and "$1,234.00" before, ISO after).
- Re-run exports repeat some rows. A few rows lost their CPT.
- Self-pay visits are in the export and are out of scope.
- One payer (Medicaid) strips the "CLM-" prefix from claim ids and does not echo line control numbers.
- One payer uses '>' as the X12 component separator; Medicaid writes 835s without line breaks.
- Fee schedules are effective-dated: Medicare updates on Jan 1, two commercial contracts change on Apr 1.
- Summit keeps paying the old contract rate until Jun 15 (systemic underpayment).
- Coastal starts cutting 2nd-procedure EKG and X-ray lines by 50% on May 1 (a payer-behavior shift).
- Deductibles in Jan-Mar make whole visits patient responsibility: paid $0 with PR-1, which is NOT a denial.
- Denials by payer with real CARC codes; ~40% are appealed and paid later on a second remit.
- Reversals (CLP status 22) with a repost, sometimes at a corrected amount.
- Duplicate payments, some recouped later through PLB provider-level adjustments.
- Lost claims that are never paid; slow payers whose money has not arrived by the as-of date.
- One 835 is delivered twice with identical bytes; another is re-sent with a new envelope control number.
- Bank: EFT descriptions carry the TRN, except Medicaid's (truncated). Card settlements, interest,
  and debits sit in the same account. Some EFTs never post, some post late, some deposits have no 835.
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
ZERO = Decimal("0.00")


def q(x) -> Decimal:
    return Decimal(x).quantize(C, ROUND_HALF_UP)


START, END, AS_OF = dt.date(2025, 7, 1), dt.date(2026, 6, 30), dt.date(2026, 6, 30)
APR1, MAY1, JUN15, JAN1 = dt.date(2026, 4, 1), dt.date(2026, 5, 1), dt.date(2026, 6, 15), dt.date(2026, 1, 1)
HOLIDAYS = {dt.date(2025, 7, 4), dt.date(2025, 11, 27), dt.date(2025, 12, 25), dt.date(2026, 1, 1)}
SEASON = {7: .9, 8: .95, 9: 1.0, 10: 1.05, 11: 1.1, 12: 1.15, 1: 1.25, 2: 1.2, 3: 1.05, 4: 1.0, 5: .95, 6: .9}

BASE = {"99213": "92.00", "99214": "131.00", "99215": "185.00", "99203": "110.00", "99204": "168.00",
        "87880": "16.50", "81002": "3.48", "36415": "3.00", "93000": "17.20", "71046": "38.00",
        "90471": "24.00", "87635": "51.00", "12001": "120.00"}
EM_MIX = [("99213", .45), ("99214", .35), ("99215", .05), ("99203", .08), ("99204", .07)]
ANCILLARY = {"87880": .15, "81002": .10, "36415": .15, "93000": .06, "71046": .08, "90471": .07, "87635": .08, "12001": .02}
DENIAL_CODES = ["16", "197", "50", "29", "97"]

PAYERS = {
    #           share  rate multipliers by effective date             lag(mean,sd) denial weekdays paid
    "medicare": dict(share=.22, mult=[(dt.date(2025, 1, 1), "1.00"), (JAN1, "1.025")], lag=(14, 3), denial=.05,
                     days={0, 1, 2, 3, 4}, prefix="MCR", coins=Decimal(".20"), copay=ZERO, ded=(.40, {1, 2}),
                     ehr=["Medicare Part B", "MEDICARE"], era="MEDICARE PART B CONTRACTOR", bank="MEDICARE B MAC",
                     contract="Medicare Part B"),
    "medicaid": dict(share=.18, mult=[(dt.date(2025, 1, 1), "0.72")], lag=(35, 12), denial=.10, days={2}, prefix="MCD",
                     coins=ZERO, copay=ZERO, ded=(0, set()), ehr=["State Medicaid", "MEDICAID - STATE"],
                     era="STATE MEDICAID PROGRAM", bank="STATE MEDICAID", contract="State Medicaid"),
    "peachtree": dict(share=.22, mult=[(dt.date(2025, 1, 1), "1.15"), (APR1, "1.20")], lag=(21, 7), denial=.06,
                      days={1, 4}, prefix="PTH", coins=ZERO, copay=Decimal("30.00"), ded=(.35, {1, 2, 3}),
                      ehr=["Peachtree Health Plan", "PEACHTREE HEALTH PLAN PPO", "Peachtree HP - HMO"],
                      era="PEACHTREE HEALTH PLAN", bank="PEACHTREE HP", contract="Peachtree Health Plan"),
    "summit": dict(share=.18, mult=[(dt.date(2025, 1, 1), "1.10"), (APR1, "1.16")], lag=(28, 10), denial=.07,
                   days={3}, prefix="SMT", coins=ZERO, copay=Decimal("40.00"), ded=(.30, {1, 2, 3}),
                   ehr=["Summit Mutual", "SUMMIT MUTUAL INS CO"], era="SUMMIT MUTUAL INSURANCE",
                   bank="SUMMIT MUT", contract="Summit Mutual Insurance Co."),
    "coastal": dict(share=.10, mult=[(dt.date(2025, 1, 1), "1.05")], lag=(25, 8), denial=.09, days={0, 3},
                    prefix="CST", coins=ZERO, copay=Decimal("25.00"), ded=(.25, {1, 2}),
                    ehr=["Coastal Care HMO", "Coastal Care"], era="COASTAL CARE HEALTH PLAN", bank="COASTAL CARE",
                    contract="Coastal Care HMO"),
    "unity_wc": dict(share=.03, mult=[(dt.date(2025, 1, 1), "1.40")], lag=(60, 25), denial=.12, days={1},
                     prefix="UWC", coins=ZERO, copay=ZERO, ded=(0, set()), ehr=["Unity Workers Comp", "UNITY WC"],
                     era="UNITY WORKERS COMPENSATION", bank="UNITY WC", contract="Unity Workers' Compensation"),
}
SELF_PAY = (.07, ["SELF PAY", "Self-Pay", "SELFPAY"])
UNKNOWN_VARIANT = "Peachtree Hlth Pln"
TOL_ABS, TOL_PCT = Decimal("1.00"), Decimal("0.01")

# Problem-rate knobs. Defaults reproduce the published dataset exactly. A JSON --profile overrides any of
# them (blind/plant.py draws a secret one). Line outcomes use cumulative thresholds above the payer's
# denial rate: short below short_to, overpay below over_to, timing below timing_to, rounding noise below noise_to.
KNOBS = dict(denial_scale=1.0, short_to=.004, over_to=.006, timing_to=.007, noise_to=.012,
             appeal_won=.40, reversal=.003, duplicate=.0015, lost_per=125, dup_rows_per=200)


def within(actual, target):
    return abs(actual - target) <= max(TOL_ABS, (abs(target) * TOL_PCT).quantize(C, ROUND_HALF_UP))


class Line:
    __slots__ = ("ctrl", "claim", "line_no", "payer", "cpt", "mods", "units", "dos", "billed", "expected",
                 "remits", "quarantined", "injected")

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)
        self.remits = []        # [remit_id, paid, pr, kind, codes, reported_dos]
        self.quarantined = False
        self.injected = None


def mult_on(payer, d):
    m = None
    for start, v in PAYERS[payer]["mult"]:
        if d >= start:
            m = Decimal(v)
    return m


def rate(payer, cpt, d):
    return q(Decimal(BASE[cpt]) * mult_on(payer, d))


def snap(d, days):
    while d.weekday() not in days or d in HOLIDAYS:
        d += dt.timedelta(days=1)
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--clinics", type=int, default=20, help="20 = mid-size group (~400k charge lines a year)")
    ap.add_argument("--visits-per-day", type=float, default=35.0)
    ap.add_argument("--profile", help="JSON file overriding KNOBS (problem rates); used by the blind test")
    a = ap.parse_args()
    K = dict(KNOBS)
    if a.profile:
        import json
        extra = json.loads(Path(a.profile).read_text())
        unknown = set(extra) - set(K)
        if unknown:
            raise SystemExit(f"unknown profile keys: {sorted(unknown)}")
        K.update(extra)
    rng = random.Random(a.seed)
    out = Path(a.out)
    (out / "era").mkdir(parents=True, exist_ok=True)
    (out / "bank").mkdir(parents=True, exist_ok=True)
    for old in list((out / "era").glob("*.835")) + list((out / "bank").glob("*.csv")):
        old.unlink()

    payer_names = list(PAYERS) + ["self"]
    weights = [PAYERS[p]["share"] for p in PAYERS] + [SELF_PAY[0]]

    # ---- 1. visits and charge lines ------------------------------------------------------------
    charge_rows, lines, by_claim = [], [], defaultdict(list)
    claim_seq = 400000
    d = START
    while d <= END:
        if d.weekday() == 6 or d in HOLIDAYS:
            d += dt.timedelta(days=1)
            continue
        mean = a.visits_per_day * SEASON[d.month] * (0.5 if d.weekday() == 5 else 1.0)
        for clinic in range(1, a.clinics + 1):
            for _ in range(max(0, round(rng.gauss(mean, mean ** .5)))):
                claim_seq += 1
                claim = f"CLM-{claim_seq:08d}"
                payer = rng.choices(payer_names, weights)[0]
                em = rng.choices([c for c, _ in EM_MIX], [w for _, w in EM_MIX])[0]
                codes = [em] + [c for c, p in ANCILLARY.items() if rng.random() < p]
                ins = rng.choice(SELF_PAY[1] if payer == "self" else PAYERS[payer]["ehr"])
                if payer == "peachtree" and d.month == 3 and rng.random() < .03:
                    ins = UNKNOWN_VARIANT
                for i, cpt in enumerate(codes, 1):
                    units = rng.choice([1, 1, 2]) if cpt == "90471" else 1
                    mods = "25" if cpt == em and "12001" in codes else ""
                    exp = rate(payer, cpt, d) * units if payer != "self" else ZERO
                    billed = q(Decimal(BASE[cpt]) * Decimal("2.4") * units)
                    ctrl = f"LC{claim_seq:08d}{i:02d}"
                    old_fmt = d < JAN1
                    charge_rows.append({
                        "Encounter ID": f"E{claim_seq}", "Claim #": claim, "Line": str(i), "Line Ctrl #": ctrl,
                        "Svc Date": f"{d.month}/{d.day}/{d.year}" if old_fmt else d.isoformat(),
                        "Insurance": ins, "CPT": cpt, "Mod": mods, "Units": str(units),
                        "Charge": f"${billed:,.2f}" if old_fmt else str(billed),
                        "Clinic": f"Clinic {clinic:02d}", "Rendering Provider": f"PRV{clinic:02d}{rng.randrange(1, 5)}"})
                    if payer == "self":
                        continue
                    ln = Line(ctrl=ctrl, claim=claim, line_no=i, payer=payer, cpt=cpt, mods=mods, units=units,
                              dos=d, billed=billed, expected=q(exp))
                    ln.quarantined = ins == UNKNOWN_VARIANT
                    lines.append(ln)
                    by_claim[claim].append(ln)
        d += dt.timedelta(days=1)

    # data-quality damage to the export
    blank_cpt = set()
    for idx in rng.sample(range(len(charge_rows)), max(3, len(charge_rows) // 5000)):
        r = charge_rows[idx]
        if r["Insurance"] not in SELF_PAY[1]:
            r["CPT"] = ""
            blank_cpt.add(r["Line Ctrl #"])
    by_ctrl = {ln.ctrl: ln for ln in lines}
    for c in blank_cpt:
        by_ctrl[c].quarantined = True
    dup_rows = set(rng.sample(range(len(charge_rows)), max(3, len(charge_rows) // int(K["dup_rows_per"]))))

    # ---- 2. adjudication -------------------------------------------------------------------------
    payments = defaultdict(list)   # (payer, pay_date) -> list of CLP blocks
    plb = defaultdict(list)        # (payer, pay_date) -> [(claim, amount)]

    def pay_date(payer, base, extra_days):
        p = PAYERS[payer]
        return snap(base + dt.timedelta(days=extra_days), p["days"])

    def lag(payer):
        mean, sd = PAYERS[payer]["lag"]
        x = max(5, round(rng.gauss(mean, sd)))
        if payer in ("medicaid", "unity_wc") and rng.random() < .10:
            x += rng.randrange(30, 90)
        return x

    def block(payer, claim, status, svc, bundled=False):
        return {"payer": payer, "claim": claim, "status": status, "svc": svc, "bundled": bundled}

    claims_list = sorted(by_claim)
    lost = set(rng.sample(claims_list, len(claims_list) // int(K["lost_per"])))
    coastal_multi = [c for c in claims_list if by_claim[c][0].payer == "coastal" and len(by_claim[c]) >= 2]
    bundled = set(rng.sample(coastal_multi, max(2, len(coastal_multi) // 100)))
    for claim in claims_list:
        ls = by_claim[claim]
        payer = ls[0].payer
        P = PAYERS[payer]
        if claim in lost:
            continue
        pd = pay_date(payer, ls[0].dos, lag(payer))
        if pd > AS_OF:
            continue
        dos = ls[0].dos
        deductible = dos.month in P["ded"][1] and rng.random() < P["ded"][0]
        svc = []
        for ln in ls:
            allowed_paid = ln.expected
            if payer == "summit" and dos >= APR1 and pd < JUN15:
                allowed_paid = q(Decimal(BASE[ln.cpt]) * Decimal("1.10") * ln.units)          # stale contract
            pr = ZERO
            if deductible:
                pr, pr_code = allowed_paid, "1"
            elif P["coins"]:
                pr, pr_code = q(allowed_paid * P["coins"]), "2"
            elif P["copay"] and ln.cpt == ls[0].cpt:
                pr, pr_code = min(P["copay"], allowed_paid), "3"
            paid = allowed_paid - pr
            if payer == "coastal" and dos >= MAY1 and ln.cpt in ("93000", "71046") and ln.line_no > 1:
                paid = q(paid * Decimal("0.5"))                                                # new edit
            kind, rdos, codes = "orig", ln.dos, None
            r = rng.random()
            if claim not in bundled:
                den = P["denial"] * K["denial_scale"]
                if r < den:
                    paid, pr, codes = ZERO, ZERO, [("CO", rng.choice(DENIAL_CODES), ln.billed)]
                    ln.injected = "denial"
                elif r < den + K["short_to"] and paid >= 20:
                    paid = q(paid * Decimal(rng.choice(["0.6", "0.7", "0.8", "0.9"]))); ln.injected = "short"
                elif r < den + K["over_to"] and paid >= 20:
                    paid = q(paid * Decimal(rng.choice(["1.1", "1.25", "1.4"]))); ln.injected = "over"
                elif r < den + K["timing_to"] and ln.dos + dt.timedelta(days=16) <= AS_OF:
                    rdos = ln.dos + dt.timedelta(days=rng.randrange(4, 16)); ln.injected = "timing"
                elif r < den + K["noise_to"]:
                    paid = paid + q(Decimal(rng.randrange(-60, 61)) / 100)                      # rounding noise
                    paid = max(paid, ZERO)
            if codes is None:
                codes = [("CO", "45", ln.billed - paid - pr)] + ([("PR", pr_code, pr)] if pr else [])
            svc.append((ln, paid, pr, codes, rdos))
        if claim in bundled:
            payments[(payer, pd)].append(block(payer, claim, "1", svc, bundled=True))
        else:
            payments[(payer, pd)].append(block(payer, claim, "4" if all(s[1] == 0 and s[3][0][1] != "45" for s in svc) else "1", svc))

        # follow-up events on later payments
        for (ln, paid, pr, codes, rdos) in svc:
            if claim in bundled:
                continue
            if ln.injected == "denial" and rng.random() < K["appeal_won"]:                              # appeal won
                ap_ = pay_date(payer, pd, rng.randrange(30, 60))
                if ap_ <= AS_OF:
                    pr2 = ZERO
                    full = ln.expected
                    payments[(payer, ap_)].append(block(payer, claim, "1", [(ln, full, pr2, [("CO", "45", ln.billed - full)], ln.dos)]))
                    ln.injected = "appealed"
            elif ln.injected is None and paid > 0 and rng.random() < K["reversal"]:                   # reversal + repost
                rp = pay_date(payer, pd, rng.randrange(14, 30))
                if rp <= AS_OF:
                    neg_codes = [(g, c, -amt) for g, c, amt in codes]
                    payments[(payer, rp)].append(block(payer, claim, "22", [(ln, -paid, -pr, neg_codes, rdos)]))
                    new_paid = paid if rng.random() < .7 else q(paid * Decimal("0.8"))
                    payments[(payer, rp)].append(block(payer, claim, "1", [(ln, new_paid, pr, [("CO", "45", ln.billed - new_paid - pr)] + ([("PR", "3", pr)] if pr else []), rdos)]))
                    ln.injected = "reversed" if new_paid == paid else "reversed_short"
            elif ln.injected is None and paid > 0 and rng.random() < K["duplicate"]:                  # duplicate payment
                dp = pay_date(payer, pd, rng.randrange(7, 21))
                if dp <= AS_OF:
                    payments[(payer, dp)].append(block(payer, claim, "1", [(ln, paid, pr, codes, rdos)]))
                    ln.injected = "duplicate"
                    rc = pay_date(payer, dp, rng.randrange(21, 45))
                    if rng.random() < .5 and rc <= AS_OF:
                        plb[(payer, rc)].append((claim, paid))

    # ---- 3. write 835s ---------------------------------------------------------------------------
    pay_rows = []          # for the bank: (payer, date, trn, amount)
    era_files = []
    isa_ctrl = 0
    for (payer, pd) in sorted(set(payments) | set(plb)):
        P = PAYERS[payer]
        trn = f"{P['prefix']}{pd:%y%m%d}001"
        blocks = payments.get((payer, pd), [])
        recoup = sum((amt for _, amt in plb.get((payer, pd), [])), ZERO)
        el, comp = "*", (">" if payer == "coastal" else ":")
        term = "~" if payer == "medicaid" else "~\n"
        segs = []
        claim_total = sum((s_[1] for b in blocks for s_ in b["svc"]), ZERO)
        if recoup > claim_total:          # never let a recoupment push a payment negative; it waits
            recoup = ZERO
            plb.pop((payer, pd), None)
        body = []
        occ = defaultdict(int)
        for b in blocks:
            clp01 = b["claim"][4:] if payer == "medicaid" else b["claim"]
            occ[clp01] += 1
            k = occ[clp01]
            svc = b["svc"]
            billed = sum((s[0].billed if b["status"] != "22" else -s[0].billed for s in svc), ZERO)
            paid = sum((s[1] for s in svc), ZERO)
            pr = sum((s[2] for s in svc), ZERO)
            body.append(f"CLP*{clp01}*{b['status']}*{billed}*{paid}*{pr}*{'MB' if payer == 'medicare' else 'CI'}*{trn[-6:]}{len(body):04d}")
            if b["bundled"]:
                body.append(f"DTM*232*{svc[0][0].dos:%Y%m%d}")
                co = sum((s[0].billed - s[1] - s[2] for s in svc), ZERO)
                body.append(f"CAS*CO*45*{co}")
                if pr:
                    body.append(f"CAS*PR*3*{pr}")
                for s in svc:
                    s[0].remits.append([f"{trn}:{clp01}:{k}:0", s[1], s[2], "bundled", [], s[4]])
                continue
            for n, (ln, lpaid, lpr, codes, rdos) in enumerate(svc, 1):
                proc = f"HC{comp}{ln.cpt}" + (f"{comp}{ln.mods}" if ln.mods else "")
                lb = ln.billed if b["status"] != "22" else -ln.billed
                body.append(f"SVC*{proc}*{lb}*{lpaid}**{ln.units}")
                body.append(f"DTM*472*{rdos:%Y%m%d}")
                for g, c, amt in codes:
                    body.append(f"CAS*{g}*{c}*{amt}")
                if payer != "medicaid":
                    body.append(f"REF*6R*{ln.ctrl}")
                kind = {"22": "reversal"}.get(b["status"], "pay")
                ln.remits.append([f"{trn}:{clp01}:{k}:{n}", lpaid, lpr, kind, [f"{g}-{c}" for g, c, _ in codes], rdos])
        plb_segs = [f"PLB*1512345678*{pd:%Y%m%d}*WO{comp}{c}*{amt}" for c, amt in plb.get((payer, pd), [])]
        total = claim_total - recoup
        method = "NON" if total == 0 else "ACH"
        isa_ctrl += 1
        isa = (f"ISA*00*{'':10}*00*{'':10}*ZZ*{P['prefix'] + 'PAYER':<15}*ZZ*{'URGENTCAREGRP':<15}*{pd:%y%m%d}*0800*^*00501*{isa_ctrl:09d}*0*P*{comp}")
        assert len(isa) == 105, len(isa)
        segs = [isa, f"GS*HP*{P['prefix']}*UCG*{pd:%Y%m%d}*0800*{isa_ctrl}*X*005010X221A1", "ST*835*0001",
                f"BPR*I*{total}*C*{method}*CCP*01*061000104*DA*123456*1512345678**01*061000227*DA*98765*{pd:%Y%m%d}",
                f"TRN*1*{trn}*1512345678", f"DTM*405*{pd:%Y%m%d}", f"N1*PR*{P['era']}", "N1*PE*URGENT CARE GROUP*XX*1999999999",
                "LX*1", *body, *plb_segs]
        segs += [f"SE*{len(segs) - 1}*0001", f"GE*1*{isa_ctrl}", f"IEA*1*{isa_ctrl:09d}"]
        text = term.join(segs) + term
        name = f"{payer}_{pd.isoformat()}_{trn}.835"
        (out / "era" / name).write_text(text)
        era_files.append((name, text, payer, trn))
        pay_rows.append((payer, pd, trn, total))

    # re-deliveries: identical bytes under a new name, and a re-sent envelope (new ISA13)
    same_name, same_text, _, _ = era_files[len(era_files) // 3]
    (out / "era" / same_name.replace(".835", "_resend.835")).write_text(same_text)
    env_name, env_text, env_payer, env_trn = next(f_ for f_, (_, _, _, amt) in zip(era_files[2 * len(era_files) // 3:], pay_rows[2 * len(era_files) // 3:]) if amt > 0)
    resent = env_text.replace(env_text[90:99], "999999999", 1)
    (out / "era" / env_name.replace(".835", "_resent_env.835")).write_text(resent)

    # ---- 4. EHR export, fee schedule, aliases ---------------------------------------------------
    with open(out / "charges_export.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(charge_rows[0]))
        w.writeheader()
        for i, r in enumerate(charge_rows):
            w.writerow(r)
            if i in dup_rows:
                w.writerow(r)
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Fee Schedule"
    ws.append(["Payer", "CPT", "Allowed", "Effective From", "Effective To"])
    for p, P in PAYERS.items():
        periods = P["mult"]
        for i, (start, m) in enumerate(periods):
            end = periods[i + 1][0] - dt.timedelta(days=1) if i + 1 < len(periods) else None
            for cpt, base in BASE.items():
                ws.append([P["contract"], int(cpt), float(q(Decimal(base) * Decimal(m))),
                           dt.datetime.combine(start, dt.time()), dt.datetime.combine(end, dt.time()) if end else None])
    wb.save(out / "fee_schedule.xlsx")
    with open(out / "payer_aliases.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["raw", "canonical"])
        for p, P in PAYERS.items():
            for n in sorted({*P["ehr"], P["era"], P["bank"], P["contract"]}):   # sorted: same bytes every run
                w.writerow([n, p])

    # ---- 5. bank statement -------------------------------------------------------------------------
    bank_truth = []
    bank = []
    eft = [(p, d_, t, amt) for p, d_, t, amt in pay_rows if amt > 0]
    traced = [(p, d_, t, amt) for p, d_, t, amt in eft if p != "medicaid"]
    never_post = set(rng.sample([t for _, d_, t, _ in traced if (AS_OF - d_).days > 10], 5))
    late = set(rng.sample([t for _, d_, t, _ in traced if (AS_OF - d_).days > 20 and t not in never_post], 6))
    short = set(rng.sample([t for _, d_, t, _ in traced if t not in never_post | late], 2))
    ref = 700000
    for p, d_, t, amt in eft:
        if t in never_post:
            bank_truth.append(("expected", t, "missing_actual"))
            continue
        post = d_ + dt.timedelta(days=rng.randrange(6, 11) if t in late else rng.choice([0, 1, 1, 2]))
        if post > AS_OF:
            continue
        val = amt - Decimal("35.00") if t in short else amt
        desc = (f"STATE MEDICAID VENDOR PMT {t[:5]}" if p == "medicaid"
                else f"HCCLAIMPMT {PAYERS[p]['bank']} TRN*1*{t}*1512345678\\")
        ref += 1
        bank.append((post, desc, "", f"{val:,.2f}", f"B{ref}"))
        if t in late:
            bank_truth.append(("actual", f"B{ref}", "timing"))
        if t in short:
            bank_truth.append(("actual", f"B{ref}", "short_pay"))
    for i in range(4):                                   # EFTs whose 835 never arrived
        ref += 1
        post = dt.date(2026, 2, 3) + dt.timedelta(days=30 * i)
        bank.append((post, f"HCCLAIMPMT PEACHTREE HP TRN*1*PTH9{i:08d}*1512345678\\", "", f"{rng.randrange(800, 4000)}.{rng.randrange(0, 99):02d}", f"B{ref}"))
        bank_truth.append(("actual", f"B{ref}", "missing_expected"))
    d = START
    while d <= AS_OF:                                    # other activity in the same account
        if d.weekday() < 5:
            ref += 1
            bank.append((d, "MERCHANT SETTLEMENT CARD PMTS", "", f"{rng.randrange(900, 3500)}.{rng.randrange(0, 99):02d}", f"B{ref}"))
            if d.day in (1, 15):
                ref += 1
                bank.append((d, "PAYROLL ACH DEBIT", f"{rng.randrange(380000, 420000):,}.00", "", f"B{ref}"))
        if d.day == 28:
            ref += 1
            bank.append((d, "INTEREST CREDIT", "", f"{rng.randrange(20, 90)}.{rng.randrange(0, 99):02d}", f"B{ref}"))
        d += dt.timedelta(days=1)
    bank.sort()
    by_month = defaultdict(list)
    for row in bank:
        by_month[row[0].strftime("%Y-%m")].append(row)
    for mth, rows in by_month.items():
        with open(out / "bank" / f"operating_{mth}.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Post Date", "Description", "Debit", "Credit", "Bank Ref"])
            for post, desc, dr, cr, r in rows:
                w.writerow([f"{post.month:02d}/{post.day:02d}/{post.year}", desc, dr, cr, r])

    # ---- 6. answer keys ----------------------------------------------------------------------------
    truth = []
    reinvoiced = set()
    env_lines = {r for ln in lines for r in (x[0] for x in ln.remits) if r.startswith(env_trn + ":")}
    for rid in sorted(env_lines):
        truth.append(("actual", f"q:{rid}", "quarantine"))
    seen_dup_ctrl = set()
    for i in sorted(dup_rows):
        c = charge_rows[i]["Line Ctrl #"]
        if c not in seen_dup_ctrl and charge_rows[i]["Insurance"] not in SELF_PAY[1]:
            seen_dup_ctrl.add(c)
            truth.append(("expected", f"q:{c}", "quarantine"))
    for i, r in enumerate(charge_rows):
        if r["Insurance"] == UNKNOWN_VARIANT or r["Line Ctrl #"] in blank_cpt:
            if r["Line Ctrl #"] not in seen_dup_ctrl:
                truth.append(("expected", f"q:{r['Line Ctrl #']}", "quarantine"))
    for ln in lines:
        net = _net(ln.remits)
        dups = [x for x in net[1:] if ln.injected == "duplicate" and x[1] == net[0][1] and x[3] == "pay"]
        for x in dups:
            truth.append(("actual", x[0], "duplicate"))
        net = [x for x in net if x not in dups]
        if ln.quarantined:
            # the charge row is broken, so whatever the payer paid has nothing to match
            for x in net:
                truth.append(("actual", x[0], "missing_expected"))
            continue
        if not net:
            if (AS_OF - ln.dos).days > 45:
                truth.append(("expected", ln.ctrl, "missing_actual"))
            continue
        if net[0][3] == "bundled":          # claim-level payment: judged once, on the claim total
            if ln is by_claim[ln.claim][0]:
                ls = by_claim[ln.claim]
                total = sum((x[1] + x[2] for l_ in ls for x in _net(l_.remits)), ZERO)
                want = sum((l_.expected for l_ in ls), ZERO)
                if not within(total, want):
                    truth.append(("actual", net[0][0], "short_pay" if total < want else "overpay"))
            continue
        anchor = max(x[0] for x in net)
        total = sum((x[1] + x[2] for x in net), ZERO)
        codes = [c for x in net for c in x[4]]
        if all(x[1] == 0 for x in net) and any(not (c.startswith("CO-45") or c.startswith("PR-")) for c in codes) and ln.expected > total:
            truth.append(("actual", anchor, "denial"))
        elif within(total, ln.expected):
            if max(abs((x[5] - ln.dos).days) for x in net) > 3:
                truth.append(("actual", anchor, "timing"))
        else:
            truth.append(("actual", anchor, "short_pay" if total < ln.expected else "overpay"))
    with open(out / "truth.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["source", "record_id", "label"])
        w.writerows(truth)
    with open(out / "truth_deposits.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["source", "record_id", "label"])
        w.writerows(bank_truth + [("expected", f"q:{env_trn}", "quarantine")])

    # payer-behavior shifts, only for groups with enough weekly volume to be measurable
    weekly = defaultdict(lambda: defaultdict(int))
    for ln in lines:
        weekly[(ln.payer, ln.cpt)][ln.dos - dt.timedelta(days=ln.dos.weekday())] += 1
    shifts = []
    for (p, cpt), wk in sorted(weekly.items()):
        ok = "1" if sum(wk.values()) / max(1, len(wk)) >= 30 else "0"   # thin groups cannot be judged weekly
        if p == "summit":
            shifts.append((p, cpt, APR1.isoformat(), ok))
        if p == "coastal" and cpt in ("93000", "71046"):
            shifts.append((p, cpt, MAY1.isoformat(), ok))
    with open(out / "monitor_truth.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["party", "item_code", "start_date", "measurable"])
        w.writerows(shifts)
    print(f"{len(charge_rows):,} charge rows (+{len(dup_rows)} re-export duplicates), {len(lines):,} insured lines, "
          f"{len(era_files):,} 835 files (+2 re-deliveries), {len(bank):,} bank rows, "
          f"{len(truth):,} line problems, {len(bank_truth)} deposit problems, {len(shifts)} payer shifts -> {out}")


def _net(rem):
    """Drop reversal pairs (a reversal cancels the earliest equal payment), keep the rest in id order."""
    rem = sorted(rem, key=lambda x: x[0])
    used = set()
    for r in rem:
        if r[3] != "reversal":
            continue
        for p in rem:
            if p[0] not in used and p[3] == "pay" and p[1] == -r[1]:
                used.update((p[0], r[0]))
                break
    return [r for r in rem if r[0] not in used]


if __name__ == "__main__":
    main()
