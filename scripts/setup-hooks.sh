#!/bin/sh
# Install the project's versioned git hooks. Run once after cloning.
#
#   ./scripts/setup-hooks.sh
#
# Points git at the tracked hooks/ directory instead of the local, untracked
# .git/hooks. Re-run is harmless (idempotent).
set -e

repo_root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$repo_root"

git config core.hooksPath hooks
chmod +x hooks/* 2>/dev/null || true

echo "✓ git hooks installed (core.hooksPath = hooks)"
echo "  Active: commit-msg → requires docs/DECISIONS.md update on code commits"
echo "          (bypass trivial commits with [skip-log] in the message)."
