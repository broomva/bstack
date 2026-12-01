#!/usr/bin/env bash
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
unset BROOMVA_WORKSPACE
export HOME="$scratch/home" GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
mkdir -p "$HOME" "$scratch/bin" "$scratch/install/bin" "$scratch/install/scripts"
cd "$scratch"
git init -q project
cd project
mkdir .githooks
cp "$root/assets/templates/githook-pre-commit-l3-rate.sh.template" .githooks/pre-commit
chmod +x .githooks/pre-commit
printf '#!/bin/sh\nexit 0\n' > "$scratch/install/bin/bstack"
printf '#!/bin/sh\necho checked > gate-result\n' > "$scratch/install/scripts/l3-rate-gate.sh"
chmod +x "$scratch/install/bin/bstack" "$scratch/install/scripts/l3-rate-gate.sh"
ln -s ../install/bin/bstack "$scratch/bin/bstack"
export PATH="$scratch/bin:$PATH"
setup="$root/assets/templates/setup-project.sh.template"
touch .git/hooks/pre-push
chmod +x .git/hooks/pre-push
if bash "$setup"; then exit 1; fi
if git config --get core.hooksPath; then exit 1; fi
chmod -x .git/hooks/pre-push
bash "$setup"
test "$(git config --get core.hooksPath)" = .githooks
git config core.hooksPath "$PWD/.githooks"
bash "$setup"
test "$(git config --get core.hooksPath)" = "$PWD/.githooks"
printf '#!/bin/sh\nexit 7\n' > .githooks/pre-commit.local
chmod +x .githooks/pre-commit.local
rc=0
.githooks/pre-commit || rc=$?
test "$rc" = 7
test "$(cat gate-result)" = checked
