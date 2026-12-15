The data here is synthetic; what transfers is the rules (graduated tiers, per-line cent rounding, duplicate and period-edge handling) and the tie-out of the cost total to the reconciler's expected total.

# FinOps reading: cost by meter and tier

One command, from the repository root:

```
python3 -I readers.py
```

It writes `cost_report.csv` and `leakage_summary.csv` into the current directory and prints:

```
price table as_of 2026-03-01 source: synthetic example tariff, not a vendor price list
cost total 1766.25 reconciler expected 1766.25 tie-out OK
```

`cost_report.csv` has one row per meter and tier with `units`, `unit_price`, `cost` and `as_of`, then a `total` row. The cost of each customer and meter piece is rounded to the cent the way an invoice line is, then added up, so the total equals the reconciler's expected total exactly. The command exits 1 if the two differ. A second run writes the same bytes.

## What it does not show

- It prices the usage the reconciler expects, not what was billed. Billed versus expected is the RevOps reading.
- The price table is an example tariff with an `as_of` date and a `source` stored beside it. It is not a vendor price list, and the date is a label, not a price history.
- No credits, proration, tax, currency conversion or committed-spend discounts.
- One billing period and one currency.

## When not to use it

- To forecast spend: it reads one generated month and has no trend.
- To check a real invoice: nothing here reads a provider format.
- To compare vendors: the tariff is an example, not a quote.
