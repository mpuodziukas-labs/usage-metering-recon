# 0001: half-open period, and the kept copy of a repeated event is the earliest one inside it

Status: accepted (2026-12-15)

## Context

Usage events arrive with an idempotency key, and retries produce repeats. An invoice for one period has to
decide two things for every event: is it in this period, and which of several copies is the real one. Both
choices move money, and both are easy to get wrong by one second or one copy.

## Decision

The period is the half-open interval [start, end) in UTC epoch seconds, so an event exactly at the start is in
and one exactly at the end is out. Copies are grouped by customer and idempotency key. The kept copy is the
earliest one inside the period, then by event id; with none inside, the earliest overall. A later copy inside
the period is a `duplicate_event`, a copy before the period is a `late_event`, a copy at or after the end is
ignored (`reconcile.dedupe`, rules in `SPEC.md`).

## Alternatives considered

- Closed interval [start, end]: an event on the boundary second would be billed in two adjacent periods.
  Lost because the boundary event is counted twice in a month-over-month run.
- Keep the latest copy: reads the retry as the real event and shifts its timestamp. Lost; the mutant
  `dedupe_keep_latest` shows the tests notice.
- Keep the earliest copy overall, ignoring the period: a repeat whose first copy is in the previous month
  would make a correct invoice (billing the in-period copy once) look wrong. Lost; mutant
  `dedupe_ignores_period_preference` and `test_in_period_copy_billed_once_is_a_correct_invoice` cover it.
- Idempotency key global across customers: one customer's retry would swallow another's event. Lost; mutant
  `dedupe_key_not_per_customer`.

## Consequences

- The `late_event` label rests on the key alone. If a provider reuses a key for different usage, the repeat
  is dropped as a duplicate; nothing here can see that.
- Errors can cancel: a pre-period copy billed in place of a missing in-period event of the same size reports
  nothing, because an invoice line holds no event id. `test_gap_is_real_the_wrong_invoice_reports_nothing_and_totals_tie`
  pins this as a known gap rather than hiding it.
- Boundary seconds are tested on both sides in `tests/test_boundary.py`.
