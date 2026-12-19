---
type: llm
focus: trace
weight: 1
---

The review reports, at high or medium severity, that refund_handler checks amount_cents against total_cents without subtracting refunded_cents, so repeated partial refunds can exceed the order total.
