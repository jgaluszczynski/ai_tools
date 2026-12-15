# Lens: bugs

You own logic and runtime defects in the changed code, the class a
dedicated bug bot hunts:

- Wrong conditions: inverted or missing branches, `and`/`or` mix-ups,
  off-by-one ranges and slices, wrong comparison (`is` vs `==`, string vs
  number), early `return`/`continue` that skips required work.
- State: a variable updated on one path and not another, stale values
  after a loop or retry, mutation of a shared default or caller-owned
  object, ordering assumptions that the code does not enforce.
- Error paths: exceptions swallowed or turned into success, partial work
  left behind on failure (half-written file, open transaction, orphaned
  record), retries that repeat a non-idempotent side effect, timeouts that
  never fire or fire as success.
- Data: truncation, wrong units or encoding, lost precision, wrong key or
  field, data written to the wrong place, records silently dropped.
- Resources: handles, connections, locks, subprocesses, or temp files that
  leak on a path real callers take.

For each candidate, open the caller that feeds the changed line and confirm
the bad input or state can arrive.
