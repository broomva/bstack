#!/usr/bin/env bash
# Retain the registered hook names used by existing rule registries.
set -eu
target="$1/scripts/bstack-hooks"
shift
mkdir -p "$target"
for hook in "$@"; do
    if [ ! -e "$target/$hook" ] && [ ! -L "$target/$hook" ]; then
        (set -C; printf '%s\n' '#!/bin/sh' 'exec bstack hook "${0##*/}" "$@"' > "$target/$hook")
        chmod +x "$target/$hook"
    fi
done
