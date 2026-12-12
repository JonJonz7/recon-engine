# How generic is it? Every change to `src/` each industry needed

The rule: a new industry should be a config file. When it needed code, the change is listed here with the reason, and it had to be general (useful to every industry), never an `if industry == ...` branch.

| Needed by | Change to `src/` | Why it is general |
|---|---|---|
| Healthcare (real 835s) | X12 835 adapter (`adapters/x12_835.py`) | A new file format. Any industry can add an adapter that yields rows. |
| Healthcare | Alias files, cleaners, multiple date formats, exclusions, glob inputs | Every real source has naming drift, prefixes, format changes, and out-of-scope rows. |
| Healthcare | Effective-dated rate table | Contracts, tariffs, and price lists all change on dates. |
| Healthcare | Pass 0 takes every actual with the reference; pass 5 attaches secondary actuals | Follow-up payments exist everywhere: appeals, rebills, partial captures. |
| Healthcare deposits | "Different references never pair" | Two different trace or payout ids are never the same money. |
| Healthcare | Monitor stage | Behavior shifts matter in every industry: a payer's pay ratio, a carrier's fuel billing. |
| Freight | Split payments must share the item code; only a summary line can pay several items; summary grouping runs after pass 4 | Freight data exposed three grouping bugs that would also hit healthcare on bigger data. All three are fixed in the engine. |
| Payments | `=constant` values in the column map; negative expected amounts allowed by config | Single-counterparty sources and refunds are common. |

**Freight and payments needed no industry-specific code.** Each is one YAML file plus alias files. Time to write a new config was not measured by a person, so no "hours" claim is made yet. To measure it: give someone the README and a new export, and time them.
