"""Reader views over the shipped month: a cost report for FinOps and a leakage summary for RevOps.

Standard library only. The cost report prices the metered usage the reconciler expects, one row per
meter and tier, and must tie to the reconciler's expected total to the cent. The leakage summary adds up
the signed differences of the findings by direction and sets them beside the generator's answer key.

Run: /usr/bin/python3 -I readers.py [OUTDIR]
Writes cost_report.csv and leakage_summary.csv into OUTDIR (default: the current directory).
Exit 0 when every tie-out holds, 1 when one does not, 2 on usage.
"""
import csv
import os
import sys
from decimal import ROUND_HALF_UP, Decimal

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import reconcile  # noqa: E402
import scenarios  # noqa: E402

USAGE = "usage: readers.py [OUTDIR]"
CENT = Decimal("0.01")
COST_HEADER = ["meter", "tier", "units", "unit_price", "cost", "as_of"]
LEAK_HEADER = ["month", "direction", "found", "planted", "billed_total", "found_pct_of_billed",
               "planted_pct_of_billed"]


def cost_rows(events, prices, period):
    """Return ([(meter, tier, units, unit price text, cost)], total). Each customer and meter is split
    over the tiers and each piece is rounded to the cent, as an invoice line is."""
    tiers = reconcile.parse_prices(prices)
    start, end = reconcile.period_bounds(period)
    kept, _ = reconcile.dedupe(reconcile.parse_events(events, tiers), start, end)
    qty = {}
    for e in kept:
        if reconcile.in_period(e.ts, start, end):
            qty[(e.customer, e.meter)] = qty.get((e.customer, e.meter), 0) + e.quantity
    acc = {}
    for (_, meter), q in sorted(qty.items()):
        for i, n, p in reconcile.tier_split(tiers[meter], q):
            u, c = acc.get((meter, i), (0, Decimal(0)))
            acc[(meter, i)] = (u + n, c + reconcile.line_amount(n, p))
    rows = []
    for meter in sorted(prices):
        for i, row in enumerate(prices[meter]):
            u, c = acc.get((meter, i), (0, Decimal(0)))
            rows.append((meter, i, u, row["price"], c))
    return rows, sum((r[4] for r in rows), Decimal(0))


def pct(part, whole):
    """Share of the whole as a percent, rounded half up to 2 places; 0.00 when the whole is zero."""
    if whole == 0:
        return Decimal("0.00")
    return (part / whole * 100).quantize(CENT, rounding=ROUND_HALF_UP)


def _split(deltas):
    under = sum((-d for d in deltas if d < 0), Decimal(0))
    over = sum((d for d in deltas if d > 0), Decimal(0))
    return under, over


def leakage(data):
    """{'under': (found, planted), 'over': (found, planted)} in dollars, from the reconciler and the key."""
    rep = reconcile.reconcile(data.events, data.lines, data.prices, data.period)
    found = _split([f.delta for f in rep.findings])
    planted = _split([d[3] for d in data.planted_deltas])
    return {"under": (found[0], planted[0]), "over": (found[1], planted[1]), "billed": rep.total_billed}


def _write(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def build(planted, clean):
    """Return (printed lines, ok, cost csv rows, leakage csv rows) for the planted and the clean month."""
    meta = scenarios.PRICE_META
    rows, total = cost_rows(planted.events, planted.prices, planted.period)
    expected = reconcile.reconcile(planted.events, planted.lines, planted.prices, planted.period).total_expected
    ok = total == expected
    lines = ["price table as_of %s source: %s" % (meta["as_of"], meta["source"]),
             "cost total %s reconciler expected %s tie-out %s" % (
                 reconcile.money(total), reconcile.money(expected), "OK" if ok else "FAILED")]
    cost_csv = [(m, t, u, p, reconcile.money(c), meta["as_of"]) for m, t, u, p, c in rows]
    cost_csv.append(("total", "", "", "", reconcile.money(total), meta["as_of"]))
    leak_csv = []
    for label, data in (("planted", planted), ("clean", clean)):
        res = leakage(data)
        for kind in ("under", "over"):
            found, want = res[kind]
            leak_csv.append((label, kind, reconcile.money(found), reconcile.money(want),
                             reconcile.money(res["billed"]), "%s" % pct(found, res["billed"]),
                             "%s" % pct(want, res["billed"])))
            ok = ok and found == want and (label == "planted" or found == 0)
            lines.append("leakage %s month %s-billed found %s planted %s (%s%% of billed %s)" % (
                label, kind, reconcile.money(found), reconcile.money(want), pct(found, res["billed"]),
                reconcile.money(res["billed"])))
    return lines, ok, cost_csv, leak_csv


def main(argv):
    if len(argv) > 1 or any(a.startswith("-") for a in argv):
        print(USAGE)
        return 2
    outdir = argv[0] if argv else "."
    lines, ok, cost_csv, leak_csv = build(scenarios.generate(scenarios.SEED),
                                          scenarios.generate_clean(scenarios.SEED))
    os.makedirs(outdir, exist_ok=True)
    _write(os.path.join(outdir, "cost_report.csv"), COST_HEADER, cost_csv)
    _write(os.path.join(outdir, "leakage_summary.csv"), LEAK_HEADER, leak_csv)
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
