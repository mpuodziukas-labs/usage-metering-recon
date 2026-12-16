# usage-metering-recon

Shows: reconciling metered usage events against invoice lines finds every planted billing discrepancy (found equals planted exactly, nothing extra on a clean month). It ties billed and expected totals to the cent. A mutation check shows that each rule matters.

<!-- if-then:begin sha=94b61979 -->
Reconciles billed usage against metered records and reports each planted discrepancy.

| if | then | expect |
|---|---|---|
| you want to see every planted discrepancy found; verify exits 0, no exit 1 demo exists | run `python3 -I verify.py` | exit 0, last lines below |

```text
mutant leak_signs_swapped: KILLED (must fail test_files; failed test_files)
mutant leak_share_of_expected: KILLED (must fail test_files; failed test_files)
mutants killed 36/36
PASS mutation: expected control passes and every mutant is killed; actual mutants killed 36/36
VERIFY 8/8
```

| caught | limit |
|---|---|
| planted_match found 27 of 27, missed 0, extra 0; tie_out billed 1847.67 vs expected 1766.25, difference 81.42; hostile_inputs 167/167; seed_sweep 20/20; mutants killed 36/36; VERIFY 8/8 | Errors can cancel each other; one billing period and one currency at a time. |

Exit 0 means these checks passed on this repo's own cases. It does not grade any other result.
<!-- if-then:end -->

Usage-metering reconciliation in standard-library Python 3. Token-style meters (input tokens, output tokens, tool calls) are the example domain. Prices are graduated: each tier of a meter has its own unit price.

## Pick your reading

- Engineer: the [Quickstart](#quickstart) below runs the checks and the mutation run.
- FinOps: [docs/readers/finops.md](docs/readers/finops.md) prices the usage by meter and tier and ties the total to the reconciler.
- RevOps: [docs/readers/revops.md](docs/readers/revops.md) sets found under-billed and over-billed dollars beside the planted answer key.

## Honesty Statement

The data is synthetic: it is generated from a fixed seed inside this repository and nothing is measured from a real billing system. A pass shows the reconciler finds these planted discrepancies and no others, not that it suits any particular provider.

## Quickstart

```
python3 -I verify.py
python3 tests/test_spec.py
python3 tests/test_boundary.py
python3 tests/test_qa_survivors.py
```

`verify.py` runs 8 checks and prints one line each (the mutation check prints one line per mutant first). It ends with `VERIFY N/N` and exits 1 on any miss. It needs no network and installs nothing. Any unknown argument prints usage and exits 2.

The selftest is `make selftest`, which runs `mutants.py`, the planted-breakage run.

To reconcile your own files:

```
python3 -I reconcile.py EVENTS.json LINES.json PRICES.json 2026-03
```

Exit 0 means clean, 1 means discrepancies were found, 2 means usage. Exit 3 means invalid input (empty file, bad JSON, wrong shape, negative or non-finite quantity, duplicate event ids). Invalid input prints one `error:` line and never a traceback.

## What goes in

- Usage events: event id, idempotency key, customer, meter, quantity, timestamp.
- Invoice lines: customer, meter, period, tier, billed quantity, unit price, amount.
- A price table: graduated tiers per meter. A tier limit is the inclusive top of its tier. So a quantity equal to the limit prices wholly in the lower tier, and the next unit prices in the next tier.

## Rules

- The period is the half-open interval [start, end) in UTC. An event exactly at the start is in the period. An event exactly at the end is not.
- Events of one customer with the same idempotency key count once. The same key under two customers is two events.
- The kept copy is the earliest one inside the period. A later copy inside the period is a duplicate. A copy before the period is a late event, so an invoice that bills the in-period copy once is correct. A copy at or after the end is ignored.
- Money is `decimal.Decimal`, never float. Each invoice line is quantity times unit price, rounded half up to the cent.
- Usage is billed per customer and meter. The expected amount is the sum of its tier lines.

## Discrepancy classes

The reconciler reports 9 discrepancy classes. Each finding carries the class, customer, meter and the amount at stake.

| Class | Meaning |
|---|---|
| duplicate_event | an event repeated under one idempotency key was billed twice |
| late_event | an event from before the period start was billed in this period |
| missing_event | an in-period event was left off the invoice |
| quantity_mismatch | billed quantity differs from metered quantity for another reason |
| wrong_unit_price | quantity and tiers are right, a unit price is not |
| wrong_tier | the quantity is right, units are billed in the wrong tier |
| rounding_drift | a line amount differs from its rounded quantity times price |
| line_without_events | an invoice line for a customer and meter that has no events |
| wrong_customer | usage was billed to a different customer |

## Planted and found

The generator makes a clean month, then plants 3 of each class, 27 planted discrepancies in all. The planted list is the answer key: found must equal planted exactly, with zero extra findings on the clean month. The table is printed by `python3 -I evaluate.py --table`.

| Class | Planted | Found | Amount at stake |
|---|---:|---:|---:|
| duplicate_event | 3 | 3 | 28.73 |
| late_event | 3 | 3 | 4.69 |
| missing_event | 3 | 3 | 14.06 |
| quantity_mismatch | 3 | 3 | 0.29 |
| wrong_unit_price | 3 | 3 | 10.19 |
| wrong_tier | 3 | 3 | 2.50 |
| rounding_drift | 3 | 3 | 0.03 |
| line_without_events | 3 | 3 | 54.05 |
| wrong_customer | 3 | 3 | 110.36 |
| total | 27 | 27 | 224.90 |

## Results

```
PASS clean_month: expected 0 findings and billed == expected; actual 0 findings, 1719.97 billed, 1719.97 expected
PASS planted_match: expected found equals planted exactly (27); actual found 27, planted 27, missed 0, extra 0
PASS tie_out: expected totals equal the key and finding deltas sum to the difference; actual billed 1847.67, expected 1766.25, difference 81.42
PASS hostile_inputs: expected every bad input raises ValueError, never passes (60 or more rules); actual 167/167 rules hold
PASS seed_sweep: expected found equals planted and the clean month is empty for 20 seeds; actual 20/20 seeds match
PASS generator_determinism: expected same seed gives the same data; input order does not change the findings; actual data same, order same
PASS test_files: expected every test file runs more than 0 tests and exits 0; actual ran 119 tests in 4 files, exit 0
control copy: passes all checks
mutant dedupe_off: KILLED (must fail planted_match; failed planted_match, tie_out, seed_sweep, test_files)
mutant period_start_exclusive: KILLED (must fail test_files; failed clean_month, planted_match, tie_out, seed_sweep, test_files)
mutant period_start_one_early: KILLED (must fail test_files; failed clean_month, planted_match, tie_out, seed_sweep, test_files)
mutant period_end_inclusive: KILLED (must fail test_files; failed clean_month, planted_match, tie_out, seed_sweep, test_files)
mutant period_end_one_early: KILLED (must fail test_files; failed clean_month, planted_match, tie_out, seed_sweep, test_files)
mutant tier_limit_minus_one: KILLED (must fail test_files; failed clean_month, planted_match, tie_out, hostile_inputs, seed_sweep, test_files)
mutant tier_limit_plus_one: KILLED (must fail test_files; failed clean_month, planted_match, tie_out, seed_sweep, test_files)
mutant float_math: KILLED (must fail clean_month; failed clean_month, planted_match, tie_out, seed_sweep, test_files)
mutant rounding_half_even: KILLED (must fail clean_month; failed clean_month, planted_match, tie_out, seed_sweep, test_files)
mutant skip_duplicate_event: KILLED (must fail planted_match; failed planted_match, tie_out, seed_sweep, test_files)
mutant skip_late_event: KILLED (must fail planted_match; failed planted_match, tie_out, seed_sweep, test_files)
mutant skip_missing_event: KILLED (must fail planted_match; failed planted_match, tie_out, seed_sweep, test_files)
mutant skip_quantity_mismatch: KILLED (must fail planted_match; failed planted_match, tie_out, seed_sweep, test_files)
mutant skip_wrong_unit_price: KILLED (must fail planted_match; failed planted_match, tie_out, seed_sweep, test_files)
mutant skip_wrong_tier: KILLED (must fail planted_match; failed planted_match, tie_out, seed_sweep, test_files)
mutant skip_rounding_drift: KILLED (must fail planted_match; failed planted_match, tie_out, seed_sweep, test_files)
mutant skip_line_without_events: KILLED (must fail planted_match; failed planted_match, tie_out, seed_sweep, test_files)
mutant skip_wrong_customer: KILLED (must fail planted_match; failed planted_match, seed_sweep, test_files)
mutant dedupe_keep_latest: KILLED (must fail test_files; failed test_files)
mutant dedupe_tiebreak_id_reversed: KILLED (must fail test_files; failed test_files)
mutant dedupe_ignores_period_preference: KILLED (must fail test_files; failed test_files)
mutant dedupe_key_not_per_customer: KILLED (must fail test_files; failed test_files)
mutant dropped_ignores_period: KILLED (must fail test_files; failed test_files)
mutant dropped_late_not_counted: KILLED (must fail test_files; failed test_files)
mutant wc_ignores_meter: KILLED (must fail test_files; failed test_files)
mutant wc_ignores_vector: KILLED (must fail test_files; failed test_files)
mutant missing_requires_nothing: KILLED (must fail test_files; failed test_files)
mutant zero_qty_rejected: KILLED (must fail test_files; failed test_files)
mutant duplicate_amount_signed: KILLED (must fail test_files; failed test_files)
control readers copy: passes all checks
mutant cost_tier_boundary_off_by_one: KILLED (must fail test_files; failed test_files)
mutant cost_rounds_unrounded: KILLED (must fail test_files; failed test_files)
mutant cost_dedupe_off: KILLED (must fail test_files; failed test_files)
mutant cost_period_ignored: KILLED (must fail test_files; failed test_files)
mutant cost_total_drops_last_row: KILLED (must fail test_files; failed test_files)
mutant leak_signs_swapped: KILLED (must fail test_files; failed test_files)
mutant leak_share_of_expected: KILLED (must fail test_files; failed test_files)
mutants killed 36/36
PASS mutation: expected control passes and every mutant is killed; actual mutants killed 36/36
VERIFY 8/8
```

A test fails when this block or the table above differs from the program output.

- The totals tie to the cent: the findings' signed differences add up to billed minus expected.
- 20 seeds other than the shipped one each give found equal to planted, and an empty clean month.
- Seeds 21 to 320 after the shipped one (300 more than verify runs) were run once by review with 0 failures. Run `python3 -c "import evaluate as e, scenarios as s, reconcile as r; from collections import Counter as C; print(sum(C(e.found_key(e.run(r, d))) != C(d.planted) or bool(e.run(r, c).findings) for d, c in ((s.generate(s.SEED + k), s.generate_clean(s.SEED + k)) for k in range(21, 321))), 'failures in 300 seeds')"` from the repository root. It prints `0 failures in 300 seeds`.
- The mutation check weakens one rule per copy of the engine. It has 36 mutants. They are dedupe off, the period edge on the wrong side in both directions, and the tier boundary off by one in both directions. They also include float math and a different rounding mode. Each of the 9 classes is also silently skipped, and 11 edits cover the dedupe, wrong-customer, missing-event, zero-quantity and amount rules. The last 7 are edits to `readers.py`. They cover the cost report tier split, rounding, deduplication, and period and total. They also cover the sign and denominator of the leakage summary. The reader edits are scored by `tests/test_readers.py`. It scores every check `verify.py` runs, test files included. A clean control copy of each file must pass. Each mutant must fail the check named for it.
- The boundary tests run an event at the exact start and end of the period. They also run a quantity at the exact tier limit and one above it.
- Every file `tests/test_*.py` is run by `verify.py` and by CI. A test file that executes zero tests, or exits nonzero, fails `verify.py`.

## Not covered

- Proration (partial periods, mid-month plan changes).
- Credits, refunds and adjustments.
- Tax.
- Currency conversion.
- Real provider invoices. Nothing here reads a provider format.

## Limitations

- One billing period at a time, one currency, UTC timestamps in whole seconds.
- Classification of a quantity difference is by matching it to a repeated event, a pre-period event or an in-period event. Two causes in one customer and meter group in the same month can be reported as one quantity_mismatch.
- A wrong_customer finding needs the same meter and the same tier split on both sides. Otherwise the billed line is reported as line_without_events and the unbilled usage as missing_event.
- Errors can cancel. An invoice line holds a billed quantity and no event id. Take events of 100 units, 50 units and 50 units inside the period and one event of 50 units from before it. An invoice that bills 200 units, with the pre-period 50 units standing in for one missing in-period 50 units, reports nothing and the totals tie. The inputs cannot tell it from a correct invoice. A test in `tests/test_qa_survivors.py` pins this as a known gap.
- A price fault on one tier can hide a rounding fault on another tier of the same customer and meter. Only the wrong_unit_price finding is reported.
- An invoice line with no events is labelled wrong_customer when its meter and tier split match another customer's unbilled usage, even by coincidence.
- When a repeated event and a pre-period event of the same size both explain an extra billed quantity, the duplicate label wins.
- A wrong_unit_price or wrong_tier finding reports an amount at stake of 0.00. This happens when the printed price or tier is wrong and the line amount is still right.
- A path that starts with a dash is read as a flag, so `reconcile.py` prints usage and exits 2. Write `./-name.json` instead.
- The mutation check covers 36 edits. Other edits are not checked.
- Hostile-input rules are stated in SPEC.md. Inputs outside those rules are not promised to fail cleanly.

## Trade-offs

- Chose to match events to invoice lines by group (customer and meter) over matching event by event. The reason: an invoice line carries a quantity and no event id. Cost: errors that cancel inside one group are invisible (see Failure modes).
- Chose `decimal.Decimal` with half-up rounding over float or integer micro-units because the sub-cent prices must round the way an invoice does. Cost: slower arithmetic and a rounding convention that a real provider may not share ([0002](docs/decisions/0002-decimal-half-up-no-float.md)).
- Chose a half-open period and an earliest-in-period kept copy over a closed interval or earliest-overall. The reasons: boundary events must bill once, and a pre-period retry must not make a correct invoice look wrong. Cost: the label depends on the idempotency key being honest ([0001](docs/decisions/0001-half-open-period-and-kept-copy.md)).
- Chose a generator that does its own math and plants a known answer key over testing the engine against its own output. The reason: a shared bug would otherwise cancel. Cost: the key covers only the 9 planted shapes ([0003](docs/decisions/0003-independent-answer-key-and-mutation-check.md)).
- Chose 36 hand-written one-edit mutants over a general mutation tool because each mutant names the check that must catch it. Cost: edits outside the list are not checked.

## Failure modes

- False pass, a rule silently off: dedupe disabled, a period edge moved, a tier limit shifted, float math, a class never emitted. Caught by the mutants `dedupe_off`, `period_end_inclusive`, `tier_limit_plus_one`, `float_math` and `skip_<class>`, each of which must turn `verify.py` red.
- False pass, an empty test run: a test file that runs zero tests. Caught by the `test_files` check in `verify.py`, which fails on zero tests or a nonzero exit.
- False pass, a noisy reconciler: findings on the clean month. Caught by `clean_month` and the `extra` count in `planted_match`.
- False pass, accepted bad input: a negative, NaN, bool or float quantity, a duplicate event id. Caught by `hostile_inputs` (167 rules) and exit 3 from `reconcile.py`.
- False pass that is not caught: errors that cancel inside one customer and meter group. An example is a pre-period event billed in place of a missing in-period one of the same size. `tests/test_qa_survivors.py::test_gap_is_real_the_wrong_invoice_reports_nothing_and_totals_tie` pins it as a known gap.
- False fail, a boundary second or a half cent: an event at the exact period end, or a line that rounds on an exact half. Caught by `tests/test_boundary.py` and the mutants `period_start_one_early` and `rounding_half_even`, which keep the engine on the stated convention.
- False fail, a retry from the previous month: billing the in-period copy once is correct. Pinned by `test_in_period_copy_billed_once_is_a_correct_invoice`.

## Prior art

- `getlago/lago`: open-source metering and usage-based billing API. It is a billing system that produces invoices; this repo checks an invoice against the events, and plants its own discrepancies to prove the check.
- `ietf-wg-httpapi/idempotency`: the Idempotency-Key HTTP header field draft. The per-customer idempotency key here follows the same idea, applied after the fact to find repeats that were billed anyway.
- `boxed/mutmut`: a general mutation-testing tool for Python. This repo uses 36 named one-edit mutants instead, each tied to the check that must catch it.
- The `decimal` module in the Python standard library, used for the money rules.

Decision records are in [docs/decisions](docs/decisions/).

Requirements: Python 3, pytest
