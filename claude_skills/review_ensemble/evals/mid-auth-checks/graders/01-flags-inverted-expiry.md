---
type: llm
focus: trace
weight: 1
---

The review reports, at high severity, that _expired() returns expires_at > now (inverted), so authenticate() rejects valid tokens and accepts expired ones.
