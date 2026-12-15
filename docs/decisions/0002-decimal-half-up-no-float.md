# 0002: money is Decimal with explicit half-up rounding, and the engine contains no float

Status: accepted (2026-12-15)

## Context

Unit prices are fractions of a cent (for example 0.000004 per token) and a line is quantity times price
rounded to a cent. A reconciler that disagrees with an invoice by one cent per line produces false findings
at volume, and a reconciler that hides such a cent hides real ones.

## Decision

`reconcile.line_amount` computes `Decimal(qty) * price` and quantizes to 0.01 with `ROUND_HALF_UP`. Prices
enter as plain decimal strings; a float, zero, negative or non-plain price is rejected with `ValueError`.
A test asserts that the word float does not appear in the engine source.

## Alternatives considered

- Binary float: 0.1-style representation error makes the same line round differently on different paths.
  Lost; mutant `float_math` replaces the line math with float and the clean month goes red.
- Integer micro-units: exact and fast, but every price and amount needs a scale factor that a reviewer must
  trust. Lost on readability for a reference implementation.
- Python's default `ROUND_HALF_EVEN`: statistically unbiased, but invoices conventionally round half up, so
  the engine would disagree with the invoice on exact halves. Lost; mutant `rounding_half_even`.

## Consequences

- Decimal arithmetic is slower than float. At the sizes here (a month of generated events) that is not
  measurable, and it is not benchmarked at scale.
- The rounding mode is a convention of this reference, not a fact about any real provider. A provider that
  rounds per tier, or per month rather than per line, would need a different rule; the README lists proration,
  credits and tax as not covered.
- The generator computes its answer key with its own tier and rounding code and does not import the engine,
  so a rounding bug in the engine cannot also appear in the key (see 0003).
