# The reconciliation engine, in plain English

Written so a 4th grader can follow it.

## The problem

A doctor's office sees a patient and sends the bill to the insurance company. The office knows what it *should* get, because the price is in a contract. Weeks later the insurance company sends money and a computer file (called an **835**) saying what it paid. Sometimes it pays the right amount. Sometimes it:

- pays **less** than the contract says (an "underpayment"),
- pays **nothing** and says no (a "denial"),
- pays **late**,
- pays **twice**,
- or pays and then **takes it back**.

The same thing happens to shipping companies (a carrier bills more than the agreed rate) and online stores (the card processor pays out less than the store's records say).

Checking every line by hand is slow. A big business has hundreds of thousands of lines, so people don't check, and money slips away.

## What the engine does, step by step

1. **Collect the files.** It takes a fingerprint of each file, so the same file is never counted twice.
2. **Clean them up.** Payer names are written many ways ("BCBS," "Blue Cross") and dates come in different styles. It makes them all the same.
3. **Throw out broken rows**, and keep a list of what it threw out and why.
4. **Cancel out take-backs.** If a payment was given and then taken back, the two cancel.
5. **Find doubles.** It spots the same payment showing up twice.
6. **Match.** It pairs each thing you expected with the money that came, from the surest match to the least sure:
   - same reference number,
   - same amount,
   - close enough amount,
   - several small payments adding up to one bill,
   - and a few more careful steps.
7. **Name every difference.** Each one gets a label: denial, underpaid, overpaid, late, missing, duplicate.
8. **Watch for patterns.** Each week it checks whether any payer is suddenly paying a smaller share than usual. It found all 13 hidden pattern changes, with no false alarms.
9. **Report.** It writes a clear report and a standard file the FP&A project reads.

## One engine, many businesses

The steps above never change. Each business gets a small **settings file** that says which column is the amount, which is the date, how close is "close enough," and what to call each difference in that industry. Healthcare, freight, and payments each needed only their own settings file.

## How well did it work?

On made-up data with problems hidden on purpose, it found every hidden problem in all three industries without false alarms. Healthcare alone had about 326,000 expected lines and 310,000 payment lines, done in about a minute.

**Be careful with that score.** The same person who wrote the engine also hid the problems. So 100% means "it follows the rules it was given." It does not mean "it would catch everything in real life." Real data will surprise us. The honest test is running it at a real office, with permission.

## Words you might see

| Word | Meaning |
|---|---|
| Reconcile | Line up two records of the same money and explain every difference |
| 835 | The file an insurance company sends saying what it paid |
| Denial | The insurer said no and paid nothing |
| Underpayment | The insurer paid less than the contract says |
| Break | Any difference the engine found |
| Config | The settings file for one industry |
| Precision / recall | Of what it flagged, how much was right / of what was hidden, how much it found |
