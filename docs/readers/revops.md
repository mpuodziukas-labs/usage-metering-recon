The data here is synthetic; what transfers is the rules (the sign of a billing difference, per-line cent rounding, duplicate and period-edge handling) and the tie-out of found dollars to planted dollars.

# RevOps reading: leakage found versus planted

One command, from the repository root:

```
python3 -I readers.py
```

It writes `leakage_summary.csv` and `cost_report.csv` into the current directory and prints:

```
leakage planted month under-billed found 16.56 planted 16.56 (0.90% of billed 1847.67)
leakage planted month over-billed found 97.98 planted 97.98 (5.30% of billed 1847.67)
leakage clean month under-billed found 0.00 planted 0.00 (0.00% of billed 1719.97)
leakage clean month over-billed found 0.00 planted 0.00 (0.00% of billed 1719.97)
```

Under-billed dollars are the invoice lines that charged less than the metered usage prices to. Over-billed dollars are the ones that charged more. Each is added up from the signed difference of every finding, then set beside the planted answer key, which the generator computes with its own code. On the planted month found equals planted to the cent. On the clean month both are zero. The share is of the billed total for that month. The command exits 1 if any of these ties fails.

## What it does not show

- A wrong-customer finding nets to zero here, because the same dollars are over-billed to one customer and under-billed to another. It is counted in neither direction.
- Planted means the discrepancies the generator put in. It says nothing about how often a real invoice has them.
- Two faults that cancel inside one customer and meter group are invisible to this view.
- No credits, proration, tax or currency conversion, and no collection or dispute outcome.

## When not to use it

- To size recoverable money: found dollars on a generated month are not a recovery estimate.
- To rank customers: the shares are for one month and one set of planted faults.
- On a real invoice file: nothing here reads a provider format.
