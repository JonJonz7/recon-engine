"""Synthetic mid-size online merchant: one year of ledger entries (what the business recorded) vs. the card
processor's balance-transaction reports (what the processor actually settled). Fictional processor; fixed seed.

Messy on purpose:
- The ledger stores UTC timestamps; the processor reports in US Eastern time, so evening orders land on
  different dates (inside the 2-day tolerance: not a break).
- In March the processor renamed type "charge" to "payment" (schema drift, handled by the alias file).
- Webhook failures leave ~1.5% of ledger entries without the processor id; ~3% of processor rows have no
  order reference. When both are missing the two sides cannot be tied, which is a real finding.
- Monthly report files overlap by one day, so some transactions appear twice under the same id.
- Captures that never settle, partial captures, refunds issued in the processor dashboard but never
  booked, disputes and dispute fees nobody recorded, and settlements with no ledger entry.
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
START, END, AS_OF = dt.date(2025, 7, 1), dt.date(2026, 6, 28), dt.date(2026, 6, 30)
TOL_ABS, TOL_PCT, DATE_TOL, DELAY = Decimal("0.01"), Decimal("0"), 2, 5


def q(x):
    return Decimal(x).quantize(C, ROUND_HALF_UP)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=13)
    ap.add_argument("--orders-per-day", type=float, default=900.0, help="900 ≈ 330k orders a year")
    a = ap.parse_args()
    rng = random.Random(a.seed)
    out = Path(a.out)
    (out / "processor").mkdir(parents=True, exist_ok=True)
    for old in (out / "processor").glob("*"):
        old.unlink()
    ledger, proc, truth = [], [], []
    n_order = n_txn = 0
    links = []   # (ledger_id or None, [processor ids], kind, ledger amount, ledger date)

    def ptxn(typ, src, order, gross, when, drop_ref=False):
        nonlocal n_txn
        n_txn += 1
        fee = q(abs(gross) * Decimal("0.029") + Decimal("0.30")) if typ == "charge" else Decimal("0.00")
        local = when - dt.timedelta(hours=5)
        avail = local.date() + dt.timedelta(days=2)
        t = {"balance_transaction_id": f"txn_{n_txn:09d}", "type": typ, "source_id": src,
             "order_ref": "" if drop_ref else order, "gross": str(gross), "fee": str(fee), "net": str(gross - fee),
             "created": local.strftime("%Y-%m-%d %H:%M:%S"), "available_on": avail.isoformat(),
             "payout_id": f"po_{avail:%Y%m%d}"}
        proc.append(t)
        return t

    d = START
    while d <= END:
        k = a.orders_per_day * (1.4 if d.month in (11, 12) else 1.0) * (0.8 if d.weekday() >= 5 else 1.0)
        for _ in range(max(0, round(rng.gauss(k, k ** .5)))):
            n_order += 1
            order = f"ORD-{1000000 + n_order}"
            when = dt.datetime.combine(d, dt.time()) + dt.timedelta(seconds=rng.randrange(0, 86400))
            amt = q(Decimal(rng.lognormvariate(4.0, 0.7)))
            ch = f"ch_{n_order:09d}"
            lost_id = rng.random() < .015
            no_ref = rng.random() < .03
            led = {"entry_id": f"le_{len(ledger) + 1:09d}", "order_id": order, "type": "charge", "amount": str(amt),
                   "currency": "USD", "created_at": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
                   "processor_charge_id": "" if lost_id else ch}
            ledger.append(led)
            r = rng.random()
            pids, settled_amt = [], amt
            if r < .001:
                pass                                                          # capture never settled
            else:
                if r < .002:
                    settled_amt = q(amt * Decimal(rng.choice(["0.5", "0.8"])))   # partial capture
                t = ptxn("charge", ch, order, settled_amt, when, drop_ref=no_ref)
                pids.append(t)
            tied = not (lost_id and no_ref)
            links.append((led, pids, "charge", amt, when, tied))
            # refunds
            if pids and rng.random() < .08:
                rw = when + dt.timedelta(days=rng.randrange(1, 30), seconds=rng.randrange(0, 86400))
                if rw.date() <= AS_OF:
                    ramt = -amt if rng.random() < .7 else -q(amt * Decimal("0.5"))
                    re_ = f"re_{n_order:09d}"
                    booked = rng.random() > .025                                  # refunds done in the dashboard, never booked
                    t = ptxn("refund", re_, order, ramt, rw)
                    if booked:
                        led2 = {"entry_id": f"le_{len(ledger) + 1:09d}", "order_id": order, "type": "refund",
                                "amount": str(ramt), "currency": "USD", "created_at": rw.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                "processor_charge_id": re_}
                        ledger.append(led2)
                        links.append((led2, [t], "refund", ramt, rw, True))
                    else:
                        links.append((None, [t], "refund", None, rw, True))
            # disputes
            if pids and rng.random() < .004:
                dw = when + dt.timedelta(days=rng.randrange(30, 90))
                if dw.date() <= AS_OF:
                    t1 = ptxn("dispute", f"dp_{n_order:09d}", order, -settled_amt, dw)
                    t2 = ptxn("adjustment", f"dp_{n_order:09d}_fee", order, Decimal("-15.00"), dw)
                    links.append((None, [t1], "dispute", None, dw, True))
                    links.append((None, [t2], "dispute_fee", None, dw, True))
        # settlements with no ledger entry (manual orders keyed in the processor)
        if rng.random() < .03:
            n_order += 1
            when = dt.datetime.combine(d, dt.time(15))
            t = ptxn("charge", f"ch_{n_order:09d}", f"ORD-{1000000 + n_order}", q(Decimal(rng.randrange(2000, 40000)) / 100), when)
            links.append((None, [t], "charge", None, when, True))
        d += dt.timedelta(days=1)

    # answer key
    for led, pids, kind, lamt, when, tied in links:
        pids = [t for t in pids if t["created"][:10] <= AS_OF.isoformat()]
        if led is None:
            truth += [("actual", t["balance_transaction_id"], "missing_expected") for t in pids]
            continue
        if not pids or not tied:
            if (AS_OF - when.date()).days > DELAY:
                truth.append(("expected", led["entry_id"], "missing_actual"))
            truth += [("actual", t["balance_transaction_id"], "missing_expected") for t in pids]
            continue
        g = Decimal(pids[0]["gross"])
        if abs(g - lamt) > TOL_ABS:
            truth.append(("actual", pids[0]["balance_transaction_id"], "short_pay" if g < lamt else "overpay"))

    # processor files: monthly, each overlapping the previous month's last day; "charge" renamed in March
    by_month = defaultdict(list)
    for t in proc:
        day = dt.date.fromisoformat(t["created"][:10])
        if day > AS_OF:
            continue
        by_month[day.strftime("%Y-%m")].append(t)
        nxt = day + dt.timedelta(days=1)
        if nxt.month != day.month and nxt <= AS_OF:
            by_month[nxt.strftime("%Y-%m")].append(t)                         # overlap: listed again next month
            truth.append(("actual", f"q:{t['balance_transaction_id']}", "quarantine"))
    for mth, rows in sorted(by_month.items()):
        with open(out / "processor" / f"balance_transactions_{mth}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            for t in rows:
                t2 = dict(t)
                if mth >= "2026-03" and t2["type"] == "charge":
                    t2["type"] = "payment"
                w.writerow(t2)
    with open(out / "ledger_entries.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(ledger[0]))
        w.writeheader()
        w.writerows(ledger)
    with open(out / "type_aliases.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["raw", "canonical"])
        w.writerows([("charge", "charge"), ("payment", "charge"), ("refund", "refund"), ("dispute", "dispute"),
                     ("adjustment", "adjustment")])
    with open(out / "truth.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["source", "record_id", "label"])
        w.writerows(truth)
    print(f"{len(ledger):,} ledger entries, {len(proc):,} processor transactions in {len(by_month)} files, "
          f"{len(truth):,} problems -> {out}")


if __name__ == "__main__":
    main()
