# recon-engine

One reconciliation engine, small per-industry config files. The stages never change; the config says which columns mean what, how close is close enough, and what each break is called in that industry.

```
ingest → normalize → validate → net reversals → duplicates → match (passes 0–4) → classify → report
```

## Run it

```bash
make test   # 26 tests
make demo   # generate synthetic data, reconcile, drill into the largest break
```

## Result on synthetic data (healthcare config, seed 7)

| Headline | Value |
|---|---|
| Records | 1,001 billed claim lines vs. 994 remit lines |
| Breaks flagged | 96, worth $3,683.39 |
| Quarantined rows | 4 (blank payer ×2, reused remit id, no contract rate) |
| Precision / recall | 100% / 100% (100 injected problems) |
| Runtime | about 0.3 s |

**Read this honestly.** These scores are against an answer key that I wrote, on data I generated. They show that the engine does what it was designed to do, including on traps that should *not* be flagged: 20 rounding differences, 6 small date shifts, 4 reversed-and-reposted payments, 4 claims paid as one bundled line, and 10 recent claims that are not overdue yet. Real data will score lower, and that is expected.

## What each stage does

| Stage | Rule |
|---|---|
| Ingest | Stores an untouched, read-only copy of each input, named by its SHA-256, plus `store/manifest.jsonl`. The run reads the stored copy. The same bytes are never stored twice, and re-runs produce byte-identical outputs. |
| Normalize | Maps columns to one common record. Money is `Decimal` (floats refused, Excel numbers kept as text). Keys are trimmed and lowercased, and Excel's `.0` is stripped. An optional rate table prices the expected side (rate × units). |
| Validate | Duplicate ids, impossible dates, negative expected amounts. Bad rows go to `quarantine.csv` with a reason. Nothing is dropped silently. |
| Match | Pass 0 reference id (claim line, trace number, payout id), pass 1 exact, pass 2 tolerance, pass 3 one-to-many by group totals (never a subset search), pass 4 key pairing inside the timing window. Every match records its pass and a score. |
| Classify | One label per record, in a fixed order: reversal, duplicate, missing actual or pending, missing expected, denial, timing, short-pay, overpay, within tolerance. Contractual adjustments (CO-45) and patient responsibility (PR) are never denials. |
| Report | Breaks ranked by dollars, then age. `report.md`, `breaks.csv`, `findings.csv`, `matches.csv`, `quarantine.csv`, `summary.json`. Every finding lists its source rows. `python -m recon trace --record-id X` prints them. |

## Configs

`configs/healthcare.yaml`: billed claim lines, priced from a contract rate table, vs. 835-style remit lines. Labels: underpayment, unpaid_claim, duplicate_payment, and so on.

Planned for week two: freight (carrier invoices vs. rate tables) and fintech (ledger vs. processor payouts), each timed; a monitor stage for shifts in payer behavior; an 835 file adapter; PLB adjustments and corrected claims; and the `breaks` / `payment_lag` output contract.

## Limits (not handled yet)

- Real X12 835 files (the CSV stands in for a parsed 835).
- Allocating provider-level (PLB) adjustments to claims, recoupments, and multi-currency.
- Partial reversals (a reversal for a different amount than the original).
- PHI controls beyond running locally. Public data here is synthetic only.

## Security

Synthetic data only in this repo. No real patient data and no employer data. `store/` and `out/` are git-ignored.
