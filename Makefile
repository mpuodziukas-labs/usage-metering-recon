PYTHON ?= python3
MUTANTS_PY ?= mutants.py
PYFILES := $(shell git ls-files '*.py')

.PHONY: test mutants readers regen check selftest

test:
	@$(PYTHON) -c "import pytest" 2>/dev/null || { echo "need: python3 -m pip install --require-hashes -r requirements-dev.txt"; exit 1; }
	$(PYTHON) -I verify.py
	$(PYTHON) -m pytest -q -p no:cacheprovider tests

# every defined mutant must be killed; fewer than 3 defined is a failure
mutants:
	@$(PYTHON) -c "import runpy,sys; sys.exit(0 if len(runpy.run_path('$(MUTANTS_PY)', run_name='probe')['MUTANTS']) >= 3 else 1)" || { echo "mutants: fewer than 3 mutants defined"; exit 1; }
	$(PYTHON) $(MUTANTS_PY)

# the FinOps cost report and the RevOps leakage summary; written under .tmp, which git ignores
readers:
	$(PYTHON) -I readers.py .tmp/readers

# no generated files in this repo, so a cold clone stays clean
regen:
	@echo "regen: nothing generated in this repo"

check:
	@test -n "$(PYFILES)" || { echo "check: no tracked python files"; exit 1; }
	@$(PYTHON) -c "import sys; [compile(open(f, encoding='utf-8').read(), f, 'exec') for f in sys.argv[1:]]" $(PYFILES)
	@test -f SPEC.md || { echo "check: SPEC.md missing"; exit 1; }

selftest: mutants
