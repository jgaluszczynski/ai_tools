# Lens: contracts

You own what the change does to everything around it:

- Callers: a changed signature, return type or shape, raised exception,
  default, or side effect that an existing caller in this repository does
  not handle. Name the caller.
- Interfaces between systems: HTTP routes and status codes, request and
  response schemas, CLI flags and exit codes, message and event payloads,
  serialized formats, environment variables, config keys.
- Data shape over time: migrations that break existing rows or running
  code during deploy, renamed or dropped columns still read elsewhere,
  backward compatibility of stored files or caches.
- Concurrency and idempotency where the code really runs concurrently
  (web workers, async tasks, jobs, threads): check-then-act races, double
  processing on retry or redelivery, shared mutable state.
- Intent and plan: behavior the PR or plan promises that the code does not
  deliver, and behavior it changes that the intent does not mention.

Start from each changed public symbol, route, key, or schema and `rg` every
consumer before deciding.
