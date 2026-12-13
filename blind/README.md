# Blind accuracy test

The repo's headline results use answer keys written by the same person who wrote the engine. This kit removes that weakness. **A friend plants the problems and holds the answer key; Toni runs the engine without seeing it; the friend scores.**

Needs only Python 3 and the Mac's built-in `openssl`. Each round takes about 5 minutes of the friend's time and 3 minutes of computer time. Keep rounds on the SSD (`/Volumes/SSD/data/blind-test/`), never in this repo.

## Round 1 · secret amounts, counts and rates (about 10 minutes total)

**Friend, at Toni's Mac (Toni looks away):**
```
cd /Volumes/SSD/dev/recon-engine
python3 blind/plant.py --out /Volumes/SSD/data/blind-test/round-1
```
- Pick a password (8+ characters) and keep it to yourself.
- The script builds a new dataset with a secret random seed and secret problem rates:
  - denials scaled 0.4–1.8x;
  - short-pays, overpays, late payments, reversals and duplicates, each sometimes switched off entirely;
  - lost claims, duplicated export rows, appeal win rates.
- It shows nothing about what it planted, and locks the answer key in `key.locked`.

**Toni:**
```
python3 blind/run.py --round /Volumes/SSD/data/blind-test/round-1
```
- This runs both reconciliations with no answer key.
- It writes a receipt so the results can't be changed afterwards.

**Friend:**
```
python3 blind/score.py --round /Volumes/SSD/data/blind-test/round-1
```
- Enter the password. It checks that neither the dataset nor the results were changed.
- It writes `RESULT.md`: recall and precision per problem type, the secret settings, and every miss and false alarm.

## Round 2 · problems Toni never designed for (the real test)

Round 1 only varies problems the generator already knows how to make. Round 2 lets the friend invent problems.

1. **Friend:** run `plant.py` again into a new folder (`round-2`).
2. **Friend:** make 5–15 hand edits in `round-2/data/`.
   - Use a plain-text editor: TextEdit (Format → Make Plain Text) or VS Code. **Not Excel**, which rewrites the whole file.
   - Log each edit in a copy of `blind/edit_log_template.csv`, one row per edit:
     - `file`: for example `charges_export.csv` or `bank/operating_2026-03.csv`;
     - `line`: the line number your editor shows. Leave it blank for deleted lines;
     - `id`: the row's `Line Ctrl #` (charges) or `Bank Ref` (bank). For a deleted row, copy the id before deleting;
     - `what_i_did`: plain words.

   Ideas, from the kind of thing real exports do (invent your own too):
   - Change a charge amount, CPT code, date, units or insurance name (try a new misspelling).
   - Delete a charge line, or copy a line so it appears twice.
   - Change, delete or invent a bank deposit; change a deposit date by a few weeks.
   - Put a stray space or `$` sign where it shouldn't be.
3. **Friend:** seal the log. This encrypts it with the same password and deletes the plain-text copy:
   ```
   python3 blind/seal.py --round /Volumes/SSD/data/blind-test/round-2 --log my_edits.csv
   ```
4. **Toni:** `python3 blind/run.py --round .../round-2`
5. **Friend:** `python3 blind/score.py --round .../round-2`.
   - `RESULT.md` gains a "Round 2" table: each hand-made problem, whether the engine pointed at it, and the label it used.
   - Hand edits also disturb the automatic answer key a little, so in round 2 read the Round 2 table, not the automatic percentages.

## How to read and use the result
- **Recall:** of the problems planted, how many were found. **Precision:** of what was flagged, how much was right.
- Every miss in `RESULT.md` is worth a written explanation, and a test, if it reveals a real gap.
- **Public wording:** "In a blind test, a third party planted N problems I couldn't see; the engine found X% with Y% precision." Always add "synthetic data."

## Honest limits
- Round 1 is blind to amounts, locations, counts and rates, not to problem types.
- Round 2 is limited by the friend's imagination. Different friends find different things.
- The payer-behavior monitor's shifts are fixed in the generator, so its score here is not blind.
- Toni has access to the machine. The design makes peeking hard and detectable (receipts, fingerprints), not impossible. It is an honesty tool, not a vault.
