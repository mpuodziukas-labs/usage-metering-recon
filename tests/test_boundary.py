"""Boundary, money and dedupe tests. Each test pins one edge or one rule of SPEC.md.

Run: python3 tests/test_boundary.py
Set RECON_ENGINE to a file path to test a different engine copy (the mutation check does this).
"""
import datetime
import importlib.util
import os
import sys
import unittest
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _load():
    path = os.environ.get("RECON_ENGINE")
    if not path:
        import reconcile
        return reconcile
    spec = importlib.util.spec_from_file_location("reconcile_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


engine = _load()

UTC = datetime.timezone.utc
START = int(datetime.datetime(2026, 3, 1, tzinfo=UTC).timestamp())
END = int(datetime.datetime(2026, 4, 1, tzinfo=UTC).timestamp())
PERIOD = "2026-03"
PRICES = {
    "input_tokens": [{"up_to": 1000, "price": "0.01"}, {"up_to": 5000, "price": "0.008"},
                     {"up_to": None, "price": "0.005"}],
    "tool_calls": [{"up_to": None, "price": "0.005"}],
}


def ev(event_id, qty, ts, key=None, customer="c1", meter="input_tokens"):
    return {"event_id": event_id, "idempotency_key": key or "k-" + event_id, "customer": customer,
            "meter": meter, "quantity": qty, "timestamp": ts}


def line(qty, price, amount, tier=0, customer="c1", meter="input_tokens"):
    return {"customer": customer, "meter": meter, "period": PERIOD, "tier": tier,
            "billed_quantity": qty, "unit_price": price, "amount": amount}


def run(events, lines):
    return engine.reconcile(events, lines, PRICES, PERIOD)


def classes(report):
    return [f.cls for f in report.findings]


def edge_events():
    """One event just before the period, one at the start, one just before the end, one at the end."""
    return [ev("e1", 1, START - 1), ev("e2", 2, START), ev("e3", 4, END - 1), ev("e4", 8, END)]


class TestPeriodEdges(unittest.TestCase):
    """SPEC R3: the period is the half-open interval [start, end)."""

    def test_period_bounds_march(self):
        self.assertEqual(engine.period_bounds(PERIOD), (START, END))

    def test_period_bounds_december_rolls_the_year(self):
        end = int(datetime.datetime(2027, 1, 1, tzinfo=UTC).timestamp())
        start = int(datetime.datetime(2026, 12, 1, tzinfo=UTC).timestamp())
        self.assertEqual(engine.period_bounds("2026-12"), (start, end))

    def test_exactly_at_start_is_in(self):
        self.assertTrue(engine.in_period(START, START, END))

    def test_one_second_before_start_is_out(self):
        self.assertFalse(engine.in_period(START - 1, START, END))

    def test_one_second_before_end_is_in(self):
        self.assertTrue(engine.in_period(END - 1, START, END))

    def test_exactly_at_end_is_out(self):
        self.assertFalse(engine.in_period(END, START, END))

    def test_reconcile_bills_start_and_end_minus_one_only(self):
        report = run(edge_events(), [line(6, "0.01", "0.06")])
        self.assertEqual(report.findings, [])
        self.assertEqual(report.total_expected, Decimal("0.06"))
        self.assertEqual(report.total_billed, Decimal("0.06"))

    def test_event_one_second_before_start_billed_is_late(self):
        report = run(edge_events(), [line(7, "0.01", "0.07")])
        self.assertEqual(classes(report), ["late_event"])
        self.assertEqual(report.findings[0].amount, Decimal("0.01"))

    def test_event_at_end_billed_is_not_late(self):
        report = run(edge_events(), [line(14, "0.01", "0.14")])
        self.assertEqual(classes(report), ["quantity_mismatch"])

    def test_event_at_start_left_off_is_missing(self):
        report = run(edge_events(), [line(4, "0.01", "0.04")])
        self.assertEqual(classes(report), ["missing_event"])
        self.assertEqual(report.findings[0].amount, Decimal("0.02"))

    def test_event_just_before_end_left_off_is_missing(self):
        report = run(edge_events(), [line(2, "0.01", "0.02")])
        self.assertEqual(classes(report), ["missing_event"])
        self.assertEqual(report.findings[0].amount, Decimal("0.04"))


class TestTierEdges(unittest.TestCase):
    """SPEC R4: a limit is the inclusive top of its tier; the next unit prices in the next tier."""

    def setUp(self):
        self.tiers = engine.parse_prices(PRICES)["input_tokens"]
        self.p0, self.p1, self.p2 = (t[1] for t in self.tiers)

    def split(self, qty):
        return [(i, n) for i, n, _ in engine.tier_split(self.tiers, qty)]

    def test_zero_has_no_lines(self):
        self.assertEqual(self.split(0), [])

    def test_below_first_limit(self):
        self.assertEqual(self.split(999), [(0, 999)])

    def test_exactly_first_limit_is_all_lower_tier(self):
        self.assertEqual(self.split(1000), [(0, 1000)])

    def test_one_above_first_limit_puts_one_unit_in_upper_tier(self):
        self.assertEqual(self.split(1001), [(0, 1000), (1, 1)])

    def test_exactly_second_limit(self):
        self.assertEqual(self.split(5000), [(0, 1000), (1, 4000)])

    def test_one_above_second_limit(self):
        self.assertEqual(self.split(5001), [(0, 1000), (1, 4000), (2, 1)])

    def test_prices_follow_the_tier(self):
        got = [p for _, _, p in engine.tier_split(self.tiers, 5001)]
        self.assertEqual(got, [self.p0, self.p1, self.p2])

    def test_reconcile_exact_limit_clean(self):
        report = run([ev("e1", 1000, START + 5)], [line(1000, "0.01", "10.00")])
        self.assertEqual(report.findings, [])
        self.assertEqual(report.total_expected, Decimal("10.00"))

    def test_reconcile_limit_plus_one_clean(self):
        lines = [line(1000, "0.01", "10.00"), line(1, "0.008", "0.01", tier=1)]
        report = run([ev("e1", 1001, START + 5)], lines)
        self.assertEqual(report.findings, [])
        self.assertEqual(report.total_expected, Decimal("10.01"))

    def test_limit_plus_one_all_in_lower_tier_is_wrong_tier(self):
        report = run([ev("e1", 1001, START + 5)], [line(1001, "0.01", "10.01")])
        self.assertEqual(classes(report), ["wrong_tier"])

    def test_exact_limit_with_one_unit_in_upper_tier_is_wrong_tier(self):
        lines = [line(999, "0.01", "9.99"), line(1, "0.008", "0.01", tier=1)]
        report = run([ev("e1", 1000, START + 5)], lines)
        self.assertEqual(classes(report), ["wrong_tier"])

    def test_exact_limit_all_in_upper_tier_is_wrong_tier(self):
        report = run([ev("e1", 1000, START + 5)], [line(1000, "0.008", "8.00", tier=1)])
        self.assertEqual(classes(report), ["wrong_tier"])
        self.assertEqual(report.findings[0].amount, Decimal("2.00"))


class TestMoney(unittest.TestCase):
    """SPEC R5: Decimal only, rounded half up to the cent on each line."""

    def test_half_cent_rounds_up(self):
        self.assertEqual(engine.line_amount(5, Decimal("0.005")), Decimal("0.03"))
        self.assertEqual(engine.line_amount(9, Decimal("0.005")), Decimal("0.05"))
        self.assertEqual(engine.line_amount(201, Decimal("0.005")), Decimal("1.01"))

    def test_odd_half_cent_rounds_up_in_every_mode(self):
        self.assertEqual(engine.line_amount(3, Decimal("0.005")), Decimal("0.02"))

    def test_below_half_cent_rounds_down(self):
        self.assertEqual(engine.line_amount(1, Decimal("0.0049")), Decimal("0.00"))

    def test_amount_is_decimal_with_two_places(self):
        got = engine.line_amount(7, Decimal("0.01"))
        self.assertIs(type(got), Decimal)
        self.assertEqual(got.as_tuple().exponent, -2)

    def test_totals_are_decimal(self):
        report = run([ev("e1", 5, START + 5, meter="tool_calls")],
                     [line(5, "0.005", "0.03", meter="tool_calls")])
        self.assertIs(type(report.total_billed), Decimal)
        self.assertIs(type(report.total_expected), Decimal)
        self.assertEqual(report.findings, [])

    def test_half_cent_billed_down_is_rounding_drift(self):
        report = run([ev("e1", 5, START + 5, meter="tool_calls")],
                     [line(5, "0.005", "0.02", meter="tool_calls")])
        self.assertEqual(classes(report), ["rounding_drift"])
        self.assertEqual(report.findings[0].amount, Decimal("0.01"))
        self.assertEqual(report.findings[0].delta, Decimal("-0.01"))

    def test_nine_half_cents_billed_down_is_rounding_drift(self):
        report = run([ev("e1", 9, START + 5, meter="tool_calls")],
                     [line(9, "0.005", "0.04", meter="tool_calls")])
        self.assertEqual(classes(report), ["rounding_drift"])

    def test_wrong_unit_price_beats_rounding(self):
        report = run([ev("e1", 1000, START + 5)], [line(1000, "0.011", "11.00")])
        self.assertEqual(classes(report), ["wrong_unit_price"])
        self.assertEqual(report.findings[0].amount, Decimal("1.00"))


class TestDedupe(unittest.TestCase):
    """SPEC R6: events with the same idempotency key count once."""

    def dup_events(self):
        return [ev("e1", 5, START + 10, key="same"), ev("e2", 5, START + 20, key="same")]

    def test_duplicate_billed_twice_is_found(self):
        report = run(self.dup_events(), [line(10, "0.01", "0.10")])
        self.assertEqual(classes(report), ["duplicate_event"])
        self.assertEqual(report.findings[0].amount, Decimal("0.05"))
        self.assertEqual(report.findings[0].delta, Decimal("0.05"))

    def test_duplicate_billed_once_is_clean(self):
        report = run(self.dup_events(), [line(5, "0.01", "0.05")])
        self.assertEqual(report.findings, [])

    def test_input_order_does_not_matter(self):
        report = run(list(reversed(self.dup_events())), [line(10, "0.01", "0.10")])
        self.assertEqual(classes(report), ["duplicate_event"])

    def test_distinct_keys_are_not_duplicates(self):
        events = [ev("e1", 5, START + 10, key="a"), ev("e2", 5, START + 20, key="b")]
        report = run(events, [line(10, "0.01", "0.10")])
        self.assertEqual(report.findings, [])


class TestWrongCustomer(unittest.TestCase):
    def test_usage_billed_to_the_wrong_customer(self):
        events = [ev("e1", 10, START + 5, customer="alpha")]
        lines = [line(10, "0.01", "0.10", customer="beta")]
        report = run(events, lines)
        self.assertEqual(classes(report), ["wrong_customer"])
        self.assertEqual(report.findings[0].customer, "beta")
        self.assertEqual(report.findings[0].amount, Decimal("0.10"))
        self.assertEqual(report.findings[0].delta, Decimal("0.00"))

    def test_line_with_no_matching_usage_is_not_wrong_customer(self):
        events = [ev("e1", 10, START + 5, customer="alpha")]
        lines = [line(10, "0.01", "0.10", customer="alpha"), line(7, "0.01", "0.07", customer="beta")]
        report = run(events, lines)
        self.assertEqual(classes(report), ["line_without_events"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
