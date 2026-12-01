#!/usr/bin/env bash
# Generate the committable bootstrap output in a new directory.
set -euo pipefail
unset CDPATH BROOMVA_WORKSPACE GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
root=$(cd "$(dirname "$0")/.." && pwd -P)
dest=${1:?usage: generate-project-template.sh NEW_DIRECTORY}
: "${BSTACK_CORRECT:?set BSTACK_CORRECT to the pinned correct.py}"
dest="$(cd "$(dirname "$dest")" && pwd -P)/$(basename "$dest")"
if [[ -e "$dest" || -L "$dest" ]]; then
    echo "destination already exists: $dest" >&2
    exit 1
fi
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
export HOME="$scratch/home" GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export BSTACK_SKIP_SKILLS=1 BSTACK_NO_PLUGIN=1 PATH="$root/bin:$PATH"
mkdir -p "$HOME" "$scratch/agentic-project-template"
cd "$scratch/agentic-project-template"
git init -qb generation
git -c user.name=bootstrap -c user.email=bootstrap@example.invalid commit --allow-empty -qm seed
bstack bootstrap "$PWD"
bstack rules check
bstack doctor
git add -A
git ls-files -z | tar -cf "$scratch/tree.tar" --null -T -
mkdir "$dest"
tar -xf "$scratch/tree.tar" -C "$dest"
