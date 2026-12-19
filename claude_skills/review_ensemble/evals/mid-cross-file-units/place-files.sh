#!/usr/bin/env bash
# Builds a git repo whose feature branch holds the change under review, with origin/main as the base.
set -eu
F="$(cd "$(dirname "$0")/files" && pwd)"
git init -q --bare -b main ../origin.git
git init -q -b main . && git remote add origin ../origin.git
git config user.email eval@example.test; git config user.name eval
cp -R "$F/base/." . && git add -A && git commit -qm "Initial version" && git push -q origin main
git remote set-head origin main >/dev/null
git checkout -q -b feature
cp -R "$F/change/." . && git add -A && git commit -qm "$(cat "$F/commit_msg.txt")"
