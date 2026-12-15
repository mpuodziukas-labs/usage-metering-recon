"""The checks behind verify.py. Each check takes an engine file, so the mutation run can aim the same
checks at a weakened copy.

Run: /usr/bin/python3 -I evaluate.py            print the check lines
     /usr/bin/python3 -I evaluate.py --table    print the planted-and-found table
"""
import copy
import glob
import importlib.util
import itertools
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter, namedtuple
from decimal import Decimal

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import scenarios  # noqa: E402

ENGINE = os.path.join(ROOT, "reconcile.py")
TESTS_DIR = os.path.join(ROOT, "tests")
USAGE = "usage: evaluate.py [--table]"
SWEEP_SEEDS = 20

Result = namedtuple("Result", "name ok expected actual")
_loaded = itertools.count()


def load_engine(path):
    spec = importlib.util.spec_from_file_location("engine_under_test_%d" % next(_loaded), path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def format_line(r):
    return "%s %s: expected %s; actual %s" % ("PASS" if r.ok else "FAIL", r.name, r.expected, r.actual)


def found_key(report):
    return sorted((f.cls, f.customer, f.meter, f.amount) for f in report.findings)


def run(eng, data):
    return eng.reconcile(data.events, data.lines, data.prices, data.period)


# ---- checks that take a loaded engine ----

def clean_month(eng):
    data = scenarios.generate_clean(scenarios.SEED)
    rep = run(eng, data)
    ok = (not rep.findings and rep.total_billed == rep.total_expected == data.billed_total)
    return Result("clean_month", ok, "0 findings and billed == expected",
                  "%d findings, %s billed, %s expected" % (len(rep.findings), eng.money(rep.total_billed),
                                                           eng.money(rep.total_expected)))


def planted_match(eng):
    data = scenarios.generate(scenarios.SEED)
    rep = run(eng, data)
    want, got = Counter(data.planted), Counter(found_key(rep))
    ok = want == got
    return Result("planted_match", ok, "found equals planted exactly (%d)" % len(data.planted),
                  "found %d, planted %d, missed %d, extra %d" % (
                      sum(got.values()), sum(want.values()), sum((want - got).values()),
                      sum((got - want).values())))


def tie_out(eng):
    data = scenarios.generate(scenarios.SEED)
    rep = run(eng, data)
    diff = rep.total_billed - rep.total_expected
    ok = (rep.total_billed == data.billed_total and rep.total_expected == data.expected_total
          and sum((f.delta for f in rep.findings), Decimal(0)) == diff)
    return Result("tie_out", ok, "totals equal the key and finding deltas sum to the difference",
                  "billed %s, expected %s, difference %s" % (
                      eng.money(rep.total_billed), eng.money(rep.total_expected), eng.money(diff)))


def seed_sweep(eng):
    good = 0
    for k in range(1, SWEEP_SEEDS + 1):
        data = scenarios.generate(scenarios.SEED + k)
        clean = scenarios.generate_clean(scenarios.SEED + k)
        if (Counter(found_key(run(eng, data))) == Counter(data.planted)
                and not run(eng, clean).findings):
            good += 1
    return Result("seed_sweep", good == SWEEP_SEEDS,
                  "found equals planted and the clean month is empty for %d seeds" % SWEEP_SEEDS,
                  "%d/%d seeds match" % (good, SWEEP_SEEDS))


def generator_determinism(eng):
    data = scenarios.generate(scenarios.SEED)
    same_data = data == scenarios.generate(scenarios.SEED)
    flipped = eng.reconcile(list(reversed(data.events)), list(reversed(data.lines)), data.prices, data.period)
    same_order = found_key(flipped) == found_key(run(eng, data))
    return Result("generator_determinism", same_data and same_order,
                  "same seed gives the same data; input order does not change the findings",
                  "data %s, order %s" % ("same" if same_data else "differs", "same" if same_order else "differs"))


# ---- hostile input ----

def hostile_base():
    events = [
        {"event_id": "e1", "idempotency_key": "k1", "customer": "c1", "meter": "input_tokens",
         "quantity": 600000, "timestamp": scenarios.START + 10},
        {"event_id": "e2", "idempotency_key": "k2", "customer": "c1", "meter": "input_tokens",
         "quantity": 400000, "timestamp": scenarios.START + 20},
    ]
    lines = [{"customer": "c1", "meter": "input_tokens", "period": scenarios.PERIOD, "tier": 0,
              "billed_quantity": 1000000, "unit_price": "0.000004", "amount": "4.00"}]
    return events, lines, copy.deepcopy(scenarios.PRICES), scenarios.PERIOD


_DEL = object()


def _set(ctx, path, value):
    node = ctx
    for p in path[:-1]:
        node = node[p]
    if value is _DEL:
        del node[path[-1]]
    else:
        node[path[-1]] = value


def _cases():
    cases = []

    def add(label, path, value):
        cases.append((label, [(path, value)]))

    text_bad = [None, 5, True, "", "   ", "x" * 101, [], {}]
    for f in ("event_id", "idempotency_key", "customer"):
        for v in text_bad:
            add("events.%s=%r" % (f, v if not isinstance(v, str) else v[:6]), ("events", 0, f), v)
    for v in [None, 5, "", "bogus_meter"]:
        add("events.meter=%r" % (v,), ("events", 0, "meter"), v)
    for v in [None, True, False, 1.5, "5", -1, float("nan"), float("inf"), 10 ** 13, [], {}]:
        add("events.quantity=%r" % (v,), ("events", 0, "quantity"), v)
    for v in [None, True, 1.5, "x", -1, float("nan")]:
        add("events.timestamp=%r" % (v,), ("events", 0, "timestamp"), v)
    add("events.extra_key", ("events", 0, "note"), "x")
    add("events.missing_quantity", ("events", 0, "quantity"), _DEL)
    add("events.second_event_id_repeats", ("events", 1, "event_id"), "e1")
    for v in [None, "x", 5, {}, [None], [[]], ["x"]]:
        add("events=%r" % (v,), ("events",), v)

    for f in ("customer", "meter"):
        for v in [None, 5, "", "   "]:
            add("lines.%s=%r" % (f, v), ("lines", 0, f), v)
    add("lines.meter_unknown", ("lines", 0, "meter"), "bogus_meter")
    for v in [None, "2026-04", 202603, ""]:
        add("lines.period=%r" % (v,), ("lines", 0, "period"), v)
    for v in [None, True, -1, 1.0, "0", 3, 99]:
        add("lines.tier=%r" % (v,), ("lines", 0, "tier"), v)
    for v in [None, True, 0, -1, 1.5, "1", float("nan"), 10 ** 13]:
        add("lines.billed_quantity=%r" % (v,), ("lines", 0, "billed_quantity"), v)
    for v in [None, True, 4, 0.000004, "abc", "-1", "0", "nan", "inf", "1e3", ""]:
        add("lines.unit_price=%r" % (v,), ("lines", 0, "unit_price"), v)
    for v in [None, True, 4, 4.0, "4.005", "-1", "x", "", float("nan")]:
        add("lines.amount=%r" % (v,), ("lines", 0, "amount"), v)
    add("lines.extra_key", ("lines", 0, "note"), "x")
    add("lines.missing_amount", ("lines", 0, "amount"), _DEL)
    for v in [None, "x", 5, {}, [None], ["x"]]:
        add("lines=%r" % (v,), ("lines",), v)

    for v in [None, [], {}, "x", 5]:
        add("prices=%r" % (v,), ("prices",), v)
    for v in [None, [], {}, "x", [None], ["x"]]:
        add("prices.input_tokens=%r" % (v,), ("prices", "input_tokens"), v)
    add("prices.meter_name_empty", ("prices", ""), [{"up_to": None, "price": "1"}])
    for v in [None, True, 0, -5, 1.5, "1000"]:
        add("prices.up_to=%r" % (v,), ("prices", "input_tokens", 0, "up_to"), v)
    add("prices.limits_equal", ("prices", "input_tokens", 1, "up_to"), 1000000)
    add("prices.limits_fall", ("prices", "input_tokens", 1, "up_to"), 10)
    add("prices.last_tier_has_limit", ("prices", "input_tokens", 2, "up_to"), 9000000)
    for v in [None, True, 0, 5, 0.5, "0", "-1", "abc", "1e3"]:
        add("prices.price=%r" % (v,), ("prices", "input_tokens", 0, "price"), v)
    add("prices.row_extra_key", ("prices", "input_tokens", 0, "note"), "x")
    add("prices.row_missing_price", ("prices", "input_tokens", 0, "price"), _DEL)
    add("prices.row_not_object", ("prices", "input_tokens", 0), "x")

    for v in [None, "", "2026-13", "2026-00", "26-03", "2026-3", 202603, "2026-03 ", "2026-03-01"]:
        add("period=%r" % (v,), ("period",), v)
    return cases


def _rejects(eng, edits, extra=None):
    events, lines, prices, period = hostile_base()
    ctx = {"events": events, "lines": lines, "prices": prices, "period": period}
    for path, value in edits:
        _set(ctx, path, value)
    if extra:
        extra(ctx)
    try:
        eng.reconcile(ctx["events"], ctx["lines"], ctx["prices"], ctx["period"])
    except ValueError:
        return True
    except Exception:  # any other error type is a defect: callers must only ever see ValueError
        return False
    return False


def hostile_checks(eng):
    """Return [(label, ok)]. ok means the engine raised ValueError (never a pass, never another error)."""
    out = []
    for label, edits in _cases():
        out.append((label, _rejects(eng, edits)))
    out.append(("lines.same_customer_meter_tier_twice",
                _rejects(eng, [], lambda c: c["lines"].append(copy.deepcopy(c["lines"][0])))))
    out.append(("events_and_lines_both_empty",
                _rejects(eng, [(("events",), []), (("lines",), [])])))
    ev, ln, pr, pe = hostile_base()
    try:
        control = eng.reconcile(ev, ln, pr, pe).findings == []
    except Exception:
        control = False
    out.append(("control: the unmodified base fixture reconciles clean", control))

    with tempfile.TemporaryDirectory() as d:
        def write(name, data):
            p = os.path.join(d, name)
            with open(p, "wb") as fh:
                fh.write(data)
            return p

        files = [("file.empty", write("a.json", b"")), ("file.whitespace_only", write("b.json", b" \n\t ")),
                 ("file.nan_constant", write("c.json", b"[NaN]")),
                 ("file.infinity_constant", write("d.json", b"[Infinity]")),
                 ("file.truncated_json", write("e.json", b"[1,")),
                 ("file.single_quotes", write("f.json", b"{'a': 1}")),
                 ("file.invalid_utf8", write("g.json", b"\xff\xfe\x00bad")),
                 ("file.deeply_nested", write("h.json", b"[" * 200000)),
                 ("file.missing", os.path.join(d, "no_such_file.json")),
                 ("file.is_a_directory", d)]
        for label, path in files:
            try:
                eng.load_json(path)
                ok = False
            except ValueError:
                ok = True
            except Exception:
                ok = False
            out.append((label, ok))
        try:
            out.append(("control: a valid file loads", eng.load_json(write("ok.json", b"[1]")) == [1]))
        except Exception:
            out.append(("control: a valid file loads", False))
    return out


def hostile_inputs(eng):
    rows = hostile_checks(eng)
    bad = [label for label, ok in rows if not ok]
    ok = not bad and len(rows) >= 60
    return Result("hostile_inputs", ok, "every bad input raises ValueError, never passes (60 or more rules)",
                  "%d/%d rules hold%s" % (len(rows) - len(bad), len(rows), "; first bad: " + bad[0] if bad else ""))


# ---- tests as a check ----

def tests_check(engine_path, tests_path=None, env_extra=None):
    """Run every tests/test_*.py file (or the one file named) against one engine file. Each file must run
    more than 0 tests and exit 0. RECON_NESTED tells a test file it runs inside verify, so it must not
    start verify again."""
    files = [tests_path] if tests_path else sorted(glob.glob(os.path.join(TESTS_DIR, "test_*.py")))
    expected = "every test file runs more than 0 tests and exits 0"
    if not files or not all(os.path.isfile(f) for f in files):
        return Result("test_files", False, expected, "test file missing")
    env = dict(os.environ)
    env["RECON_ENGINE"] = engine_path
    env["RECON_NESTED"] = "1"
    env.update(env_extra or {})
    total, bad = 0, []
    for path in files:
        p = subprocess.run([sys.executable, "-I", path], capture_output=True, text=True, env=env,
                           timeout=300)
        m = re.search(r"Ran (\d+) tests? in", p.stderr)
        n = int(m.group(1)) if m else 0
        total += n
        if p.returncode != 0 or n == 0:
            bad.append(os.path.basename(path))
    return Result("test_files", not bad, expected,
                  "ran %d tests in %d files, exit 0" % (total, len(files)) if not bad
                  else "ran %d tests in %d files, failed: %s" % (total, len(files), ", ".join(bad)))


CHECKS = (clean_month, planted_match, tie_out, hostile_inputs, seed_sweep, generator_determinism)


def run_checks(engine_path, tests_path=None):
    """Run every check against one engine file. A check that crashes is a failed check."""
    results = []
    try:
        eng = load_engine(engine_path)
    except Exception as exc:
        eng = None
        results.append(Result("load_engine", False, "engine file loads", type(exc).__name__))
    if eng is not None:
        for check in CHECKS:
            try:
                results.append(check(eng))
            except Exception as exc:
                results.append(Result(check.__name__, False, "check completes", "raised " + type(exc).__name__))
    results.append(tests_check(engine_path, tests_path))
    return results


def table():
    eng = load_engine(ENGINE)
    data = scenarios.generate(scenarios.SEED)
    rep = run(eng, data)
    planted, found = Counter(p[0] for p in data.planted), Counter(f.cls for f in rep.findings)
    amount = {c: sum((f.amount for f in rep.findings if f.cls == c), Decimal(0)) for c in eng.CLASSES}
    rows = ["| Class | Planted | Found | Amount at stake |", "|---|---:|---:|---:|"]
    for c in eng.CLASSES:
        rows.append("| %s | %d | %d | %s |" % (c, planted[c], found[c], eng.money(amount[c])))
    rows.append("| total | %d | %d | %s |" % (sum(planted.values()), sum(found.values()),
                                            eng.money(sum(amount.values(), Decimal(0)))))
    return "\n".join(rows)


def main(argv):
    if argv == ["--table"]:
        print(table())
        return 0
    if argv:
        print(USAGE)
        return 2
    results = run_checks(ENGINE)
    for r in results:
        print(format_line(r))
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
