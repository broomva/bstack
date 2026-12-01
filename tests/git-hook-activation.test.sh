#!/usr/bin/env bash
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
unset BROOMVA_WORKSPACE
export HOME="$scratch/home" GIT_CONFIG_GLOBAL="$scratch/gitconfig" GIT_CONFIG_NOSYSTEM=1
mkdir "$HOME"
git init -q --template= "$scratch/project"
cd "$scratch/project"
install_gate() { bash "$root/scripts/install-l3-stability.sh" --workspace="$PWD" > "$scratch/install"; }
check_doctor() {
    bash "$root/scripts/doctor.sh" > "$scratch/doctor"
    grep -F "$1" "$scratch/doctor"
}
mkdir -p .git/hooks
touch .git/hooks/pre-push
chmod +x .git/hooks/pre-push
install_gate
if git config --local --get core.hooksPath; then exit 1; fi
check_doctor '[info] G1 hook installed'
chmod -x .git/hooks/pre-push
git config --global core.hooksPath .custom-hooks
install_gate
if git config --local --get core.hooksPath; then exit 1; fi
git config --global --unset core.hooksPath
install_gate
test "$(git config --local core.hooksPath)" = .githooks
check_doctor '[ok] G1 git pre-commit hook wired'
chmod -x .githooks/pre-commit
check_doctor 'chmod +x .githooks/pre-commit'
