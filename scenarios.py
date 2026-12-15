"""Seeded generator for the synthetic month: a clean month, then a known set of planted discrepancies.

The planted list is the answer key. This file does its own tier and rounding math and does not import
the reconciler, so the answer key does not share code with the thing it checks.
"""
import datetime
import random
from collections import namedtuple
from decimal import ROUND_HALF_UP, Decimal

SEED = 20260301
PERIOD = "2026-03"
METERS = ("input_tokens", "output_tokens", "tool_calls")

PRICES = {
    "input_tokens": [{"up_to": 1000000, "price": "0.000004"}, {"up_to": 5000000, "price": "0.0000035"},
                     {"up_to": None, "price": "0.000003"}],
    "output_tokens": [{"up_to": 500000, "price": "0.00002"}, {"up_to": 2000000, "price": "0.000018"},
                      {"up_to": None, "price": "0.000015"}],
    "tool_calls": [{"up_to": 1000, "price": "0.005"}, {"up_to": 10000, "price": "0.004"},
                   {"up_to": None, "price": "0.003"}],
}

# stored with the price table: the date the tariff applies from and what it is
PRICE_META = {"as_of": "2026-03-01", "source": "synthetic example tariff, not a vendor price list"}

# (class, how many of that class are planted). The order is the order of the SPEC.
PLANTED = [("duplicate_event", 3), ("late_event", 3), ("missing_event", 3), ("quantity_mismatch", 3),
           ("wrong_unit_price", 3), ("wrong_tier", 3), ("rounding_drift", 3), ("line_without_events", 3),
           ("wrong_customer", 3)]

Dataset = namedtuple("Dataset", "period events lines prices planted expected_total billed_total planted_deltas")

_UTC = datetime.timezone.utc
START = int(datetime.datetime(2026, 3, 1, tzinfo=_UTC).timestamp())
END = int(datetime.datetime(2026, 4, 1, tzinfo=_UTC).timestamp())
DAY = 86400
CENT = Decimal("0.01")
BIG = 10 ** 15

FLOOR = {"input_tokens": 5000, "output_tokens": 5000, "tool_calls": 10}
TOTAL_RANGE = {"input_tokens": (50000, 7000000), "output_tokens": (50000, 3000000),
               "tool_calls": (80, 14000)}
MISMATCH_EXTRA = {"input_tokens": 12345, "output_tokens": 6789, "tool_calls": 37}
TIER_PLANTS = [("tool_calls", 1000), ("input_tokens", 1000000), ("output_tokens", 500001)]


def _tiers(meter):
    """[(low, high, price)] with high a very large number for the open tier."""
    out, low = [], 0
    for row in PRICES[meter]:
        high = BIG if row["up_to"] is None else row["up_to"]
        out.append((low, high, Decimal(row["price"])))
        low = high
    return out


def _money(qty, price):
    return (Decimal(qty) * price).quantize(CENT, rounding=ROUND_HALF_UP)


def _lines_for(meter, qty):
    """Correct invoice lines for a quantity: [(tier, units, price, amount)]."""
    out = []
    for i, (low, high, price) in enumerate(_tiers(meter)):
        n = max(0, min(qty, high) - low)
        if n:
            out.append((i, n, price, _money(n, price)))
    return out


def _fmt(d):
    return format(d, "f")


def _split(rng, total, k, floor):
    """Split total into k distinct parts, each at least floor. Falls back to one part."""
    for _ in range(60):
        if k == 1 or total < k * floor:
            break
        cuts = sorted(rng.sample(range(1, total), k - 1))
        parts = [b - a for a, b in zip([0] + cuts, cuts + [total])]
        if min(parts) >= floor and len(set(parts)) == k:
            return parts
    return [total]


def _group(customer, meter, parts, **kw):
    g = {"customer": customer, "meter": meter, "parts": parts, "extras": [], "part_ts": None,
         "bill_total": None, "bill_customer": customer, "dup": False, "all_upper": False,
         "price_bump": False, "round_bump": False}
    g.update(kw)
    return g


def generate(seed, counts=None):
    rng = random.Random(seed)
    want = dict(PLANTED) if counts is None else dict(counts)
    groups = []

    # anchors: exact tier limits, half-cent amounts and the period edges, all clean
    for i, (meter, total) in enumerate([("input_tokens", 1000000), ("input_tokens", 1000001),
                                        ("input_tokens", 5000000), ("input_tokens", 5000001),
                                        ("output_tokens", 500000), ("output_tokens", 500001),
                                        ("tool_calls", 1000), ("tool_calls", 1001),
                                        ("tool_calls", 9), ("tool_calls", 5)], start=1):
        groups.append(_group("C%03d" % i, meter, [total]))
    groups.append(_group("C011", "input_tokens", [2222, 3333], part_ts=[START, END - 1],
                         extras=[(1111, START - 1), (4444, END)]))

    pool = [[("C%03d" % c), m] for c in range(12, 41) for m in METERS]
    rng.shuffle(pool)

    def take(meter=None):
        for i, (c, m) in enumerate(pool):
            if meter is None or m == meter:
                return pool.pop(i)
        raise IndexError("group pool exhausted")

    def total_for(meter):
        return rng.randint(*TOTAL_RANGE[meter])

    planted_groups = []  # (cls, group)
    for _ in range(want.get("duplicate_event", 0)):
        c, m = take()
        g = _group(c, m, _split(rng, total_for(m), rng.randint(1, 3), FLOOR[m]), dup=True)
        g["bill_total"] = sum(g["parts"]) + g["parts"][0]
        planted_groups.append(("duplicate_event", g))
    for _ in range(want.get("late_event", 0)):
        c, m = take()
        g = _group(c, m, _split(rng, total_for(m), rng.randint(1, 3), FLOOR[m]))
        q = FLOOR[m] * rng.randint(1, 40)
        g["extras"].append((q, START - rng.randint(1, 20 * DAY)))
        g["bill_total"] = sum(g["parts"]) + q
        planted_groups.append(("late_event", g))
    for _ in range(want.get("missing_event", 0)):
        c, m = take()
        g = _group(c, m, [])
        for _ in range(60):
            g["parts"] = _split(rng, total_for(m), rng.randint(2, 4), FLOOR[m])
            if len(g["parts"]) >= 2:
                break
        assert len(g["parts"]) >= 2
        g["bill_total"] = sum(g["parts"]) - g["parts"][0]
        planted_groups.append(("missing_event", g))
    for _ in range(want.get("quantity_mismatch", 0)):
        c, m = take()
        g = _group(c, m, _split(rng, total_for(m), rng.randint(1, 3), FLOOR[m]))
        g["bill_total"] = sum(g["parts"]) + MISMATCH_EXTRA[m]
        planted_groups.append(("quantity_mismatch", g))
    for _ in range(want.get("wrong_unit_price", 0)):
        c, m = take()
        planted_groups.append(("wrong_unit_price", _group(
            c, m, _split(rng, total_for(m), rng.randint(1, 3), FLOOR[m]), price_bump=True)))
    for i in range(want.get("wrong_tier", 0)):
        meter, total = TIER_PLANTS[i % len(TIER_PLANTS)]
        c, m = take(meter)
        planted_groups.append(("wrong_tier", _group(
            c, m, _split(rng, total, rng.randint(1, 3), FLOOR[m]), all_upper=True)))
    for _ in range(want.get("rounding_drift", 0)):
        c, m = take()
        planted_groups.append(("rounding_drift", _group(
            c, m, _split(rng, total_for(m), rng.randint(1, 3), FLOOR[m]), round_bump=True)))
    for i in range(want.get("wrong_customer", 0)):
        c, m = take()
        planted_groups.append(("wrong_customer", _group(
            c, m, _split(rng, total_for(m), rng.randint(1, 3), FLOOR[m]), bill_customer="C1%02d" % (i + 1))))

    for c, m in pool:  # the rest of the pool: clean, sometimes quiet, sometimes with unbilled noise
        if rng.random() >= 0.7:
            continue
        g = _group(c, m, _split(rng, total_for(m), rng.randint(1, 4), FLOOR[m]))
        if rng.random() < 0.10:
            g["extras"].append((FLOOR[m] * rng.randint(1, 40), START - rng.randint(1, 20 * DAY)))
        if rng.random() < 0.10:
            g["extras"].append((FLOOR[m] * rng.randint(1, 40), END + rng.randint(0, 20 * DAY)))
        groups.append(g)

    used = {(g["meter"], sum(g["parts"])) for g in groups}
    used |= {(g["meter"], sum(g["parts"])) for _, g in planted_groups}
    orphans = []
    for i in range(want.get("line_without_events", 0)):
        m = METERS[i % len(METERS)]
        q = total_for(m)
        while (m, q) in used:
            q = total_for(m)
        used.add((m, q))
        orphans.append(("C2%02d" % (i + 1), m, q))

    events, lines, planted, planted_deltas = [], [], [], []
    expected_total = billed_total = Decimal(0)
    counter = [0]

    def new_event(g, qty, ts, key=None):
        counter[0] += 1
        events.append({"event_id": "", "idempotency_key": key or "K%06d" % counter[0],
                       "customer": g["customer"], "meter": g["meter"], "quantity": qty, "timestamp": ts})
        return events[-1]["idempotency_key"]

    everything = [(None, g) for g in groups] + planted_groups
    for cls, g in everything:
        part_ts = g["part_ts"] or [START + rng.randint(0, 10 * DAY) for _ in g["parts"]]
        first_key = None
        for j, (q, ts) in enumerate(zip(g["parts"], part_ts)):
            k = new_event(g, q, ts)
            first_key = first_key or k
        if g["dup"]:
            new_event(g, g["parts"][0], part_ts[0] + rng.randint(1, 5 * DAY), key=first_key)
        for q, ts in g["extras"]:
            new_event(g, q, ts)
        total = sum(g["parts"])
        exp = sum((x[3] for x in _lines_for(g["meter"], total)), Decimal(0))
        expected_total += exp
        bq = total if g["bill_total"] is None else g["bill_total"]
        rows = _lines_for(g["meter"], bq)
        if g["all_upper"]:
            price = _tiers(g["meter"])[1][2]
            rows = [(1, bq, price, _money(bq, price))]
        if g["price_bump"]:
            j = max(range(len(rows)), key=lambda x: rows[x][1])
            t, n, p, _ = rows[j]
            rows[j] = (t, n, p * Decimal("1.25"), _money(n, p * Decimal("1.25")))
        if g["round_bump"]:
            t, n, p, a = rows[0]
            rows[0] = (t, n, p, a + CENT)
        bsum = sum((r[3] for r in rows), Decimal(0))
        billed_total += bsum
        for t, n, p, a in rows:
            lines.append({"customer": g["bill_customer"], "meter": g["meter"], "period": PERIOD, "tier": t,
                          "billed_quantity": n, "unit_price": _fmt(p), "amount": _fmt(a)})
        if cls is not None:
            at_stake = bsum if cls == "wrong_customer" else abs(bsum - exp)
            assert at_stake > 0, (cls, g["customer"], g["meter"])
            planted.append((cls, g["bill_customer"], g["meter"], at_stake))
            planted_deltas.append((cls, g["bill_customer"], g["meter"], bsum - exp))
    for c, m, q in orphans:
        rows = _lines_for(m, q)
        bsum = sum((r[3] for r in rows), Decimal(0))
        billed_total += bsum
        for t, n, p, a in rows:
            lines.append({"customer": c, "meter": m, "period": PERIOD, "tier": t, "billed_quantity": n,
                          "unit_price": _fmt(p), "amount": _fmt(a)})
        assert bsum > 0
        planted.append(("line_without_events", c, m, bsum))
        planted_deltas.append(("line_without_events", c, m, bsum))

    rng.shuffle(events)
    for i, e in enumerate(events, start=1):
        e["event_id"] = "E%06d" % i
    rng.shuffle(lines)
    return Dataset(PERIOD, events, lines, PRICES, planted, expected_total, billed_total, planted_deltas)


def generate_clean(seed):
    return generate(seed, counts={})
