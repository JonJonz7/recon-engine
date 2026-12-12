"""Synthetic clinic-group claims, contract rates, and remits, with an answer key (truth.csv).
Fictional payers and amounts. Fixed seed, so the same command writes the same files."""
import argparse
import csv
import datetime as dt
import random
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

C = Decimal("0.01")
BASE = {"99213": "92.00", "99214": "131.00", "99203": "110.00", "99204": "168.00", "87880": "16.50",
        "81002": "3.48", "93000": "17.20", "36415": "3.00", "90471": "24.00", "71046": "38.00"}
EM = {"99213", "99214", "99203", "99204"}
PAYERS = {"PAYER-A": "1.00", "PAYER-B": "1.08", "PAYER-C": "0.95", "PAYER-D": "1.15", "PAYER-E": "0.88"}
COMMERCIAL = {"PAYER-A", "PAYER-B", "PAYER-D"}
AS_OF = dt.date(2026, 6, 30)


def q(x):
    return Decimal(x).quantize(C, ROUND_HALF_UP)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--claims", type=int, default=500)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    rates = {(p, c): q(Decimal(b) * Decimal(m)) for p, m in PAYERS.items() for c, b in BASE.items()}
    lines = []  # claim lines
    for n in range(a.claims):
        cid, payer = f"CLM-{10001 + n}", rng.choice(sorted(PAYERS))
        dos = dt.date(2026, 1, 1) + dt.timedelta(days=rng.randrange(0, 176))
        cpts = [rng.choice(sorted(EM))] + rng.sample(sorted(set(BASE) - EM), rng.randrange(0, 3))
        for i, cpt in enumerate(cpts, 1):
            units = Decimal(rng.choice([1, 1, 1, 2])) if cpt == "90471" else Decimal(1)
            allowed = q(rates[(payer, cpt)] * units)
            pr = min(Decimal("25.00"), allowed) if i == 1 and payer in COMMERCIAL else Decimal("0.00")
            lines.append(dict(claim_line_id=f"{cid}-{i}", claim_id=cid, line_no=str(i), payer_id=payer, cpt=cpt,
                              units=str(units), dos=dos, billed=q(allowed * Decimal("2.2")), allowed=allowed, pr=pr))

    truth, remits = [], []
    rid = iter(range(500001, 10**7))

    def remit(ln, paid, pr=None, codes=None, dos=None, line_no=None, cpt=None, claim_id=None, payer=None):
        pr = ln["pr"] if pr is None else pr
        if codes is None:
            codes = ["CO-45"] + (["PR-3"] if pr > 0 else [])
        r = dict(remit_line_id=f"RL-{next(rid)}", claim_id=claim_id or ln["claim_id"],
                 line_no=ln["line_no"] if line_no is None else line_no, payer_id=payer if payer is not None else ln["payer_id"],
                 cpt=cpt or ln["cpt"], units=ln["units"], dos=(dos or ln["dos"]).isoformat(), paid=str(paid),
                 patient_resp=str(pr), adj_codes=";".join(codes), trace_number="TRN" + (claim_id or ln['claim_id'])[4:].rjust(8, "0"),
                 paid_date=((dos or ln["dos"]) + dt.timedelta(days=rng.randrange(14, 40))).isoformat())
        remits.append(r)
        return r

    def label(source, rec_id, lab):
        truth.append({"source": source, "record_id": rec_id, "label": lab})

    old = [ln for ln in lines if (AS_OF - ln["dos"]).days > 60]
    recent = [ln for ln in lines if (AS_OF - ln["dos"]).days < 40]
    systemic = [ln for ln in lines if ln["payer_id"] == "PAYER-C" and ln["cpt"] == "99214"]
    by_claim = {}
    for ln in lines:
        by_claim.setdefault(ln["claim_id"], []).append(ln)
    taken = {id(x) for x in systemic}

    def pick(pool, k, cond=lambda ln: True):
        cands = [ln for ln in pool if id(ln) not in taken and cond(ln)]
        chosen = rng.sample(cands, k)
        taken.update(id(x) for x in chosen)
        return chosen

    # one-to-many: whole 2-line claims paid as one claim-level remit line
    bundles = rng.sample([c for c, ls in sorted(by_claim.items()) if len(ls) == 2 and not any(id(x) in taken for x in ls)], 4)
    for c in bundles:
        taken.update(id(x) for x in by_claim[c])
    missing_actual = pick(old, 15)
    pending = pick(recent, 10)
    short = pick(lines, 12, lambda ln: ln["allowed"] >= 20)
    over = pick(lines, 6, lambda ln: ln["allowed"] >= 20)
    denied = pick(lines, 10)
    dup = pick(lines, 8)
    timing = pick(lines, 6, lambda ln: (AS_OF - ln["dos"]).days > 25)
    near_date = pick(lines, 6)
    rounding = pick(lines, 20)
    reversed_ = pick(lines, 4)
    skip = {id(x) for x in missing_actual + pending} | {id(x) for c in bundles for x in by_claim[c]}

    for ln in lines:
        if id(ln) in skip:
            continue
        due = ln["allowed"] - ln["pr"]
        if id(ln) in {id(x) for x in systemic}:
            r = remit(ln, q(ln["allowed"] * Decimal("0.92")) - ln["pr"]); label("actual", r["remit_line_id"], "short_pay")
        elif ln in short:
            r = remit(ln, q(due * Decimal(rng.choice(["0.5", "0.7", "0.8", "0.85"])))); label("actual", r["remit_line_id"], "short_pay")
        elif ln in over:
            r = remit(ln, q(due * Decimal(rng.choice(["1.15", "1.25", "1.4"])))); label("actual", r["remit_line_id"], "overpay")
        elif ln in denied:
            r = remit(ln, Decimal("0.00"), pr=Decimal("0.00"), codes=[rng.choice(["CO-197", "CO-16", "CO-50", "CO-29"])])
            label("actual", r["remit_line_id"], "denial")
        elif ln in dup:
            remit(ln, due); r = remit(ln, due); label("actual", r["remit_line_id"], "duplicate")
        elif ln in timing:
            r = remit(ln, due, dos=ln["dos"] + dt.timedelta(days=rng.randrange(5, 21))); label("actual", r["remit_line_id"], "timing")
        elif ln in near_date:
            remit(ln, due, dos=ln["dos"] + dt.timedelta(days=rng.choice([1, 2, -1])))
        elif ln in rounding:
            remit(ln, due + q(Decimal(rng.randrange(-50, 51)) / 100))  # inside tolerance: not a break
        elif ln in reversed_:
            remit(ln, due)
            remit(ln, -due, codes=["CO-45"])          # payer reverses the payment (835 claim status 22)
            remit(ln, due)                             # and reposts it
        else:
            remit(ln, due)

    for c in bundles:
        ls = by_claim[c]
        remit(ls[0], sum(x["allowed"] - x["pr"] for x in ls), pr=sum(x["pr"] for x in ls), line_no="")
    for ln in missing_actual:
        label("expected", ln["claim_line_id"], "missing_actual")
    base = lines[0]
    for i in range(6):  # payments for claims that were never billed
        r = remit(base, Decimal("74.00") + i, claim_id=f"CLM-9{i:04d}", pr=Decimal("0.00"))
        label("actual", r["remit_line_id"], "missing_expected")

    rows = []
    for ln in lines:
        rows.append({k: (v.isoformat() if isinstance(v, dt.date) else str(v)) for k, v in ln.items() if k not in ("allowed", "pr")})
    # data-quality failures
    bad_cpt = dict(rows[1], claim_line_id="CLM-99999-1", claim_id="CLM-99999", cpt="99999")
    rows.append(bad_cpt)
    label("expected", f"claims.csv:{len(rows) + 1}", "quarantine")
    for i in range(2):
        r = dict(remits[i + 10], remit_line_id=f"RL-BLANK{i}", payer_id="")
        remits.append(r)
        label("actual", f"remits.csv:{len(remits) + 1}", "quarantine")
    remits.append(dict(remits[20], paid="12.34"))  # reused remit_line_id
    label("actual", f"remits.csv:{len(remits) + 1}", "quarantine")

    def write(name, data, fields):
        with open(out / name, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(data)

    write("claims.csv", rows, ["claim_line_id", "claim_id", "line_no", "payer_id", "cpt", "units", "dos", "billed"])
    write("contract_rates.csv", [{"payer_id": p, "cpt": c, "allowed_rate": str(v)} for (p, c), v in sorted(rates.items())],
          ["payer_id", "cpt", "allowed_rate"])
    write("remits.csv", remits, list(remits[0]))
    write("truth.csv", truth, ["source", "record_id", "label"])
    print(f"{len(rows)} claim lines, {len(remits)} remit lines, {len(truth)} injected problems -> {out}")


if __name__ == "__main__":
    main()
