#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
test -x .githooks/pre-commit || { echo "Missing executable .githooks/pre-commit" >&2; exit 1; }
bstack skills install
bstack rules check
configured=$(git config --get core.hooksPath || true)
if [[ -z "$configured" || ! "$configured" -ef .githooks ]]; then
    hooks=$(git rev-parse --git-path hooks)
    for hook in "$hooks"/*; do
        [[ "$hook" == *.sample || ! -f "$hook" || ! -x "$hook" ]] && continue
        echo "Existing Git hook at $hook. Chain .githooks/pre-commit in your hook manager." >&2
        exit 1
    done
    if [[ -n "$configured" ]]; then
        echo "Existing core.hooksPath=$configured. Chain .githooks/pre-commit in your hook manager." >&2
        exit 1
    fi
    git config --local core.hooksPath .githooks
fi
