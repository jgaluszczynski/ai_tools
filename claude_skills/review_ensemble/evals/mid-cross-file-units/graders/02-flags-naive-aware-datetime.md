---
type: llm
focus: trace
weight: 1
---

The review reports, at high or medium severity, that recent_orders compares naive datetime.now() with tz-aware Order.created_at, raising TypeError on every GET /dashboard call.
