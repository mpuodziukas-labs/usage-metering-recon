"""Tests for the reader views: the FinOps cost report and the RevOps leakage summary.

Run: python3 tests/test_readers.py
"""
import csv
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import reconcile  # noqa: E402
import scenarios  # noqa: E402

READERS_PATH = os.environ.get("RECON_READERS") or os.path.join(ROOT, "readers.py")
NESTED = os.environ.get("RECON_NESTED") == "1"
spec = importlib.util.spec_from_file_location("readers_under_test", READERS_PATH)
readers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(readers)

COST_HEADER = ["meter", "tier", "units", "unit_price", "cost", "as_of"]
LEAK_HEADER = ["month", "direction", "found", "planted", "billed_total", "found_pct_of_billed",
               "planted_pct_of_billed"]


RUNNER = ("import importlib.util, sys; sys.path.insert(0, sys.argv[1]); "
          "s = importlib.util.spec_from_file_location('r', sys.argv[2]); m = importlib.util.module_from_spec(s); "
          "s.loader.exec_module(m); sys.exit(m.main(sys.argv[3:]))")


def run_cli(outdir, script=None, extra=()):
    """Run main() of the readers file under test (or of `script`) in a fresh isolated interpreter."""
    args = [outdir] + list(extra) if outdir is not None else list(extra)
    p = subprocess.run([sys.executable, "-I", "-c", RUNNER, ROOT, script or READERS_PATH] + args,
                       capture_output=True, text=True, timeout=120, cwd=ROOT)
    return p.returncode, p.stdout


def read_csv(path):
    with open(path, newline="") as f:
        return list(csv.reader(f))


class TestCostReport(unittest.TestCase):
    def setUp(self):
        self.data = scenarios.generate(scenarios.SEED)
        self.rep = reconcile.reconcile(self.data.events, self.data.lines, self.data.prices, self.data.period)
        self.rows, self.total = readers.cost_rows(self.data.events, self.data.prices, self.data.period)

    def test_total_equals_reconciler_expected_to_the_cent(self):
        self.assertEqual(self.total, self.rep.total_expected)
        self.assertEqual(self.total, self.data.expected_total)
        self.assertGreater(self.total, 0)

    def test_one_row_per_meter_and_tier(self):
        want = sum(len(t) for t in self.data.prices.values())
        self.assertEqual(len(self.rows), want)
        self.assertEqual(len({(r[0], r[1]) for r in self.rows}), want)
        self.assertEqual(sum((r[4] for r in self.rows), Decimal(0)), self.total)

    def test_units_are_positive_in_every_tier_of_the_shipped_month(self):
        self.assertTrue(all(r[2] > 0 for r in self.rows))

    def test_tier_boundary_in_the_cost_report(self):
        prices = {"m": [{"up_to": 1000, "price": "0.5"}, {"up_to": None, "price": "0.25"}]}

        def units(qty):
            ev = [{"event_id": "e", "idempotency_key": "k", "customer": "c", "meter": "m",
                   "quantity": qty, "timestamp": scenarios.START}]
            rows, total = readers.cost_rows(ev, prices, scenarios.PERIOD)
            return [r[2] for r in rows], total

        self.assertEqual(units(1000), ([1000, 0], Decimal("500.00")))
        self.assertEqual(units(1001), ([1000, 1], Decimal("500.25")))

    def test_duplicate_and_out_of_period_events_are_not_costed(self):
        prices = {"m": [{"up_to": None, "price": "1"}]}
        base = {"customer": "c", "meter": "m"}
        ev = [dict(base, event_id="a", idempotency_key="k", quantity=10, timestamp=scenarios.START),
              dict(base, event_id="b", idempotency_key="k", quantity=10, timestamp=scenarios.START + 5),
              dict(base, event_id="c", idempotency_key="z", quantity=7, timestamp=scenarios.START - 1),
              dict(base, event_id="d", idempotency_key="y", quantity=9, timestamp=scenarios.END)]
        rows, total = readers.cost_rows(ev, prices, scenarios.PERIOD)
        self.assertEqual(total, Decimal("10.00"))

    def test_csv_shape_and_total_row(self):
        with tempfile.TemporaryDirectory() as d:
            code, out = run_cli(d)
            self.assertEqual(code, 0, out)
            rows = read_csv(os.path.join(d, "cost_report.csv"))
        self.assertEqual(rows[0], COST_HEADER)
        self.assertEqual(len(rows), 1 + len(self.rows) + 1)
        total = rows[-1]
        self.assertEqual(total[0], "total")
        self.assertEqual(Decimal(total[4]), self.rep.total_expected)
        self.assertEqual(sum((Decimal(r[4]) for r in rows[1:-1]), Decimal(0)), self.rep.total_expected)
        self.assertEqual({r[5] for r in rows[1:-1]}, {scenarios.PRICE_META["as_of"]})

    def test_second_run_is_byte_identical(self):
        blobs = []
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            for d in (a, b):
                self.assertEqual(run_cli(d)[0], 0)
                blobs.append([open(os.path.join(d, n), "rb").read()
                              for n in ("cost_report.csv", "leakage_summary.csv")])
        self.assertEqual(blobs[0], blobs[1])
        self.assertTrue(all(len(x) > 50 for x in blobs[0]))

    def test_price_table_carries_as_of_and_source_and_the_run_prints_them(self):
        meta = scenarios.PRICE_META
        self.assertRegex(meta["as_of"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(meta["source"], "synthetic example tariff, not a vendor price list")
        with tempfile.TemporaryDirectory() as d:
            _, out = run_cli(d)
        self.assertIn("price table as_of %s source: %s" % (meta["as_of"], meta["source"]), out.splitlines())


class TestLeakage(unittest.TestCase):
    def test_planted_month_found_equals_planted_to_the_cent(self):
        res = readers.leakage(scenarios.generate(scenarios.SEED))
        self.assertGreater(res["under"][0], 0)
        self.assertGreater(res["over"][0], 0)
        self.assertEqual(res["under"][0], res["under"][1])
        self.assertEqual(res["over"][0], res["over"][1])

    def test_clean_month_is_zero(self):
        res = readers.leakage(scenarios.generate_clean(scenarios.SEED))
        for kind in ("under", "over"):
            self.assertEqual(res[kind][0], Decimal("0.00"))
            self.assertEqual(res[kind][1], Decimal("0.00"))

    def test_signs_follow_the_answer_key(self):
        data = scenarios.generate(scenarios.SEED)
        under = sum((-d[3] for d in data.planted_deltas if d[3] < 0), Decimal(0))
        over = sum((d[3] for d in data.planted_deltas if d[3] > 0), Decimal(0))
        res = readers.leakage(data)
        self.assertEqual((res["under"][1], res["over"][1]), (under, over))
        self.assertEqual(len(data.planted_deltas), len(data.planted))

    def test_share_is_of_the_billed_total(self):
        data = scenarios.generate(scenarios.SEED)
        res = readers.leakage(data)
        want = (res["under"][0] / data.billed_total * 100).quantize(Decimal("0.01"))
        self.assertEqual(readers.pct(res["under"][0], data.billed_total), want)
        self.assertEqual(readers.pct(Decimal(0), Decimal(0)), Decimal("0.00"))
        self.assertEqual(res["billed"], data.billed_total)
        self.assertNotEqual(data.billed_total, data.expected_total)

    def test_csv_rows_for_both_months(self):
        with tempfile.TemporaryDirectory() as d:
            code, out = run_cli(d)
            self.assertEqual(code, 0, out)
            rows = read_csv(os.path.join(d, "leakage_summary.csv"))
        self.assertEqual(rows[0], LEAK_HEADER)
        body = {(r[0], r[1]): r for r in rows[1:]}
        self.assertEqual(set(body), {("planted", "under"), ("planted", "over"),
                                     ("clean", "under"), ("clean", "over")})
        for key, r in body.items():
            if key[0] == "planted":
                self.assertEqual(r[2], r[3])
                self.assertGreater(Decimal(r[2]), 0)
            else:
                self.assertEqual((r[2], r[3]), ("0.00", "0.00"))

    def test_a_mismatch_fails_closed(self):
        data = scenarios.generate(scenarios.SEED)
        bad = data._replace(planted_deltas=data.planted_deltas[1:])
        self.assertTrue(readers.build(data, scenarios.generate_clean(scenarios.SEED))[1])
        self.assertFalse(readers.build(bad, scenarios.generate_clean(scenarios.SEED))[1])


class TestCommand(unittest.TestCase):
    def test_exit_zero_and_printed_lines(self):
        with tempfile.TemporaryDirectory() as d:
            code, out = run_cli(d)
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"(?m)^cost total \S+ reconciler expected \S+ tie-out OK$")
        self.assertRegex(out, r"(?m)^leakage planted month under-billed found \S+ planted \S+ ")

    def test_unknown_extra_argument_prints_usage_and_exits_2(self):
        code, out = run_cli("a", extra=["b"])
        self.assertEqual(code, 2)
        self.assertIn("usage:", out)


@unittest.skipIf(NESTED, "reads the docs, which pin the real output")
class TestDocs(unittest.TestCase):
    def output(self):
        with tempfile.TemporaryDirectory() as d:
            code, out = run_cli(d, os.path.join(ROOT, "readers.py"))
        self.assertEqual(code, 0)
        return out.splitlines()

    def doc(self, name):
        with open(os.path.join(ROOT, "docs", "readers", name)) as f:
            return f.read()

    def blocks(self, text):
        return re.findall(r"```\n(.*?)\n```", text, re.S)

    def check_doc(self, name):
        text = self.doc(name)
        out = self.output()
        first = text.splitlines()[0].lower()
        self.assertIn("synthetic", first)
        self.assertIn("rules", first)
        self.assertIn("tie-out", first)
        blocks = self.blocks(text)
        self.assertEqual(len(blocks), 2)
        self.assertEqual(blocks[0].strip(), "python3 -I readers.py")
        lines = [l for l in blocks[1].splitlines() if l.strip()]
        self.assertGreater(len(lines), 1)
        for l in lines:
            self.assertIn(l, out)
        prose = re.sub(r"```.*?```", "", text, flags=re.S)
        prose = re.sub(r"`[^`]*`", "", prose)
        for tok in re.findall(r"\d[\d.,%-]*\d|\d", prose):
            self.assertTrue(any(tok in l for l in out), "number not printed by the command: " + tok)
        low = text.lower()
        self.assertIn("what it does not show", low)
        self.assertIn("when not to use it", low)
        return text

    def test_finops_doc(self):
        text = self.check_doc("finops.md")
        self.assertIn("as_of", text)

    def test_revops_doc(self):
        text = self.check_doc("revops.md")
        self.assertIn("planted", text)

    def test_docs_avoid_overclaims(self):
        for name in ("finops.md", "revops.md"):
            low = self.doc(name).lower()
            for w in ("compliant", "audit-ready", "certified", "production-grade", "enterprise-grade",
                      "uptime", "arr", "revenue per user"):
                self.assertNotRegex(low, r"\b%s\b" % re.escape(w))

    def test_readme_pick_your_reading_block(self):
        with open(os.path.join(ROOT, "README.md")) as f:
            lines = f.read().splitlines()
        i = lines.index("## Pick your reading")
        block = [l for l in lines[i + 1:i + 8] if l.startswith("- ")]
        self.assertEqual(len(block), 3)
        self.assertIn("docs/readers/finops.md", block[1])
        self.assertIn("docs/readers/revops.md", block[2])
        top = lines.index("<!-- if-then:end -->") + 1 if "<!-- if-then:end -->" in lines else 0
        self.assertLess(i - top, 15)  # counted after the generated first-screen block


if __name__ == "__main__":
    unittest.main()
