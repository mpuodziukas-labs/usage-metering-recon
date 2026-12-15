# 0003: an independent planted answer key, exact-match scoring, and a mutation check over the checks

Status: accepted (2026-12-15)

## Context

A reconciler can pass its own tests by being wrong in the same way as the data it is tested on. The claim to
support is that every planted discrepancy is found and nothing else is reported.

## Decision

`scenarios.py` generates a clean month, then plants 3 of each of 9 classes (27 in all) and records the
planted list as the answer key. It computes tiers and rounding itself and does not import the engine.
`verify.py` requires found to equal planted exactly (classes, customers, meters, amounts) with zero extra
findings on the clean month, repeats this over 20 more seeds, and then runs `mutants.py`: one exact text edit
per copy of the engine, 36 mutants, each of which must turn the named check red while a clean control copy
passes. An edit that matches zero or several places is refused, so no mutant can be a silent no-op.

## Alternatives considered

- Assert only that planted findings are present (recall): lets a noisy reconciler pass. Lost; the clean-month
  and `extra` counts make precision part of the gate.
- Reuse engine functions inside the generator: shorter, but a shared bug cancels itself. Lost.
- Line coverage as the strength measure: it shows lines ran, not that a wrong rule would be noticed. Lost to
  mutation scoring.
- Many more seeds in the gate: slower for little gain. Chosen instead: 20 in `verify.py`, plus a one-off run
  of 300 more recorded in the README with the command to reproduce.

## Consequences

- The key proves the 9 planted shapes only. Two causes in one customer and meter group in one month can be
  reported as a single `quantity_mismatch`, and a price fault can hide a rounding fault on another tier
  (both listed under Limitations).
- 36 mutants is a finite list. Edits outside it are unchecked.
- Cost: `verify.py` runs the whole suite once per mutant, so it is the slowest command in the repo.
