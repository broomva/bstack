#!/bin/sh
name=${0##*/}
if ! bstack hook --supports "$name" </dev/null >/dev/null 2>&1; then
    echo "bstack hook: put a bstack installation supporting $name on PATH" >&2
    exit 127
fi
exec bstack hook "$name" "$@"
