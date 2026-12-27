#!/usr/bin/env bash
# Keep the result and failed suite names together at the end of a long job log.
set -euo pipefail
shopt -s nullglob
suites=("${1:?expected suite directory}"/*.test.sh)
if (( ${#suites[@]} == 0 )); then
  printf 'No test suites found under %s\n' "$1" >&2
  exit 1
fi
failed=()
for suite in "${suites[@]}"; do
  printf '\n=== %s ===\n' "$suite"
  if ! bash "$suite"; then
    printf '::error file=%s::test failed\n' "$suite"
    failed+=("$suite")
  fi
done
printf 'Suites executed: %d, failed: %d\n' "${#suites[@]}" "${#failed[@]}"
if (( ${#failed[@]} )); then
  printf 'Failed suite: %s\n' "${failed[@]}"
  exit 1
fi
