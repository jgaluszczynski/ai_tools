# Implementer checklist

Run this before you call a change done or ask for a review. Each item is a
class of finding that review rounds kept catching after the fact; checking
it here is cheaper than another round. Fix what it turns up, then say in
one line which items you checked.

## File modes

- `git diff --summary <base> | rg 'mode change'` lists every mode change.
  Each one must be intended: a script that is run directly gets `100755`,
  everything else stays `100644`.
- Files that hold secrets, tokens, or keys are created `0600` (`os.open`
  with a mode, `umask 077`, `chmod 600`), never left at the default.
- No `0777`, `0666`, or `chmod -R` on a directory you did not create.

## Path handling

- Join paths with `pathlib` or `os.path.join`, not string concatenation.
- A path built from input (CLI argument, config value, archive member,
  HTTP field) is resolved and checked against its base before use:
  `target.resolve().is_relative_to(base.resolve())`. Reject `..` and
  absolute paths there.
- Temporary files come from `tempfile` / `mktemp`, not a fixed `/tmp/name`.
- Writes that replace a file go to a temp file in the same directory and
  are moved into place.

## Secret-like values in tests and fixtures

- Test tokens, passwords, and keys are obviously fake (`test-token`,
  `not-a-real-key`), never strings shaped like a real credential, which
  secret scanners flag and reviewers question.
- `git diff <base> | rg -n 'AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|xox[abprs]-|sk-[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|eyJ[A-Za-z0-9_-]{10,}\.'`
  prints nothing.
- No real hostnames, account ids, or emails in fixtures unless the repo
  already uses them.

## Then

Run the repo's own checks (lint and tests as the repo documents them)
and list what you ran.
