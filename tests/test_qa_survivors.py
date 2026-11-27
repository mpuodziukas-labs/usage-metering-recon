"""Adversarial QA tests. Each pins a rule that the shipped checks leave unguarded (a mutant survived).

Run: python3 tests/test_qa_survivors.py
Set RECON_ENGINE to a file path to test a different engine copy.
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


def ev(event_id, qty, ts, key=None, customer="c1", meter="tool_calls"):
    return {"event_id": event_id, "idempotency_key": key or "k-" + event_id, "customer": customer,
            "meter": meter, "quantity": qty, "timestamp": ts}


def line(qty, price, amount, tier=0, customer="c1", meter="tool_calls"):
    return {"customer": customer, "meter": meter, "period": PERIOD, "tier": tier,
            "billed_quantity": qty, "unit_price": price, "amount": amount}


def classes(events, lines):
    return sorted(f.cls for f in engine.reconcile(events, lines, PRICES, PERIOD).findings)


class TestSurvivors(unittest.TestCase):
    def test_dedupe_keeps_the_earliest_event(self):
        events = [ev("z", 100, START + 5, key="K"), ev("a", 70, START + 9, key="K")]
        self.assertEqual(classes(events, [line(100, "0.005", "0.50")]), [])

    def test_repeat_after_period_end_is_not_a_duplicate(self):
        events = [ev("a", 100, START + 5, key="K"), ev("b", 100, END + 5, key="K")]
        self.assertEqual(classes(events, [line(200, "0.005", "1.00")]), ["quantity_mismatch"])

    def test_wrong_customer_needs_the_same_meter(self):
        events = [ev("a", 5, START + 1, customer="c1", meter="tool_calls")]
        lines = [line(5, "0.01", "0.05", customer="c2", meter="input_tokens")]
        self.assertEqual(classes(events, lines), ["line_without_events", "missing_event"])

    def test_wrong_customer_needs_the_same_tier_split(self):
        events = [ev("a", 1500, START + 1, customer="c1", meter="input_tokens")]
        lines = [line(1500, "0.01", "15.00", customer="c2", meter="input_tokens")]
        self.assertEqual(classes(events, lines), ["line_without_events", "missing_event"])

    def test_short_billing_that_matches_no_event_is_a_mismatch(self):
        events = [ev("a", 100, START + 1), ev("b", 50, START + 2)]
        self.assertEqual(classes(events, [line(120, "0.005", "0.60")]), ["quantity_mismatch"])

    def test_zero_quantity_event_is_accepted(self):
        self.assertEqual(classes([ev("a", 0, START + 1)], []), [])


class TestIdempotencyScope(unittest.TestCase):
    def test_same_key_for_two_customers_is_not_a_duplicate(self):
        events = [ev("a", 100, START + 5, key="K", customer="c1"), ev("b", 100, START + 6, key="K", customer="c2")]
        lines = [line(100, "0.005", "0.50", customer="c1"), line(100, "0.005", "0.50", customer="c2")]
        self.assertEqual(classes(events, lines), [])

    def test_same_key_for_one_customer_is_still_one_event(self):
        events = [ev("a", 100, START + 5, key="K"), ev("b", 100, START + 6, key="K")]
        self.assertEqual(classes(events, [line(100, "0.005", "0.50")]), [])
        self.assertEqual(classes(events, [line(200, "0.005", "1.00")]), ["duplicate_event"])

    def test_same_timestamp_keeps_the_lower_event_id(self):
        events = [ev("b0", 70, START + 5, key="K"), ev("a1", 100, START + 5, key="K")]
        self.assertEqual(classes(events, [line(100, "0.005", "0.50")]), [])


class TestCopyBeforeThePeriod(unittest.TestCase):
    def events(self):
        return [ev("a", 100, START + 5, key="K"), ev("d", 100, START - 5, key="K")]

    def test_in_period_copy_billed_once_is_a_correct_invoice(self):
        self.assertEqual(classes(self.events(), [line(100, "0.005", "0.50")]), [])

    def test_billing_the_copy_before_the_period_too_is_a_late_event(self):
        self.assertEqual(classes(self.events(), [line(200, "0.005", "1.00")]), ["late_event"])

    def test_repeat_inside_the_period_is_still_a_duplicate(self):
        events = self.events() + [ev("r", 100, START + 9, key="K")]
        self.assertEqual(classes(events, [line(200, "0.005", "1.00")]), ["duplicate_event"])


class TestAmountAtStake(unittest.TestCase):
    def test_duplicate_amount_is_never_negative(self):
        events = [ev("a", 100, START + 5, key="K"), ev("r", 100, START + 7, key="K")]
        f = engine.reconcile(events, [line(200, "0.005", "0.10")], PRICES, PERIOD).findings
        self.assertEqual([(x.cls, x.amount, x.delta) for x in f],
                         [("duplicate_event", Decimal("0.40"), Decimal("-0.40"))])

    def test_wrong_price_with_the_right_amount_reports_zero_at_stake(self):
        f = engine.reconcile([ev("a", 10, START + 5)], [line(10, "0.006", "0.05")], PRICES, PERIOD).findings
        self.assertEqual([(x.cls, x.amount) for x in f], [("wrong_unit_price", Decimal("0.00"))])

    def test_wrong_tier_with_equal_prices_reports_zero_at_stake(self):
        prices = {"flat": [{"up_to": 10, "price": "0.5"}, {"up_to": None, "price": "0.5"}]}
        events = [ev("a", 15, START + 5, meter="flat")]
        f = engine.reconcile(events, [line(15, "0.5", "7.50", meter="flat")], prices, PERIOD).findings
        self.assertEqual([(x.cls, x.amount) for x in f], [("wrong_tier", Decimal("0.00"))])


class TestKnownLimits(unittest.TestCase):
    """Behaviour the README states as a limit. Each test pins what the engine does today."""

    def test_a_price_fault_on_one_tier_hides_a_rounding_fault_on_another(self):
        events = [ev("a", 1500, START + 5, meter="input_tokens")]
        lines = [line(1000, "0.02", "20.00", tier=0, meter="input_tokens"),
                 line(500, "0.008", "4.01", tier=1, meter="input_tokens")]
        self.assertEqual(classes(events, lines), ["wrong_unit_price"])

    def test_an_orphan_line_is_labelled_wrong_customer_when_unbilled_usage_has_the_same_shape(self):
        events = [ev("a", 100, START + 5, customer="c1")]
        lines = [line(100, "0.005", "0.50", customer="c9")]
        self.assertEqual(classes(events, lines), ["wrong_customer"])

    def test_duplicate_label_wins_when_a_late_event_of_the_same_size_also_explains_the_line(self):
        events = [ev("a", 100, START + 5), ev("r", 100, START + 7, key="k-a"), ev("l", 100, START - 5)]
        self.assertEqual(classes(events, [line(200, "0.005", "1.00")]), ["duplicate_event"])


class TestKnownGaps(unittest.TestCase):
    """Errors that cancel. An invoice line carries a billed quantity and no event ids, so a pre-period
    event billed in place of an in-period event of the same size cannot be told from a correct invoice."""

    def case(self):
        events = [ev("a", 100, START + 5), ev("b", 50, START + 6), ev("c", 50, START + 7),
                  ev("l", 50, START - 5)]
        return events, [line(200, "0.005", "1.00")]

    def test_gap_is_real_the_wrong_invoice_reports_nothing_and_totals_tie(self):
        events, lines = self.case()
        report = engine.reconcile(events, lines, PRICES, PERIOD)
        self.assertEqual(report.findings, [])
        self.assertEqual(report.total_billed, report.total_expected)

    @unittest.expectedFailure
    def test_late_billed_in_place_of_missing_is_found(self):
        events, lines = self.case()
        self.assertNotEqual(classes(events, lines), [])


if __name__ == "__main__":
    unittest.main()
