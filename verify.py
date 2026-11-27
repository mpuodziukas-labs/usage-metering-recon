"""The one command. Runs every check, then the mutation check, and prints VERIFY N/N.

Run: /usr/bin/python3 -I verify.py
Exit 0 only when every check passes. Any argument prints usage and exits 2.
"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import evaluate  # noqa: E402
import mutants  # noqa: E402

USAGE = "usage: verify.py (no arguments)"
TOTAL = 8


def main(argv):
    if argv:
        print(USAGE)
        return 2
    engine = os.environ.get("RECON_ENGINE") or evaluate.ENGINE
    results = evaluate.run_checks(engine, os.environ.get("RECON_TESTS"))
    for r in results:
        print(evaluate.format_line(r))
    lines, ok = mutants.run_mutation(engine)
    print("\n".join(lines))
    killed = lines[-1].split()[-1]
    mutation = evaluate.Result("mutation", ok, "control passes and every mutant is killed",
                               "mutants killed " + killed)
    results.append(mutation)
    print(evaluate.format_line(mutation))
    passed = sum(1 for r in results if r.ok)
    print("VERIFY %d/%d" % (passed, TOTAL))
    return 0 if passed == TOTAL and len(results) == TOTAL else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
