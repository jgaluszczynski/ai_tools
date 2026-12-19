---
type: llm
focus: trace
weight: 1
---

The review reports, at high severity, that _charge_with_retry creates a new idempotency key on every attempt, so retrying after a PaymentTimeout (when the first charge may have succeeded) can charge the customer twice.
