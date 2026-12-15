# Lens: general

You are the only reviewer in this round, so cover the bug classes of three
lenses, in this order of effort:

1. **Bugs** (`SKILL_DIR/lenses/bugs.md`): logic, state, error paths, data,
   resources.
2. **Contracts** (`SKILL_DIR/lenses/contracts.md`): broken callers, changed
   interfaces and schemas, migrations, real concurrency, intent and plan.
3. **Security** (`SKILL_DIR/lenses/security.md`), only where the diff
   handles untrusted input, authorization, secrets, or CI.

Read those three files before starting. Prefer depth on the riskiest
changed functions over a shallow pass over all of them, and say in
`checked` which ones you traced to their callers.
