"""STEP 3 · run by the FRIEND. Unlocks the answer key with their password and scores Toni's results.

    python3 blind/score.py --round /Volumes/SSD/data/blind-test/round-1

Writes <round>/RESULT.md. Only from this point may Toni see the planted rates and the misses.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import getpass
import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, fingerprint, unlock  # noqa: E402

sys.path.insert(0, str(ROOT / "src"))
from recon.monitor import score_alarms  # noqa: E402
from recon.report import score  # noqa: E402

MONITOR_GROUP_BY = ["party", "item_code"]
LINE_CTRL = re.compile(r"^LC(\d{8})(\d{2})$")   # generator line-control ids: LC + claim + line


def load_results(d: Path):
    with open(d / "findings.csv", newline="") as f:
        findings = [SimpleNamespace(**r) for r in csv.DictReader(f)]
    with open(d / "quarantine.csv", newline="") as f:
        quarantine = list(csv.DictReader(f))
    return findings, quarantine


def bullets(items):
    return [f"- {m}" for m in items] or ["- none"]


def hand_made(edits, res: Path) -> list[str]:
    """Round 2: was each hand-made problem flagged at all? Looks for the friend's id, or file:line, in any
    finding or quarantine row. A human reads the label column to judge whether the label is right."""
    rows = []
    for run in ("lines", "deposits"):
        for name in ("findings.csv", "quarantine.csv"):
            with open(res / run / name, newline="") as f:
                rows += [(run, r.get("label", "quarantine"), " ".join(str(v) for v in r.values())) for r in csv.DictReader(f)]
    out = ["## Round 2 · hand-made problems", "", "| # | File | Line | Id | What the friend did | Caught? | How it was labelled |",
           "|---|---|---|---|---|---|---|"]
    caught = 0
    for i, e in enumerate(edits, 1):
        needles = [re.escape(n) for n in (e.get("id", "").strip(),
                                          f"{e['file'].strip()}:{e['line'].strip()}" if e.get("line", "").strip() else "") if n]
        m = LINE_CTRL.match(e.get("id", "").strip())
        if m:   # a charge line's payer side carries claim + line, not the line-control number (e.g. a deleted charge)
            needles.append(rf"CLM-{m.group(1)}:\d+:{int(m.group(2))}\b")
        pats = [re.compile(n + (r"(?!\d)" if n[-1:].isdigit() else "")) for n in needles]
        hits = sorted({f"{run}: {lab}" for run, lab, text in rows if any(p.search(text) for p in pats)})
        caught += bool(hits)
        out.append(f"| {i} | {e['file']} | {e.get('line', '')} | {e.get('id', '')} | {e['what_i_did']} | "
                   f"{'yes' if hits else '**no**'} | {'; '.join(hits) or ''} |")
    out[1] = f"**Caught {caught} of {len(edits)}.** 'Caught' means some finding points at that row; check the label makes sense.\n"
    return out + [""]


def table(s):
    rows = ["| Problem type | Planted | Flagged | Correct | Recall | Precision |", "|---|---|---|---|---|---|"]
    for lab, v in s["per_label"].items():
        rec = f"{v['correct'] / v['truth']:.1%}" if v["truth"] else "n/a (none planted)"
        pre = f"{v['correct'] / v['flagged']:.1%}" if v["flagged"] else "n/a"
        rows.append(f"| {lab} | {v['truth']:,} | {v['flagged']:,} | {v['correct']:,} | {rec} | {pre} |")
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--round", required=True)
    a = ap.parse_args()
    rnd = Path(a.round).resolve()
    res = rnd / "results"
    if not (res / "RECEIPT.txt").exists():
        raise SystemExit("No submitted results yet. Toni runs blind/run.py first.")
    for line in (res / "RECEIPT.txt").read_text().splitlines():
        h, name = line.split("  ", 1)
        if hashlib.sha256((res / name).read_bytes()).hexdigest() != h:
            raise SystemExit(f"{name} changed after it was submitted. This round can't be scored.")

    pw = getpass.getpass("Answer-key password: ")
    key = unlock(rnd / "key.locked", pw)
    meta = json.loads(key["round.json"])
    edits = None
    if (rnd / "edits.locked").exists():             # round 2: the friend hand-edited, then sealed
        edits = json.loads(unlock(rnd / "edits.locked", pw)["edits.json"])
    expected_fp = edits["data_fingerprint"] if edits else meta["data_fingerprint"]
    if fingerprint(rnd / "data") != expected_fp:
        raise SystemExit("The dataset was changed after it was planted/sealed. This round can't be scored.")

    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        for n in ("truth.csv", "truth_deposits.csv", "monitor_truth.csv"):
            (t / n).write_bytes(key[n])
        lines = score(*load_results(res / "lines"), t / "truth.csv")
        deposits = score(*load_results(res / "deposits"), t / "truth_deposits.csv")
        alarms = [{"group": tuple(x["group"].split(" / ")), "first_week": dt.date.fromisoformat(x["first_week"])}
                  for x in json.loads((res / "lines" / "summary.json").read_text())["monitor"]["alarms"]]
        monitor = score_alarms(alarms, t / "monitor_truth.csv", MONITOR_GROUP_BY)

    k, rates = meta["knobs"], meta["rates"]
    md = [f"# Blind accuracy test · {rnd.name}", "",
          f"Planted {meta['created']} · scored {dt.datetime.now().isoformat(timespec='seconds')} · "
          f"{meta['clinics']} clinics · secret seed {meta['seed']}", "",
          "## Line reconciliation (EHR charges vs. payer 835s)", "",
          f"**Recall {lines['recall']:.2%} · precision {lines['precision']:.2%}** "
          f"({lines['true_positives']:,} correct of {lines['injected']:,} planted; {lines['flagged']:,} flagged)", "",
          *table(lines), "",
          "## Cash reconciliation (835 payments vs. bank deposits)", "",
          f"**Recall {deposits['recall']:.2%} · precision {deposits['precision']:.2%}**", "", *table(deposits), "",
          "## Payer-behavior monitor", "",
          f"Detected {monitor['detected']} of {monitor['injected_shifts']} measurable shifts, {monitor['false_alarms']} false alarms, "
          f"median lag {monitor['median_lag_weeks']} weeks. *Not blind: the shift dates are fixed in the generator.*", "",
          "## What was secretly planted", "",
          "| Setting | Value |", "|---|---|",
          f"| Denial rate scale vs. normal | {k['denial_scale']:.2f}x |",
          f"| Short-pay rate | {rates['short']:.4f} |", f"| Overpay rate | {rates['over']:.4f} |",
          f"| Late-payment (timing) rate | {rates['timing']:.4f} |", f"| Rounding-noise rate | {rates['noise']:.4f} |",
          f"| Denials later won on appeal | {k['appeal_won']:.0%} |", f"| Reversal rate | {k['reversal']:.4f} |",
          f"| Duplicate-payment rate | {k['duplicate']:.4f} |", f"| Lost claims | 1 in {k['lost_per']} |",
          f"| Re-exported duplicate rows | 1 in {k['dup_rows_per']} |", "",
          "## Misses and false alarms (first 50 each)", "",
          "**Lines missed:**", "", *bullets(lines["missed"]), "",
          "**Lines false alarms:**", "", *bullets(lines["false_positives"]), "",
          "**Deposits missed:**", "", *bullets(deposits["missed"]), "",
          "**Deposits false alarms:**", "", *bullets(deposits["false_positives"]), "",
          *(hand_made(edits["edits"], res) if edits else []),
          "## What this does and doesn't prove", "",
          "- Blind: the amounts, locations, counts and rates of every problem were secret until now.",
          "- Not blind: the *kinds* of problems are ones the generator's author knows exist. Round 2 (hand-made",
          "  problems, see blind/README.md) tests kinds the author didn't anticipate.",
          "- Synthetic data. Real files will contain surprises no generator has.", ""]
    (rnd / "RESULT.md").write_text("\n".join(md))
    print(f"Scored. Line recall {lines['recall']:.2%}, precision {lines['precision']:.2%}; "
          f"deposit recall {deposits['recall']:.2%}, precision {deposits['precision']:.2%}.\nFull result: {rnd / 'RESULT.md'}")


if __name__ == "__main__":
    main()
