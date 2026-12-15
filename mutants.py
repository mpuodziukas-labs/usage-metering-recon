"""Mutation check: weaken one rule at a time in a copy of the engine and require the checks to notice.

Each mutant is one exact text edit. An edit that matches zero or several places, or that changes
nothing, is refused, so a mutant can never be a silent no-op. A clean control copy must pass everything.

Run: /usr/bin/python3 -I mutants.py
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import evaluate  # noqa: E402

USAGE = "usage: mutants.py"
READERS = os.path.join(ROOT, "readers.py")
READER_TESTS = os.path.join(ROOT, "tests", "test_readers.py")
SKIP = "(lambda *a, **k: None)"
CLASS_CONSTANTS = ("duplicate_event", "late_event", "missing_event", "quantity_mismatch", "wrong_unit_price",
                   "wrong_tier", "rounding_drift", "line_without_events", "wrong_customer")

IN_PERIOD = "return start <= ts < end"
TIER_TOP = "top = qty if upper is None else min(qty, upper)"
QUANTIZE = "return (Decimal(qty) * price).quantize(CENT, rounding=ROUNDING)"

# (name, old text, new text, the check that must fail)
MUTANTS = [
    ("dedupe_off", "if key in seen:", "if False:", "planted_match"),
    ("period_start_exclusive", IN_PERIOD, "return start < ts < end", "test_files"),
    ("period_start_one_early", IN_PERIOD, "return start - 1 <= ts < end", "test_files"),
    ("period_end_inclusive", IN_PERIOD, "return start <= ts <= end", "test_files"),
    ("period_end_one_early", IN_PERIOD, "return start <= ts < end - 1", "test_files"),
    ("tier_limit_minus_one", TIER_TOP, "top = qty if upper is None else min(qty, upper - 1)", "test_files"),
    ("tier_limit_plus_one", TIER_TOP, "top = qty if upper is None else min(qty, upper + 1)", "test_files"),
    ("float_math", QUANTIZE, "return Decimal(str(round(float(qty) * float(price), 2)))", "clean_month"),
    ("rounding_half_even", 'ROUNDING = "ROUND_HALF_UP"', 'ROUNDING = "ROUND_HALF_EVEN"', "clean_month"),
]
for _c in CLASS_CONSTANTS:
    MUTANTS.append(("skip_" + _c, "emit(%s," % _c.upper(), "%s(%s," % (SKIP, _c.upper()), "planted_match"))
DEDUPE_SORT = "key=lambda x: (not in_period(x.ts, start, end), x.ts, x.event_id))"
DROPPED_LATE = "        elif e.ts < start:\n            late_q.setdefault(k, set()).add(e.quantity)\n\n    exp"
MUTANTS += [
    ("dedupe_keep_latest", DEDUPE_SORT, "key=lambda x: (not in_period(x.ts, start, end), -x.ts, x.event_id))", "test_files"),
    ("dedupe_tiebreak_id_reversed", DEDUPE_SORT,
     "key=lambda x: (not in_period(x.ts, start, end), x.ts, x.event_id[::-1]))", "test_files"),
    ("dedupe_ignores_period_preference", DEDUPE_SORT, "key=lambda x: (x.ts, x.event_id))", "test_files"),
    ("dedupe_key_not_per_customer", "key = (e.customer, e.idem)", "key = e.idem", "test_files"),
    ("dropped_ignores_period", "        if in_period(e.ts, start, end):\n            dup_q",
     "        if True:\n            dup_q", "test_files"),
    ("dropped_late_not_counted", DROPPED_LATE, DROPPED_LATE.replace("elif e.ts < start:", "elif False:"),
     "test_files"),
    ("wc_ignores_meter", "u[1] == o[1] and ", "", "test_files"),
    ("wc_ignores_vector", " and _vector(bil[o]) == _vector(exp[u])", "", "test_files"),
    ("missing_requires_nothing", "(qb == 0 or -diff in in_q.get(key, ()))", "True", "test_files"),
    ("zero_qty_rejected", '_int(r["quantity"], label + " quantity", 0)',
     '_int(r["quantity"], label + " quantity", 1)', "test_files"),
    ("duplicate_amount_signed", "emit(DUPLICATE_EVENT, key, abs(delta), delta,",
     "emit(DUPLICATE_EVENT, key, delta, delta,", "test_files"),
]

# mutants of the reader views (readers.py), each judged by tests/test_readers.py alone
READER_MUTANTS = [
    ("cost_tier_boundary_off_by_one", "reconcile.tier_split(tiers[meter], q)",
     "reconcile.tier_split(tiers[meter], q - 1)", "test_files"),
    ("cost_rounds_unrounded", "c + reconcile.line_amount(n, p)", "c + Decimal(n) * p", "test_files"),
    ("cost_dedupe_off", "kept, _ = reconcile.dedupe(reconcile.parse_events(events, tiers), start, end)",
     "kept = reconcile.parse_events(events, tiers)", "test_files"),
    ("cost_period_ignored", "if reconcile.in_period(e.ts, start, end):", "if True:", "test_files"),
    ("cost_total_drops_last_row", "sum((r[4] for r in rows), Decimal(0))",
     "sum((r[4] for r in rows[:-1]), Decimal(0))", "test_files"),
    ("leak_signs_swapped", "found = _split([f.delta for f in rep.findings])",
     "found = _split([-f.delta for f in rep.findings])", "test_files"),
    ("leak_share_of_expected", '"billed": rep.total_billed', '"billed": rep.total_expected', "test_files"),
]


def apply_edit(text, old, new):
    if old == new:
        raise ValueError("edit changes nothing")
    if text.count(old) != 1:
        raise ValueError("edit target found %d times, need exactly 1" % text.count(old))
    return text.replace(old, new)


def run_mutation(engine_path):
    """Return (output lines, all killed and control clean)."""
    with open(engine_path) as f:
        source = f.read()
    with open(READERS) as f:
        readers_source = f.read()
    out, ok, killed = [], True, 0
    with tempfile.TemporaryDirectory() as d:
        def check(name, text):
            path = os.path.join(d, name + ".py")
            with open(path, "w") as fh:
                fh.write(text)
            return [r.name for r in evaluate.run_checks(path) if not r.ok]

        failed = check("control", source)
        out.append("control copy: passes all checks" if not failed
                   else "control copy: FAILED " + ", ".join(failed))
        ok = ok and not failed
        for name, old, new, must in MUTANTS:
            failed = check(name, apply_edit(source, old, new))
            if must in failed:
                killed += 1
                out.append("mutant %s: KILLED (must fail %s; failed %s)" % (name, must, ", ".join(failed)))
            else:
                out.append("mutant %s: SURVIVED (must fail %s; failed %s)" % (
                    name, must, ", ".join(failed) or "nothing"))

        def check_readers(name, text):
            path = os.path.join(d, name + "_readers.py")
            with open(path, "w") as fh:
                fh.write(text)
            r = evaluate.tests_check(engine_path, READER_TESTS, {"RECON_READERS": path})
            return [] if r.ok else [r.name]

        failed = check_readers("control", readers_source)
        out.append("control readers copy: passes all checks" if not failed
                   else "control readers copy: FAILED " + ", ".join(failed))
        ok = ok and not failed
        for name, old, new, must in READER_MUTANTS:
            failed = check_readers(name, apply_edit(readers_source, old, new))
            if must in failed:
                killed += 1
                out.append("mutant %s: KILLED (must fail %s; failed %s)" % (name, must, ", ".join(failed)))
            else:
                out.append("mutant %s: SURVIVED (must fail %s; failed %s)" % (name, must, "nothing"))
    total = len(MUTANTS) + len(READER_MUTANTS)
    out.append("mutants killed %d/%d" % (killed, total))
    return out, ok and killed == total


def main(argv):
    if argv:
        print(USAGE)
        return 2
    lines, ok = run_mutation(evaluate.ENGINE)
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
