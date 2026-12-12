"""X12 835 (electronic remittance advice) adapter.

Turns one 835 file into flat rows:
  lines     one row per service line (SVC), or per claim (CLP) when a payer sends no lines
  payments  one row per payment (BPR/TRN), with provider-level adjustments (PLB) summed

Delimiters come from the fixed-width ISA segment, so files using ':' or '>' as the
component separator and with or without line breaks after '~' all parse.
Line ids are stable: <trace>:<CLP01>:<occurrence of that claim in the payment>:<SVC sequence>.
The occurrence matters: a reversal (CLP02=22) and its corrected repost often sit in the same payment.
"""
from __future__ import annotations

from decimal import Decimal


def delimiters(raw: str) -> tuple[str, str, str]:
    raw = raw.lstrip("﻿\r\n ")
    if not raw.startswith("ISA") or len(raw) < 106:
        raise ValueError("not an X12 file: must start with a 106-character ISA segment")
    return raw[3], raw[104], raw[105]


def _d(s: str) -> str:
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 else ""


def parse(raw: str) -> dict[str, list[dict]]:
    raw = raw.lstrip("﻿\r\n ")
    el, comp, term = delimiters(raw)
    lines, payments = [], []
    pay = clm = line = None
    payer = ""
    svc_n = 0
    occ: dict[str, int] = {}

    def close_claim():
        if clm is not None and clm["_svc"] == 0:      # claim paid with no service lines
            lines.append({**clm["_row_base"], "line_seq": "0", "cpt": "CLAIM", "modifiers": "", "units": "1",
                          "billed": clm["billed"], "paid": clm["paid"], "patient_resp": clm["patient_resp"],
                          "service_date": clm["service_date"], "line_control": "",
                          "adj_codes": ";".join(clm["codes"]), "remit_line_id": f"{clm['_row_base']['trace_number']}:{clm['claim_id']}:{clm['k']}:0",
                          "_row": clm["_row"]})

    for n, seg in enumerate((s.strip() for s in raw.split(term)), start=1):
        if not seg:
            continue
        e = seg.split(el)
        tag = e[0]
        if tag == "BPR":
            close_claim(); clm = None
            occ = {}
            pay = {"amount": e[2], "method": e[4], "pay_date": _d(e[16]) if len(e) > 16 else "",
                   "trace_number": "", "payer_name": "", "plb_total": Decimal("0"), "_row": str(n)}
            payments.append(pay)
        elif tag == "TRN" and pay is not None:
            pay["trace_number"] = e[2]
        elif tag == "N1" and len(e) > 2 and e[1] == "PR":
            payer = e[2]
            if pay is not None:
                pay["payer_name"] = payer
        elif tag == "CLP":
            close_claim()
            line, svc_n = None, 0
            occ[e[1]] = occ.get(e[1], 0) + 1
            clm = {"k": occ[e[1]], "claim_id": e[1], "status": e[2], "billed": e[3], "paid": e[4], "patient_resp": e[5] or "0",
                   "service_date": "", "codes": [], "_svc": 0, "_row": str(n),
                   "_row_base": {"trace_number": pay["trace_number"], "payer_name": payer, "claim_id": e[1],
                                 "claim_status": e[2], "pay_date": pay["pay_date"]}}
        elif tag == "DTM" and clm is not None and len(e) > 2:
            if e[1] == "472" and line is not None:
                line["service_date"] = _d(e[2])
            elif e[1] in ("232", "472") and line is None:
                clm["service_date"] = _d(e[2])
        elif tag == "SVC" and clm is not None:
            svc_n += 1
            clm["_svc"] = svc_n
            parts = e[1].split(comp)
            line = {**clm["_row_base"], "line_seq": str(svc_n), "cpt": parts[1] if len(parts) > 1 else "",
                    "modifiers": ",".join(parts[2:]), "billed": e[2], "paid": e[3],
                    "units": e[5] if len(e) > 5 and e[5] else "1", "service_date": clm["service_date"],
                    "line_control": "", "patient_resp": Decimal("0"), "codes": [],
                    "remit_line_id": f"{pay['trace_number']}:{clm['claim_id']}:{clm['k']}:{svc_n}", "_row": str(n)}
            lines.append(line)
        elif tag == "REF" and line is not None and len(e) > 2 and e[1] == "6R":
            line["line_control"] = e[2]
        elif tag == "CAS" and clm is not None:
            target = line if line is not None else clm
            for i in range(2, len(e), 3):
                if e[i]:
                    target["codes"].append(f"{e[1]}-{e[i]}")
                    if e[1] == "PR" and line is not None and i + 1 < len(e):
                        line["patient_resp"] += Decimal(e[i + 1])
        elif tag == "PLB" and pay is not None:
            for i in range(4, len(e), 2):
                if e[i]:
                    pay["plb_total"] += Decimal(e[i])
    close_claim()
    for ln in lines:
        if "codes" in ln:
            ln["adj_codes"] = ";".join(ln.pop("codes"))
        ln["patient_resp"] = str(ln["patient_resp"])
    for p in payments:
        p["plb_total"] = str(p["plb_total"])
    return {"lines": lines, "payments": payments}


def balance_errors(raw: str) -> list[str]:
    """835 rule: payment amount = sum of claim payments - provider-level adjustments."""
    el, comp, term = delimiters(raw)
    errs, total, plb, bpr, trn = [], Decimal(0), Decimal(0), None, ""

    def check():
        if bpr is not None and total - plb != bpr:
            errs.append(f"payment {trn}: claims {total} - PLB {plb} != BPR02 {bpr}")

    for seg in (s.strip() for s in raw.lstrip("﻿\r\n ").split(term)):
        e = seg.split(el)
        if e[0] == "BPR":
            check()
            bpr, total, plb = Decimal(e[2]), Decimal(0), Decimal(0)
        elif e[0] == "TRN":
            trn = e[2]
        elif e[0] == "CLP":
            total += Decimal(e[4])
        elif e[0] == "PLB":
            for i in range(4, len(e), 2):
                if e[i]:
                    plb += Decimal(e[i])
    check()
    return errs
