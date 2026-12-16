# Changelog

## 2026-12-16

- docs: first-screen if/then block, control map with OSCAL file, plainer README prose

## Unreleased
- docs: selftest make target runs mutants.py, named in the README Quickstart (2026-12-15)
- docs: decision records 0001-0003, trade-offs, failure modes, prior art (2026-12-15)
- feat: reader views, a FinOps cost report and a RevOps leakage summary (`readers.py`), 7 reader mutants, `make readers`, docs/readers pages (2026-12-15)
- docs: plain wording in README (2026-12-14)

## 2026-12-13
- build: Makefile install hint points at the hash-locked requirements file

- ci: hash-locked test dependencies (--require-hashes) and SHA-pinned actions
- feat: add make targets and spec

| Date | Change |
|---|---|
| 2026-11-26 | feat: usage-versus-invoice reconciler with 9 discrepancy classes, seeded month generator, answer-key check, tie-out to the cent |
| 2026-11-26 | feat: boundary tests, hostile-input rules, seed sweep and a mutation check with 18 mutants |
| 2026-11-26 | fix: idempotency key scoped per customer; a repeat whose earlier copy is before the period no longer flags a correct invoice |
| 2026-11-26 | test: QA survivor tests, 11 more mutants (29 in all), mutation score and CI use every test file; known limits stated in the README |
| 2026-12-03 | ci: test matrix 3.10 and 3.12; the hosted runner image no longer ships 3.9 |
