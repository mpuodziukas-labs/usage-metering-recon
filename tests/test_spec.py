"""One or more tests per SPEC.md requirement. The requirement number is in the test name.

Run: python3 tests/test_spec.py
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import evaluate  # noqa: E402
import mutants  # noqa: E402
import scenarios  # noqa: E402

ENGINE_PATH = os.environ.get("RECON_ENGINE")
NESTED = os.environ.get("RECON_NESTED") == "1"
needs_project = unittest.skipIf(NESTED, "runs the whole project, so not inside verify")


def _load():
    if not ENGINE_PATH:
        import reconcile
        return reconcile
    spec = importlib.util.spec_from_file_location("reconcile_under_test", ENGINE_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


reconcile = _load()
VERIFY = None


def run_script(name, args=(), env_extra=None):
    env = dict(os.environ)
    env.update(env_extra or {})
    path = ENGINE_PATH if (name == "reconcile.py" and ENGINE_PATH) else os.path.join(ROOT, name)
    p = subprocess.run([sys.executable, "-I", path] + list(args),
                       capture_output=True, text=True, timeout=300, env=env, cwd=ROOT)
    return p.returncode, p.stdout + p.stderr


def verify_once():
    global VERIFY
    if VERIFY is None:
        VERIFY = run_script("verify.py")
    return VERIFY


def found_key(report):
    return sorted((f.cls, f.customer, f.meter, f.amount) for f in report.findings)


def planted_run(seed):
    data = scenarios.generate(seed)
    report = reconcile.reconcile(data.events, data.lines, data.prices, data.period)
    return data, report


class TestClasses(unittest.TestCase):
    def test_R1_nine_classes_each_planted_three_times(self):
        self.assertEqual(len(reconcile.CLASSES), 9)
        self.assertEqual([c for c, _ in scenarios.PLANTED], list(reconcile.CLASSES))
        data = scenarios.generate(scenarios.SEED)
        counts = Counter(p[0] for p in data.planted)
        self.assertEqual(dict(counts), {c: 3 for c in reconcile.CLASSES})
        self.assertEqual(len(data.planted), 27)

    def test_R2_clean_month_has_no_findings(self):
        data = scenarios.generate_clean(scenarios.SEED)
        self.assertEqual(data.planted, [])
        self.assertGreater(len(data.events), 100)
        self.assertGreater(len(data.lines), 50)
        report = reconcile.reconcile(data.events, data.lines, data.prices, data.period)
        self.assertEqual(report.findings, [])
        self.assertEqual(report.total_billed, report.total_expected)
        self.assertEqual(report.total_billed, data.billed_total)
        self.assertGreater(report.total_billed, 0)

    def test_R3_found_equals_planted_exactly(self):
        data, report = planted_run(scenarios.SEED)
        self.assertEqual(found_key(report), sorted(data.planted))

    def test_R3_every_finding_has_class_customer_meter_amount(self):
        _, report = planted_run(scenarios.SEED)
        for f in report.findings:
            self.assertIn(f.cls, reconcile.CLASSES)
            self.assertTrue(f.customer and f.meter)
            self.assertIs(type(f.amount), Decimal)
            self.assertGreaterEqual(f.amount, 0)
            self.assertGreater(f.amount, 0, f)

    def test_R4_totals_tie_to_the_cent(self):
        data, report = planted_run(scenarios.SEED)
        self.assertEqual(report.total_billed, data.billed_total)
        self.assertEqual(report.total_expected, data.expected_total)
        self.assertEqual(sum(f.delta for f in report.findings),
                         report.total_billed - report.total_expected)
        self.assertNotEqual(report.total_billed, report.total_expected)

    def test_R5_money_is_decimal_and_engine_has_no_float(self):
        with open(ENGINE_PATH or os.path.join(ROOT, "reconcile.py")) as f:
            self.assertNotIn("float", f.read())
        _, report = planted_run(scenarios.SEED)
        for f in report.findings:
            self.assertIs(type(f.delta), Decimal)
        self.assertIs(type(report.total_billed), Decimal)

    def test_R6_generator_is_deterministic(self):
        self.assertEqual(scenarios.generate(scenarios.SEED), scenarios.generate(scenarios.SEED))
        self.assertNotEqual(scenarios.generate(scenarios.SEED), scenarios.generate(scenarios.SEED + 1))

    def test_R7_period_edges_are_present_in_the_clean_month(self):
        data = scenarios.generate_clean(scenarios.SEED)
        stamps = {e["timestamp"] for e in data.events}
        start, end = reconcile.period_bounds(data.period)
        for t in (start - 1, start, end - 1, end):
            self.assertIn(t, stamps)

    def test_R7_tier_limits_are_present_in_the_clean_month(self):
        data = scenarios.generate_clean(scenarios.SEED)
        totals = Counter()
        for e in data.events:
            start, end = reconcile.period_bounds(data.period)
            if start <= e["timestamp"] < end:
                totals[(e["customer"], e["meter"])] += e["quantity"]
        have = set(totals.values())
        for limit in (1000000, 1000001, 500000, 500001, 1000, 1001, 5000000, 5000001):
            self.assertIn(limit, have)


@needs_project
class TestSeeds(unittest.TestCase):
    def test_R8_twenty_five_other_seeds_found_equals_planted(self):
        bad = []
        for k in range(1, 26):
            data, report = planted_run(scenarios.SEED + k)
            if found_key(report) != sorted(data.planted):
                bad.append(scenarios.SEED + k)
            clean = scenarios.generate_clean(scenarios.SEED + k)
            extra = reconcile.reconcile(clean.events, clean.lines, clean.prices, clean.period)
            if extra.findings:
                bad.append(("clean", scenarios.SEED + k))
        self.assertEqual(bad, [])


class TestHostile(unittest.TestCase):
    def test_R9_every_hostile_rule_holds(self):
        out = evaluate.hostile_checks(reconcile)
        self.assertGreaterEqual(len(out), 60)
        self.assertEqual([label for label, ok in out if not ok], [])

    def test_R9_base_fixture_is_valid_so_rejections_are_real(self):
        events, lines, prices, period = evaluate.hostile_base()
        self.assertEqual(reconcile.reconcile(events, lines, prices, period).findings, [])

    def test_R9_nothing_to_reconcile_is_an_error(self):
        with self.assertRaises(ValueError):
            reconcile.reconcile([], [], evaluate.hostile_base()[2], "2026-03")


@needs_project
class TestCommandLine(unittest.TestCase):
    def test_R10_unknown_argument_prints_usage_and_exits_2(self):
        for script in ("verify.py", "evaluate.py", "reconcile.py"):
            code, out = run_script(script, ["--bogus"])
            self.assertEqual(code, 2, script)
            self.assertIn("usage", out.lower(), script)
            self.assertNotIn("Traceback", out, script)

    def test_R10_extra_argument_to_verify_exits_2(self):
        code, out = run_script("verify.py", ["x"])
        self.assertEqual(code, 2)

    def test_R11_reconcile_cli_finds_planted_and_exits_1(self):
        data = scenarios.generate(scenarios.SEED)
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for name, obj in (("events", data.events), ("lines", data.lines), ("prices", data.prices)):
                p = os.path.join(d, name + ".json")
                with open(p, "w") as f:
                    json.dump(obj, f)
                paths.append(p)
            code, out = run_script("reconcile.py", paths + [data.period])
        self.assertEqual(code, 1)
        self.assertIn("findings 27", out)
        self.assertEqual(out.count("\nfinding ") + (1 if out.startswith("finding ") else 0), 27)

    def test_known_limit_a_path_starting_with_a_dash_is_read_as_a_flag(self):
        code, out = run_script("reconcile.py", ["-events.json", "lines.json", "prices.json", "2026-03"])
        self.assertEqual(code, 2)
        self.assertIn("usage", out)

    def test_R11_reconcile_cli_clean_month_exits_0(self):
        data = scenarios.generate_clean(scenarios.SEED)
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for name, obj in (("events", data.events), ("lines", data.lines), ("prices", data.prices)):
                p = os.path.join(d, name + ".json")
                with open(p, "w") as f:
                    json.dump(obj, f)
                paths.append(p)
            code, out = run_script("reconcile.py", paths + [data.period])
        self.assertEqual(code, 0)
        self.assertIn("findings 0", out)

    def test_R11_reconcile_cli_empty_file_exits_3_without_traceback(self):
        data = scenarios.generate_clean(scenarios.SEED)
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for name, obj in (("events", None), ("lines", data.lines), ("prices", data.prices)):
                p = os.path.join(d, name + ".json")
                with open(p, "w") as f:
                    if obj is not None:
                        json.dump(obj, f)
                paths.append(p)
            code, out = run_script("reconcile.py", paths + [data.period])
        self.assertEqual(code, 3)
        self.assertIn("empty file", out)
        self.assertNotIn("Traceback", out)


@needs_project
class TestVerify(unittest.TestCase):
    def test_R12_verify_exits_0_and_last_line_is_8_of_8(self):
        code, out = verify_once()
        self.assertEqual(code, 0)
        self.assertEqual(out.rstrip("\n").splitlines()[-1], "VERIFY 8/8")

    def test_R12_zero_tests_fails_verify(self):
        with tempfile.TemporaryDirectory() as d:
            empty = os.path.join(d, "test_empty.py")
            with open(empty, "w") as f:
                f.write("import unittest\nif __name__ == '__main__':\n    unittest.main()\n")
            code, out = run_script("verify.py", env_extra={"RECON_TESTS": empty})
        self.assertEqual(code, 1)
        self.assertIn("FAIL test_files", out)
        self.assertEqual(out.rstrip("\n").splitlines()[-1], "VERIFY 7/8")

    def test_R12_test_check_counts_every_test_file(self):
        _, out = verify_once()
        files = [f for f in os.listdir(os.path.join(ROOT, "tests")) if re.fullmatch(r"test_.*\.py", f)]
        self.assertGreaterEqual(len(files), 3)
        self.assertIn("test_qa_survivors.py", files)
        m = re.search(r"actual ran (\d+) tests in (\d+) files, exit 0", out)
        self.assertIsNotNone(m)
        self.assertEqual(int(m.group(2)), len(files))
        self.assertGreater(int(m.group(1)), 0)

    def test_R12_one_failing_test_file_fails_the_check(self):
        with tempfile.TemporaryDirectory() as d:
            bad = os.path.join(d, "test_bad.py")
            with open(bad, "w") as f:
                f.write("import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n"
                        "        self.assertTrue(False)\nif __name__ == '__main__':\n    unittest.main()\n")
            result = evaluate.tests_check(os.path.join(ROOT, "reconcile.py"), bad)
        self.assertFalse(result.ok)
        self.assertIn("test_bad.py", result.actual)

    def test_R12_tests_check_rejects_a_missing_test_file(self):
        result = evaluate.tests_check(os.path.join(ROOT, "reconcile.py"),
                                      os.path.join(ROOT, "tests", "no_such_test.py"))
        self.assertFalse(result.ok)


@needs_project
class TestMutation(unittest.TestCase):
    def test_R13_every_mutant_killed_and_control_passes(self):
        _, out = verify_once()
        self.assertIn("control copy: passes all checks", out)
        n = len(mutants.MUTANTS) + len(mutants.READER_MUTANTS)
        self.assertEqual(n, 36)
        self.assertIn("mutants killed %d/%d" % (n, n), out)
        self.assertEqual(out.count(": KILLED ("), n)
        self.assertNotIn("SURVIVED", out)

    def test_R13_mutant_names_cover_the_required_edits(self):
        names = {m[0] for m in mutants.MUTANTS}
        for need in ("dedupe_off", "period_start_exclusive", "period_start_one_early",
                     "period_end_inclusive", "period_end_one_early", "tier_limit_minus_one",
                     "tier_limit_plus_one", "float_math", "rounding_half_even"):
            self.assertIn(need, names)
        for cls in reconcile.CLASSES:
            self.assertIn("skip_" + cls, names)
        for need in ("dedupe_keep_latest", "dedupe_tiebreak_id_reversed", "dedupe_ignores_period_preference",
                     "dedupe_key_not_per_customer", "dropped_ignores_period", "dropped_late_not_counted",
                     "wc_ignores_meter", "wc_ignores_vector", "missing_requires_nothing",
                     "zero_qty_rejected", "duplicate_amount_signed"):
            self.assertIn(need, names)
        reader_names = {m[0] for m in mutants.READER_MUTANTS}
        for need in ("cost_tier_boundary_off_by_one", "leak_signs_swapped"):
            self.assertIn(need, reader_names)

    def test_R13_mutation_score_uses_every_check_verify_runs(self):
        with open(os.path.join(ROOT, "mutants.py")) as f:
            self.assertIn("evaluate.run_checks(path)", f.read())
        with open(os.path.join(ROOT, "verify.py")) as f:
            self.assertIn("evaluate.run_checks(engine", f.read())
        self.assertEqual(len(evaluate.CHECKS) + 1, 7)

    def test_R13_noop_or_ambiguous_edit_is_refused(self):
        with self.assertRaises(ValueError):
            mutants.apply_edit("abc", "abc", "abc")
        with self.assertRaises(ValueError):
            mutants.apply_edit("a a", "a", "b")
        with self.assertRaises(ValueError):
            mutants.apply_edit("abc", "zzz", "b")


@needs_project
class TestRepo(unittest.TestCase):
    def files(self):
        out = []
        for base, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in (".git", ".tmp", "__pycache__")]
            for f in files:
                out.append(os.path.join(base, f))
        return out

    def test_R12_ci_runs_every_test_file(self):
        with open(os.path.join(ROOT, ".github", "workflows", "ci.yml")) as f:
            ci = f.read()
        self.assertIn("tests/test_*.py", ci)
        self.assertNotIn("python3 tests/test_spec.py", ci)

    def test_R14_no_non_ascii_bytes_in_any_file(self):
        files = self.files()
        self.assertGreater(len(files), 10)
        for path in files:
            with open(path, "rb") as fh:
                data = fh.read()
            bad = [b for b in data if b > 127]
            self.assertEqual(bad, [], path)

    def test_R14_no_internal_names_in_repo(self):
        banned = ["obs" + "idian", "ic" + "m/", "dewater" + "mark", "fab" + "le", "op" + "us",
                  "son" + "net", "hai" + "ku", "cla" + "ude", "anthr" + "opic", "/Us" + "ers/",
                  "michael" + "puod", "co-auth" + "ored", "~" + "/."]
        files = self.files()
        self.assertGreater(len(files), 10)
        for path in files:
            with open(path, errors="replace") as fh:
                text = fh.read().lower()
            for b in banned:
                self.assertNotIn(b.lower(), text, (path, b))

    def test_R14_spec_price_table_matches_the_generator(self):
        with open(os.path.join(ROOT, "SPEC.md")) as f:
            spec = f.read()
        for meter, tiers in scenarios.PRICES.items():
            row = [l for l in spec.splitlines() if l.startswith("| %s |" % meter)]
            self.assertEqual(len(row), 1, meter)
            for t in tiers:
                self.assertIn(" %s |" % t["price"], row[0] + " |")
                if t["up_to"] is not None:
                    self.assertIn(" %d |" % t["up_to"], row[0])

    def test_R14_spec_has_numbered_requirements_and_threats(self):
        with open(os.path.join(ROOT, "SPEC.md")) as f:
            spec = f.read()
        nums = [int(n) for n in re.findall(r"^- R(\d+) ", spec, re.M)]
        self.assertEqual(nums, list(range(1, 17)))
        self.assertIn("Threats to the claim", spec)
        self.assertIn("Pre-mortem", spec)

    def test_R14_required_files_exist(self):
        for name in ("README.md", "SPEC.md", "verify.py", "mutants.py", "CHANGELOG.md", "LICENSE",
                     ".gitignore", ".github/workflows/ci.yml", "tests/test_spec.py",
                     "tests/test_boundary.py", "tests/test_qa_survivors.py", "tests/test_readers.py", "readers.py",
                     "docs/readers/finops.md", "docs/readers/revops.md"):
            self.assertTrue(os.path.exists(os.path.join(ROOT, name)), name)


@needs_project
class TestReadme(unittest.TestCase):
    def readme(self):
        with open(os.path.join(ROOT, "README.md")) as f:
            return f.read()

    def test_R15_title_and_proves_line(self):
        lines = self.readme().splitlines()
        self.assertEqual(lines[0], "# usage-metering-recon")
        self.assertEqual(lines[1], "")
        self.assertTrue(lines[2].startswith("Shows: "))

    def test_R15_results_block_equals_verify_output(self):
        _, out = verify_once()
        text = self.readme()
        head = "## Results\n\n```\n"
        i = text.index(head) + len(head)
        j = text.index("\n```", i)
        self.assertEqual(text[i:j], out.rstrip("\n"))

    def test_R15_planted_table_equals_evaluate_table(self):
        code, out = run_script("evaluate.py", ["--table"])
        self.assertEqual(code, 0)
        lines = self.readme().splitlines()
        i = lines.index("## Planted and found") + 1
        while not lines[i].startswith("|"):
            i += 1
        got = []
        while i < len(lines) and lines[i].startswith("|"):
            got.append(lines[i])
            i += 1
        self.assertEqual(got, out.rstrip("\n").splitlines())

    def test_R15_synthetic_said_once(self):
        self.assertEqual(self.readme().lower().count("synthetic"), 1)

    def test_R15_prose_figures_equal_command_output(self):
        text = self.readme()
        _, out = verify_once()
        self.assertIn("%d discrepancy classes" % len(reconcile.CLASSES), text)
        self.assertIn("%d planted discrepancies" % len(scenarios.generate(scenarios.SEED).planted), text)
        m = re.search(r"mutants killed (\d+)/(\d+)", out)
        self.assertIn("%s mutants" % m.group(2), text)
        m = re.search(r"actual (\d+)/(\d+) seeds", out)
        self.assertIn("%s seeds" % m.group(2), text)
        m = re.search(r"VERIFY (\d+)/(\d+)", out)
        self.assertIn("VERIFY %s/%s" % (m.group(1), m.group(2)), text)
        self.assertIn("%d checks" % int(m.group(2)), text)

    def test_R15_limitations_name_each_known_gap(self):
        text = self.readme()
        i = text.index("## Limitations")
        part = text[i:]
        self.assertIn("100 units", part)  # the cancelling-errors example
        for need in ("cancel", "hide", "coincidence", "duplicate label", "starts with a dash"):
            self.assertIn(need, part)
        self.assertIn("300", text)

    def test_R15_lists_what_is_not_covered(self):
        text = self.readme().lower()
        for item in ("proration", "credits", "tax", "currency conversion", "real provider invoices"):
            self.assertIn(item, text)

    def test_R15_no_marketing_words(self):
        text = self.readme().lower()
        for w in ["power" "ful", "ro" "bust", "seam" "less", "bla" "zing", "cutting" "-edge", "world" "-class",
                  "best" "-in-class", "enterprise" "-grade", "production" "-grade", "state" "-of-the-art",
                  "revolution" "ary", "lever" "age", "game" "-chang"]:
            self.assertNotIn(w, text)


if __name__ == "__main__":
    unittest.main(verbosity=1)
