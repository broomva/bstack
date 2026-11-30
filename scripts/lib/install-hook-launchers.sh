#!/usr/bin/env bash
# Retain the registered hook names used by existing rule registries.
set -eu
target="$1/scripts/bstack-hooks"
shift
mkdir -p "$target"
template="$(dirname "$0")/../../assets/templates/bstack-hook-launcher.sh"
for hook in "$@"; do
    dest="$target/$hook"
    if [ -L "$dest" ]; then continue; fi
    if [ -f "$dest" ]; then
        # Upgrade only the exact launcher shipped before capability checks.
        if ! printf '%s\n' '#!/bin/sh' 'exec bstack hook "${0##*/}" "$@"' | cmp -s - "$dest"; then continue; fi
    elif [ -e "$dest" ]; then
        continue
    fi
    install -m 755 "$template" "$dest"
done
