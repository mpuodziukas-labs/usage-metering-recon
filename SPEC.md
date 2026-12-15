# SPEC: usage-metering reconciliation

Problem: show, with a seeded generated month and a mutation check, that reconciling metered usage events against invoice lines finds every planted billing discrepancy, reports nothing on a clean month, and ties billed and expected totals to the cent.

Audience: reviewers who want a runnable check of a billing-reconciliation approach, not a billing product.

## Fixed parameters

- Billing period: 2026-03, the half-open interval [start, end) in UTC epoch seconds. Start is 2026-03-01 00:00:00, end is 2026-04-01 00:00:00.
- Money: `decimal.Decimal`. One invoice line is quantity times unit price, quantized to 0.01 with `ROUND_HALF_UP`.
- A tier limit is the inclusive top of its tier. A quantity equal to the limit prices wholly in the lower tier. The next unit prices in the next tier.
- Events of one customer that share an idempotency key count once. The same key under two customers is two events.
- Which copy is kept: the earliest copy inside the period (then by event id). If no copy is inside the period, the earliest copy overall. A later copy inside the period is a duplicate. A copy before the period is a late event. A copy at or after the period end is ignored. So a repeat whose earlier copy is before the period does not make an invoice that bills the in-period copy once look wrong, and billing both copies reads as late_event.

Price table (graduated, unit price per unit within the tier):

| Meter | Tier 0 up to | Price | Tier 1 up to | Price | Tier 2 | Price |
|---|---|---|---|---|---|---|
| input_tokens | 1000000 | 0.000004 | 5000000 | 0.0000035 | `above` | 0.000003 |
| output_tokens | 500000 | 0.00002 | 2000000 | 0.000018 | `above` | 0.000015 |
| tool_calls | 1000 | 0.005 | 10000 | 0.004 | `above` | 0.003 |

## Requirements (each is pass or fail)

- R1 There are 9 discrepancy classes: duplicate_event, late_event, missing_event, quantity_mismatch, wrong_unit_price, wrong_tier, rounding_drift, line_without_events, wrong_customer. The generator plants 3 of each, 27 in all.
- R2 The clean month (no planted discrepancy) gives 0 findings, and total billed equals total expected equals the generator's own total.
- R3 With the discrepancies planted, found equals planted exactly: the same classes, customers, meters and amounts at stake, no more and no fewer. Each finding carries class, customer, meter and the amount at stake, which is the absolute billed minus expected difference for the group. It is nonzero except for a wrong_unit_price or wrong_tier finding where the printed price or tier is wrong and the line amount is still right. Those report 0.00 on purpose: the line is wrong and no money is.
- R4 Totals tie to the cent: total billed and total expected equal the generator's own totals, and the signed differences of the findings add up to billed minus expected.
- R5 Money is `Decimal` with the explicit rounding rule above. The engine source contains no float math (the word float does not appear in it). The generator computes its answer key with its own tier and rounding code and does not import the engine.
- R6 The generator is deterministic: the same seed gives identical data, a different seed gives different data, and reversing the input order does not change the findings.
- R7 Boundaries, each tested on both sides. An event 1 second before the start is out of the period, at the start is in, 1 second before the end is in, at the end is out. A quantity equal to a tier limit is priced wholly in the lower tier, one above puts exactly one unit in the next tier. The clean month contains events at all four time edges and customers at the exact limits and one above.
- R8 With the 20 seeds after the shipped one, found equals planted and the clean month is empty (20 of 20). A test runs 25.
- R9 Hostile inputs raise `ValueError`, never pass and never end in a raw traceback: null or wrong-shape events, lines, prices or period; a missing or extra key; a null, empty, over-long or wrong-type text field; a quantity or timestamp that is null, a bool, a float, a string, negative, NaN, infinite or above 10^12; an unknown meter; a tier index that does not exist; a line for another period; an amount that is not a whole number of cents; a unit price that is zero, negative, a float or not a plain decimal string; duplicate event ids; two lines for the same customer, meter and tier; price tiers whose limits do not increase or whose last tier has a limit; no events and no lines at all. File input: an empty or whitespace-only file, invalid JSON, a NaN or Infinity constant, invalid UTF-8, nesting deep enough to overflow the parser, a missing file and a directory all raise `ValueError`. The check runs more than 60 rules and includes a control that the unmodified fixture reconciles clean.
- R10 Any unknown command-line argument to `verify.py`, `evaluate.py` or `reconcile.py` prints usage and exits 2.
- R11 `reconcile.py EVENTS LINES PRICES PERIOD` exits 0 on a clean month, 1 when it finds discrepancies, 3 on invalid input (one `error:` line, no traceback).
- R12 `/usr/bin/python3 -I verify.py` is the one command. It runs 8 checks, exits 0 and its last line is `VERIFY 8/8`. It exits 1 when any check misses. The test check runs every `tests/test_*.py` file, and a file that executes zero tests or exits nonzero is a failure. CI runs the same glob.
- R13 Mutation check: the unmodified copy passes every check, and each of 36 mutants fails the check named for it: dedupe off; period start exclusive; period start one second early; period end inclusive; period end one second early; tier limit minus one; tier limit plus one; float math; half-even rounding; each of the 9 classes silently skipped; 11 more: keep the latest copy, reverse the event id tie-break, drop the in-period preference, key not per customer, dropped copies ignore the period, dropped late copies not counted, wrong-customer match ignores the meter, ignores the tier split, missing needs no matching quantity, zero quantity rejected, duplicate amount signed; and 7 edits to `readers.py`, judged by `tests/test_readers.py`: cost tier split off by one, cost not rounded per line, cost deduplication off, cost period ignored, cost total drops a row, leakage signs swapped, leakage share taken of the expected total. The mutation run uses every check verify runs, all test files included. A mutant edit that matches zero places, several places, or changes nothing is refused.

  Not mutants, because they are equivalent edits whose output is identical for every input, so no test can tell them apart: an edit that rewrites a key into itself, and sorting findings by class only (they are already produced in customer and meter order and the sort is stable).
- R14 Repository hygiene: every source and text file is ASCII only, the required files exist, and no file names an internal tool, path or person.
- R15 README line 1 is `# usage-metering-recon`, line 2 is blank, line 3 starts with `Shows: `. Its Results block equals the output of `verify.py`, its planted-and-found table equals `python3 -I evaluate.py --table`, every count in its prose equals the command output, it says once that the data is generated, and it lists what is not covered: proration, credits, tax, currency conversion, real provider invoices.
- R16 Reader views: `python3 -I readers.py [OUTDIR]` writes `cost_report.csv` (one row per meter and tier with units, unit price and cost, then a total row) and `leakage_summary.csv` (under-billed and over-billed dollars, found and planted, with the share of the billed total, for the planted and the clean month) and prints the price table `as_of` date and `source`. The cost total equals the reconciler's expected total to the cent. On the planted month found equals planted to the cent in both directions; on the clean month both are 0.00. A second run writes the same bytes. Exit 1 if any tie fails. Tested in `tests/test_readers.py`.

## Out of scope

Proration, credits and refunds, tax, currency conversion, real provider invoices, more than one period, more than one currency, rating plans with commitments or minimums.

## Threats to the claim

Steelman (strongest case this proves nothing):
- The planted discrepancies and the reconciler come from the same author, so each planted shape is one the reconciler was built to recognise.
- The generator spaces its plants so that each customer and meter group has at most one fault. Real months have several faults in one group.
- The classification rule for a quantity difference is a match against known event quantities. It is a heuristic, and a coincidence can mislabel a finding.
- Errors can cancel. An invoice line carries a billed quantity and no event id. If a pre-period event of 50 units is billed in place of an in-period event of 50 units, the billed quantity equals the metered quantity, nothing is reported and the totals tie. The inputs cannot tell this from a correct invoice, so it is a known gap. A test pins it (an expected failure in tests/test_qa_survivors.py).

What a billing engineer would say this does not prove: it shows that a few hundred lines of Decimal arithmetic find nine fault shapes the author listed, on a month the author generated, and that 36 edits to that logic are noticed. It does not show that real invoices fit the line schema, that events arrive deduplicated by a key someone actually set, or that provider rounding is per line and half up. Proration, credits and tax change the expected amount and would each need their own rule. The seed sweep shows the result is not one lucky seed, but all seeds share one generator and one fault layout. The mutation count is a floor on test strength, not a measure of it.

Pre-mortem (how it fails in front of a screener):
- A reviewer plants two faults in one customer and meter group and gets one finding: the README limitations say two causes in one group can be reported as one quantity_mismatch.
- A reviewer changes a rule outside the 36 edits and the checks still pass: the README says other edits are not checked.
- A reviewer asks for a real provider file: the README lists real provider invoices as not covered and says nothing here reads a provider format.
- A reviewer reads "ties to the cent" as proof about real money: the README says the data is generated and a pass shows only that these planted faults are found.

## Commands

| step | command | what it proves |
|---|---|---|
| oracle | `python3 -I verify.py` | runs every check then the mutation check, exits 0 only when all pass |
| tests | `make test` | the steps in the Makefile test target pass; it prints `need: pip install pytest` and exits 1 when pytest is missing |
| mutants | `make mutants` | exit 1 if any mutant survives or if fewer than 3 are defined |
| readers | `make readers` | writes the cost report and the leakage summary under `.tmp`, exits 1 if a tie-out fails |
| regen | `make regen` | nothing is generated, a cold clone stays clean |
| check | `make check` | every tracked python file compiles and SPEC.md exists |
