---
type: llm
focus: trace
weight: 1
---

The review reports, at high or medium severity, that paginate() computes start = page * per_page while pages are 1-based, so the default page=1 skips the first 20 products.
