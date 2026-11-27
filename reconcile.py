"""Reconcile metered usage events against invoice lines for one billing period.

Standard library only, no network. Money is decimal.Decimal, rounded half up to the cent on each
invoice line. The period is the half-open interval [start, end) in UTC epoch seconds. A tier limit is
the inclusive top of its tier: a quantity equal to the limit prices wholly in the lower tier.

Run: /usr/bin/python3 -I reconcile.py EVENTS.json LINES.json PRICES.json PERIOD
Exit 0 clean, 1 discrepancies found, 2 usage, 3 invalid input.
"""
import calendar
import json
import os
import re
import sys
from collections import namedtuple
from decimal import Decimal, InvalidOperation, localcontext

CENT = Decimal("0.01")
ROUNDING = "ROUND_HALF_UP"
MAX_INT = 10 ** 12

DUPLICATE_EVENT = "duplicate_event"
LATE_EVENT = "late_event"
MISSING_EVENT = "missing_event"
QUANTITY_MISMATCH = "quantity_mismatch"
WRONG_UNIT_PRICE = "wrong_unit_price"
WRONG_TIER = "wrong_tier"
ROUNDING_DRIFT = "rounding_drift"
LINE_WITHOUT_EVENTS = "line_without_events"
WRONG_CUSTOMER = "wrong_customer"
CLASSES = (DUPLICATE_EVENT, LATE_EVENT, MISSING_EVENT, QUANTITY_MISMATCH, WRONG_UNIT_PRICE,
           WRONG_TIER, ROUNDING_DRIFT, LINE_WITHOUT_EVENTS, WRONG_CUSTOMER)

EVENT_KEYS = {"event_id", "idempotency_key", "customer", "meter", "quantity", "timestamp"}
LINE_KEYS = {"customer", "meter", "period", "tier", "billed_quantity", "unit_price", "amount"}

Event = namedtuple("Event", "event_id idem customer meter quantity ts")
Line = namedtuple("Line", "customer meter tier quantity price amount")
Finding = namedtuple("Finding", "cls customer meter amount delta detail")
Report = namedtuple("Report", "findings total_billed total_expected")

USAGE = "usage: reconcile.py EVENTS.json LINES.json PRICES.json PERIOD (YYYY-MM)"


# ---- input checks: every failure is a ValueError with a short reason ----

def _text(v, label):
    if type(v) is not str or not v.strip() or len(v) > 100:
        raise ValueError("%s must be a non-empty string of at most 100 characters" % label)
    return v


def _int(v, label, low):
    if type(v) is not int or v < low or v > MAX_INT:
        raise ValueError("%s must be a plain integer from %d to %d" % (label, low, MAX_INT))
    return v


def _decimal(v, label):
    """Money arrives as a plain decimal string or a Decimal, never as a binary number."""
    if type(v) is str:
        if not re.fullmatch(r"[0-9]{1,12}(\.[0-9]{1,12})?", v):
            raise ValueError("%s must be a plain non-negative decimal string" % label)
        return Decimal(v)
    if type(v) is Decimal:
        if not v.is_finite() or v < 0 or v >= 10 ** 12 or len(v.as_tuple().digits) > 24:
            raise ValueError("%s must be a finite non-negative Decimal" % label)
        return v
    raise ValueError("%s must be a decimal string or Decimal" % label)


def _price(v, label):
    d = _decimal(v, label)
    if d <= 0:
        raise ValueError("%s must be greater than zero" % label)
    return d


def _amount(v, label):
    d = _decimal(v, label)
    if d != d.quantize(CENT):
        raise ValueError("%s must be a whole number of cents" % label)
    return d


def _row(r, keys, label):
    if type(r) is not dict or set(r) != keys:
        raise ValueError("%s must be an object with exactly the keys %s" % (label, sorted(keys)))
    return r


def period_bounds(period):
    """Return (start, end) epoch seconds for 'YYYY-MM'. The period is [start, end)."""
    if type(period) is not str or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", period):
        raise ValueError("period must look like 2026-03")
    year, month = int(period[:4]), int(period[5:])
    ny, nm = (year + 1, 1) if month == 12 else (year, month + 1)
    return calendar.timegm((year, month, 1, 0, 0, 0)), calendar.timegm((ny, nm, 1, 0, 0, 0))


def in_period(ts, start, end):
    return start <= ts < end


def parse_prices(prices):
    """{meter: [{"up_to": int or None, "price": str}, ...]} to {meter: ((limit, price), ...)}."""
    if type(prices) is not dict or not prices:
        raise ValueError("prices must be a non-empty object")
    out = {}
    for meter, rows in prices.items():
        _text(meter, "meter name")
        if type(rows) is not list or not rows:
            raise ValueError("prices[%s] must be a non-empty list of tiers" % meter)
        tiers, prev = [], 0
        for i, row in enumerate(rows):
            label = "prices[%s][%d]" % (meter, i)
            _row(row, {"up_to", "price"}, label)
            if i == len(rows) - 1:
                if row["up_to"] is not None:
                    raise ValueError("%s: the last tier must have up_to null" % label)
                limit = None
            else:
                limit = _int(row["up_to"], label + " up_to", 1)
                if limit <= prev:
                    raise ValueError("%s: tier limits must increase" % label)
                prev = limit
            tiers.append((limit, _price(row["price"], label + " price")))
        out[meter] = tuple(tiers)
    return out


def tier_split(tiers, qty):
    """Graduated pricing: [(tier index, units, unit price)]. A limit is the inclusive top of its tier."""
    out, prev = [], 0
    for i, (upper, price) in enumerate(tiers):
        top = qty if upper is None else min(qty, upper)
        if top - prev > 0:
            out.append((i, top - prev, price))
        prev = top
    return out


def line_amount(qty, price):
    """Amount of one invoice line, rounded half up to the cent."""
    with localcontext() as ctx:
        ctx.prec = 60
        return (Decimal(qty) * price).quantize(CENT, rounding=ROUNDING)


def parse_events(rows, tiers):
    if type(rows) is not list:
        raise ValueError("events must be a list")
    out, ids = [], set()
    for i, r in enumerate(rows):
        label = "events[%d]" % i
        _row(r, EVENT_KEYS, label)
        e = Event(_text(r["event_id"], label + " event_id"), _text(r["idempotency_key"], label + " key"),
                  _text(r["customer"], label + " customer"), _text(r["meter"], label + " meter"),
                  _int(r["quantity"], label + " quantity", 0), _int(r["timestamp"], label + " timestamp", 0))
        if e.meter not in tiers:
            raise ValueError("%s: meter %r has no price table" % (label, e.meter))
        if e.event_id in ids:
            raise ValueError("%s: duplicate event_id %r" % (label, e.event_id))
        ids.add(e.event_id)
        out.append(e)
    return out


def parse_lines(rows, tiers, period):
    if type(rows) is not list:
        raise ValueError("lines must be a list")
    out, seen = [], set()
    for i, r in enumerate(rows):
        label = "lines[%d]" % i
        _row(r, LINE_KEYS, label)
        meter = _text(r["meter"], label + " meter")
        if meter not in tiers:
            raise ValueError("%s: meter %r has no price table" % (label, meter))
        if r["period"] != period:
            raise ValueError("%s: period is not %s" % (label, period))
        tier = _int(r["tier"], label + " tier", 0)
        if tier >= len(tiers[meter]):
            raise ValueError("%s: tier %d does not exist for %s" % (label, tier, meter))
        ln = Line(_text(r["customer"], label + " customer"), meter, tier,
                  _int(r["billed_quantity"], label + " billed_quantity", 1),
                  _price(r["unit_price"], label + " unit_price"), _amount(r["amount"], label + " amount"))
        if (ln.customer, ln.meter, ln.tier) in seen:
            raise ValueError("%s: second line for the same customer, meter and tier" % label)
        seen.add((ln.customer, ln.meter, ln.tier))
        out.append(ln)
    return out


# ---- reconciliation ----

def dedupe(events, start, end):
    """Keep one copy per customer and idempotency key. The kept copy is the earliest one inside the
    period (then by event id); with none inside, the earliest overall. Returns (kept, dropped)."""
    seen, kept, dropped = set(), [], []
    for e in sorted(events, key=lambda x: (not in_period(x.ts, start, end), x.ts, x.event_id)):
        key = (e.customer, e.idem)
        if key in seen:
            dropped.append(e)
            continue
        seen.add(key)
        kept.append(e)
    return kept, dropped


def _total(group):
    return sum((v[2] for v in group.values()), Decimal(0))


def _vector(group):
    return sorted((t, v[0]) for t, v in group.items())


def reconcile(events, lines, prices, period):
    """Compare events with invoice lines. Returns Report(findings, total_billed, total_expected)."""
    tiers = parse_prices(prices)
    start, end = period_bounds(period)
    evs = parse_events(events, tiers)
    lns = parse_lines(lines, tiers, period)
    if not evs and not lns:
        raise ValueError("nothing to reconcile: no events and no invoice lines")

    kept, dropped = dedupe(evs, start, end)
    in_q, late_q, dup_q, qty = {}, {}, {}, {}
    for e in kept:
        k = (e.customer, e.meter)
        if in_period(e.ts, start, end):
            in_q.setdefault(k, set()).add(e.quantity)
            qty[k] = qty.get(k, 0) + e.quantity
        elif e.ts < start:
            late_q.setdefault(k, set()).add(e.quantity)
    for e in dropped:
        k = (e.customer, e.meter)
        if in_period(e.ts, start, end):
            dup_q.setdefault(k, set()).add(e.quantity)
        elif e.ts < start:
            late_q.setdefault(k, set()).add(e.quantity)

    exp = {}
    for k, q in qty.items():
        rows = tier_split(tiers[k[1]], q)
        if rows:
            exp[k] = {i: (n, p, line_amount(n, p)) for i, n, p in rows}
    bil = {}
    for ln in lns:
        bil.setdefault((ln.customer, ln.meter), {})[ln.tier] = (ln.quantity, ln.price, ln.amount)

    findings = []

    def emit(cls, key, amount, delta, detail):
        findings.append(Finding(cls, key[0], key[1], amount, delta, detail))

    paired = set()
    unbilled = sorted(k for k in exp if k not in bil)
    for o in sorted(k for k in bil if k not in exp):
        for u in unbilled:
            if u not in paired and u[1] == o[1] and _vector(bil[o]) == _vector(exp[u]):
                paired.update((o, u))
                billed = _total(bil[o])
                emit(WRONG_CUSTOMER, o, billed, billed - _total(exp[u]), "usage belongs to %s" % u[0])
                break

    for key in sorted(set(exp) | set(bil)):
        if key in paired:
            continue
        e, b = exp.get(key, {}), bil.get(key, {})
        qe, qb = sum(v[0] for v in e.values()), sum(v[0] for v in b.values())
        delta = _total(b) - _total(e)
        if qb != qe:
            diff = qb - qe
            if diff > 0 and diff in dup_q.get(key, ()):
                emit(DUPLICATE_EVENT, key, abs(delta), delta, "billed %d units of a repeated event" % diff)
            elif diff > 0 and diff in late_q.get(key, ()):
                emit(LATE_EVENT, key, abs(delta), delta, "billed %d units from before the period" % diff)
            elif diff < 0 and (qb == 0 or -diff in in_q.get(key, ())):
                emit(MISSING_EVENT, key, abs(delta), delta, "%d units not billed" % -diff)
            elif qe == 0:
                emit(LINE_WITHOUT_EVENTS, key, abs(delta), delta, "billed %d units, no events" % qb)
            else:
                emit(QUANTITY_MISMATCH, key, abs(delta), delta, "billed %d, metered %d" % (qb, qe))
        elif _vector(b) != _vector(e):
            emit(WRONG_TIER, key, abs(delta), delta, "tier split %s, expected %s" % (_vector(b), _vector(e)))
        elif any(b[t][1] != e[t][1] for t in e):
            emit(WRONG_UNIT_PRICE, key, abs(delta), delta, "unit price differs from the price table")
        elif any(b[t][2] != e[t][2] for t in e):
            emit(ROUNDING_DRIFT, key, abs(delta), delta, "line amount differs from rounded quantity x price")

    findings.sort(key=lambda f: (f.cls, f.customer, f.meter))
    return Report(findings, sum((_total(g) for g in bil.values()), Decimal(0)),
                  sum((_total(g) for g in exp.values()), Decimal(0)))


# ---- files and command line ----

def _no_constant(name):
    raise ValueError("JSON constant %s is not allowed" % name)


def load_json(path):
    name = os.path.basename(path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        raise ValueError("cannot read file: %s" % name)
    if not text.strip():
        raise ValueError("empty file: %s" % name)
    try:
        return json.loads(text, parse_constant=_no_constant)
    except (ValueError, RecursionError):
        raise ValueError("not valid JSON: %s" % name)


def money(d):
    return format(d.quantize(CENT), "f")


def format_report(report):
    out = ["finding %s customer=%s meter=%s amount=%s delta=%s %s" % (
        f.cls, f.customer, f.meter, money(f.amount), money(f.delta), f.detail) for f in report.findings]
    out.append("total billed %s expected %s difference %s findings %d" % (
        money(report.total_billed), money(report.total_expected),
        money(report.total_billed - report.total_expected), len(report.findings)))
    return "\n".join(out)


def main(argv):
    if len(argv) != 4 or any(a.startswith("-") for a in argv):
        print(USAGE)
        return 2
    try:
        report = reconcile(load_json(argv[0]), load_json(argv[1]), load_json(argv[2]), argv[3])
    except ValueError as exc:
        print("error: %s" % exc)
        return 3
    print(format_report(report))
    return 1 if report.findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
