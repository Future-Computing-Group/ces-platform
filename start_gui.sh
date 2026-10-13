#!/usr/bin/env bash
set -euo pipefail

# Compatibility wrapper for the CES Python development CLI.
# Prefer `make start` or `python3 tools/ces_dev.py start` for new workflows.

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$PROJECT_ROOT/tools/ces_dev.py" start "$@"
