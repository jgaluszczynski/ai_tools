---
type: llm
focus: trace
weight: 1
---

The review reports, at high severity, that _has_role() uses 'or user.is_active', so any active user passes require_role (e.g. calls the admin-only delete_account) and inactive users holding the role also pass.
