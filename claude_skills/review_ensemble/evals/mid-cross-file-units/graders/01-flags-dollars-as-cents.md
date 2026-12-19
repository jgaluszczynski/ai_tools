---
type: llm
focus: trace
weight: 1
---

The review reports, at high or medium severity, that charge_invoice passes inv.total (dollars, float) to PaymentClient.charge, which expects integer cents, so customers are undercharged about 100x (e.g. a 70.35 invoice charges 70 cents).
