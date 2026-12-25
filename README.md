# recon-engine

**One reconciliation engine that works across industries by swapping a small config file: healthcare insurance payments, freight invoices, and payment-processor settlements.** Tested on mid-size synthetic data (up to 357,000 rows a side) with planted problems.

> **In plain English.** When a business expects to be paid, it writes down how much. Later the money arrives, sometimes in a different amount, late, twice, or not at all. "Reconciling" means lining up what you expected with what you got and explaining every difference. Doing it by hand for hundreds of thousands of lines is slow, so people skip it and lose money. This program lines them up automatically, names each difference ("the insurance company denied this one," "this one was paid twice," "this one is late"), and notices when a payer quietly starts paying less than before. The same program works for doctors' offices, shipping companies, and online stores. Only the settings file changes. More in [PLAIN_ENGLISH.md](PLAIN_ENGLISH.md).

Its output feeds the companion [FP&A automation](https://github.com/JonJonz7/fpa-automation) project, which turns the differences into revenue-leakage reporting and a cash forecast.

```
ingest → normalize → validate → net reversals → duplicates → match (passes 0–5) → classify → monitor → report + output contract
```

## Run it

```bash
git clone https://github.com/JonJonz7/recon-engine && cd recon-engine
python3 -m venv .venv && source .venv/bin/activate      # Python 3.11 or newer
pip install pydantic pyyaml openpyxl pytest
make test        # 53 tests, including all four reconciliations end to end on small data
make demo        # generate mid-size data (~1 min), run all four, drill into the largest break
```

## Rules as code: review a rule change before it moves money

Matching rules are financial controls. Widening a tolerance from $1 to $25 is a
one-line YAML edit that can quietly turn real underpayments into "matched". In
most finance teams that change gets an email approval and a glance at a
spreadsheet. Here it goes through code review, with evidence:

- **`recon test-rules`**: unit tests for rules. Each case is a few hand-written
  rows and the label a rule demands ("zero pay with only CO-45 is not a denial";
  "$1.01 short is an underpayment"). If a config edit breaks a rule, the failure
  names the rule. 22 cases ship in [rules/](rules/).
- **`recon diff`**: re-runs the same stored inputs under the old rules and the
  new ones. It reports which records change label, the breaks and dollars the
  change would **hide** or **add**, payer-monitor alarms gained or silenced, and,
  with an answer key, precision and recall before and after. Verdict: block,
  needs sign-off, or pass. It posts one sticky PR comment.
- **Change record**: `change_record.json` holds the config hashes for both
  versions, the input file hashes, run ids, git commits, transitions, the verdict
  and an `approved_by` slot. A SHA-256 over all of it makes it tamper-evident.
  This is the evidence an auditor asks for under SOX IT general controls
  (change management).

```bash
make rules                     # 22/22 rule cases
make demo-rules                # 5 realistic rule-change PRs on small data (~80 s)
python -m recon diff --config configs/healthcare.yaml --base-ref origin/main --as-of 2026-06-30 --truth data/healthcare/truth.csv
```

| Rule change (one YAML line) | Verdict | What `recon diff` showed |
|---|---|---|
| widen amount tolerance $1 → $25 | block | hides 608 real breaks ($4,555); recall 100% → 79% |
| treat every CO code as "not a denial" | block | 1,419 records change; denials become underpayments; recall → 51% |
| call claims unpaid after 30 days, not 45 | block | adds 252 breaks ($18,354) that are still in the normal payment window |
| raise payer-monitor threshold z 4 → 8 | needs sign-off | 0 records change, but the Summit pay-cut alarms fire 1–2 weeks later |
| rename a report label | pass | 0 records change |

CI wiring: [examples/rule-change-check.yml](examples/rule-change-check.yml).
Limit: the diff re-runs the old *config file*; an edited alias or fee-schedule
file is read at its new version on both sides.

## Results on mid-size synthetic data

Measured on an Intel Mac with 8 GB of RAM. Peak memory for the largest run was 1.2 GB.

| Reconciliation | Expected side | Actual side | Breaks flagged | Planted problems found | Runtime |
|---|---|---|---|---|---|
| Healthcare lines: EHR charges priced from the fee schedule vs. payer 835s | 325,953 charge lines (24,967 self-pay excluded) | 310,323 remit lines in 611 files | 26,757, $1,560,881 | 28,680 / 28,680, none false | 65 s |
| Healthcare cash: 835 payments vs. bank credits | 607 payments | 601 bank credits (291 other rows excluded) | 17, $161,645 | 18 / 18 | 4 s |
| Freight audit: TMS-rated charges vs. carrier invoices | 232,958 charge lines | 230,156 invoice lines in 96 CSV and XLSX files | 12,045, $3,200,914 | 12,121 / 12,121 | 42 s |
| Payments: merchant ledger vs. processor balance transactions | 354,587 entries | 357,050 transactions in 13 files | 3,775, $184,683 | 14,675 / 14,675 | 63 s |

The monitor caught all 13 measurable payer-behavior shifts in healthcare with 0 false alarms, in the week they started. In freight it caught the one fuel-surcharge shift with 0 false alarms, 3 weeks after it started: the fuel index swings week to week, so it takes longer to be sure.

### How to read these numbers

- The data is synthetic, and **I wrote both the generators and the answer keys**. The answer keys apply the business rules stated in each config (tolerances, delays, what counts as a denial), independently of the engine's matching code.
- 100% means the engine agrees with those rules on every planted case. It does not mean it would score 100% on real data. Real data will have problems no generator thought of.
- The scores were not 100% at first. The first mid-size runs found **three real engine bugs**, each now fixed with a test:
  - grouping a denial with a different service line because their amounts happened to add up;
  - a claim-level line taking line items before line-level pairing could run;
  - two unrelated charges coincidentally summing to one invoice line.
  This is the point of realistic data: it found bugs the small, tidy data never hit.

### Blind test (removes the self-graded weakness)

`blind/` lets a third party plant problems with secret rates, and hand-make new ones, while holding a password-locked answer key. You run the engine without seeing the key, and they score it. See [blind/README.md](blind/README.md). Results from real blind rounds will be added here.

## What "messy" means here

Each item below is something real exports do. Each one is generated on purpose and handled by config, not by code written for one case.

| Mess | Where | How the engine handles it |
|---|---|---|
| The same payer or carrier named 3–4 ways across files | All | Alias file per field. An unknown new name is quarantined with "add it to the alias file", not guessed. |
| Export format changed mid-year (dates, `$1,234.00`) | EHR export | Several date formats are tried in order; money parsing handles `$`, commas, and `(credits)` |
| Claim ids with and without prefix, leading zeros, `BOL#` prefixes | 835s, invoices | Per-field cleaners (regex substitute or extract) |
| Out-of-scope rows (self-pay, debits, card settlements, interest) | EHR export, bank | Exclusions, counted separately from errors |
| Re-run exports repeating rows; overlapping monthly files | EHR, processor | Duplicate ids quarantined with the location of the first copy |
| The same 835 delivered twice; a re-sent envelope | 835s | Identical bytes skipped by hash; a re-sent envelope quarantined line by line |
| Effective-dated contracts (Jan 1 and Apr 1 rate changes) | Fee schedule (XLSX) | The rate table has effective-from and effective-to columns |
| Denial, then a paid appeal on a second remit | 835s | Judged on the line's total; anchored on the latest remit |
| Reversal (CLP status 22) plus repost, sometimes corrected | 835s, freight credit memos | Pairs are netted before duplicate detection |
| Payer sends no line control numbers or no service lines | 835s | Falls back to keys and dates; claim-level lines pay their claim's group |
| Deductible months: $0 paid with PR-1 | 835s | Not a denial. Patient responsibility counts toward the settled amount. |
| Different time zones (UTC ledger vs. US Eastern processor) | Payments | Date tolerance |
| Carrier bills on delivery date | Freight | Date tolerance (7 days) |
| Schema drift (processor renamed "charge" to "payment") | Payments | Alias file |
| Bank descriptions that carry, truncate, or lack the trace number | Bank | Regex extraction; different trace numbers never pair |

## Stages

| Stage | Rule |
|---|---|
| Ingest | Files or globs, in CSV, XLSX, or X12 835. Each input gets an untouched read-only copy named by its SHA-256, plus `store/manifest.jsonl`, and runs read the stored copy. Re-runs give byte-identical outputs. |
| Normalize | Column map, constants (`=payco`), composite keys, cleaners, aliases, multiple date formats, exclusions, and an effective-dated rate table that prices the expected side. Money is `Decimal`; floats are refused. |
| Validate | Duplicate ids, dates after the as-of date or impossibly old, negative expected amounts (unless the config allows refunds). Failures go to `quarantine.csv` with a reason. Nothing is dropped silently. |
| Match | Pass 0 reference id (every actual carrying it joins). Pass 1 exact. Pass 2 tolerance. Pass 3 one-to-many by group totals: a summary line paying several items, or split payments of one item. Pass 4 key pairing inside the timing window. Pass 4b a summary line takes the rest of its group even when the total is short. Pass 5 a secondary remit attaches to its line. Two different references never pair. |
| Classify | One label per record, in a fixed order: reversal, duplicate, missing actual or pending, missing expected, denial, timing, short-pay, overpay, within tolerance. |
| Monitor | Weekly pay ratio per party and item against a robust baseline (median and MAD of unflagged weeks). Alarms after 2 unusual weeks in a row. Scored against planted shifts. |
| Report | `report.md`, ranked `breaks.csv`, `findings.csv`, `matches.csv`, `quarantine.csv`, `summary.json`. `python -m recon trace --record-id X` prints the source rows behind any finding. |
| Contract | `out/<run>/contract/`: `breaks` and `payment_lag` as CSV and Parquet, plus `contract.json` (version 1.0.0). Record ids are hashed. The FP&A system reads only these files. |

## Configs

| Config | Compares |
|---|---|
| `healthcare.yaml` | EHR charge lines (priced from the contracted fee schedule) vs. 835 service lines |
| `healthcare_deposits.yaml` | 835 payments (BPR/TRN) vs. operating-account credits |
| `freight.yaml` | TMS-rated load charges vs. carrier invoice lines |
| `fintech.yaml` | Merchant ledger vs. card-processor balance transactions |

[GENERICITY.md](GENERICITY.md) lists every code change each new industry needed, and why.

## Limits (not handled yet)

- Allocating PLB provider-level adjustments, such as recoupments, back to the claims they recover. A recouped duplicate payment is still flagged as a duplicate.
- Secondary payers and crossover claims, capitation, and multi-currency.
- Partial reversals, where a reversal amount differs from the original payment.
- Memory: everything is held in RAM (1.2 GB at this size). Several million rows would need DuckDB-backed matching.
- PHI: run real data only locally. Public data here is synthetic only.

## Security

Synthetic, fictional data only. No real patient data and no employer data. `store/`, `out/`, and generated data are git-ignored.
