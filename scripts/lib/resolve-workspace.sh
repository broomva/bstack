#!/usr/bin/env bash
# resolve-workspace.sh — shared workspace resolver for bstack status/metrics.
#
# Resolution order (BRO-1632):
#   1. $BROOMVA_WORKSPACE                         (explicit env override)
#   2. $PWD, when it holds a policy file in either governance folder
#   3. ~/.bstack/config.yaml `workspace:` key     (via bin/bstack-config get)
#   4. the top level of the git repository holding $PWD, else $PWD (last resort)
#
# WHY: `bstack status` + its metrics collectors previously resolved the workspace
# as `${BROOMVA_WORKSPACE:-$PWD}` only — they never consulted the configured
# `workspace` key. On a host where the env var is unset and the command runs from
# a directory other than the workspace, they silently read the wrong `.control/`
# tree and reported false blocking violations. Consulting the config key closes
# that gap durably (no need to export the env var in every shell).
#
# Usage:  source "$BSTACK_DIR/scripts/lib/resolve-workspace.sh"; ws="$(resolve_workspace)"
# The governance folder names come from the generated path registry.
# shellcheck source=scripts/lib/broomva-paths.sh
. "$(CDPATH='' cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)/broomva-paths.sh"

resolve_workspace() {
  # 1. explicit env override
  if [ -n "${BROOMVA_WORKSPACE:-}" ]; then
    printf '%s\n' "${BROOMVA_WORKSPACE}"
    return 0
  fi
  # 2. cwd IS a workspace → prefer it over the configured one. On a multi-workspace
  #    host, `cd other-ws && bstack status` should report the workspace you're
  #    standing in, not the config default. A policy file in either governance
  #    folder (names from the generated path registry) is the marker.
  local _dir
  for _dir in "${BROOMVA_REPO_DIR}" "${BROOMVA_REPO_LEGACY_DIR}"; do
    if [ -f "${PWD}/${_dir}/policy.yaml" ]; then
      printf '%s\n' "${PWD}"
      return 0
    fi
  done
  # 3. configured workspace (~/.bstack/config.yaml `workspace:` key)
  local _bin _cfg
  _bin="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../bin" 2>/dev/null && pwd || true)"
  if [ -n "${_bin}" ] && [ -f "${_bin}/bstack-config" ]; then
    _cfg="$(bash "${_bin}/bstack-config" get workspace 2>/dev/null || true)"
    if [ -n "${_cfg}" ] && [ -d "${_cfg}" ]; then
      printf '%s\n' "${_cfg}"
      return 0
    fi
  fi
  # 4. last resort: run from a subdirectory of a repository, the repository is the
  #    workspace (BRO-4147: `bstack rules` and doctor must agree there).
  #    The caller's GIT_DIR / GIT_WORK_TREE are not followed. A top level whose name holds a
  #    newline cannot cross a command substitution intact (a trailing one is dropped, which
  #    can name another folder), so it is not used.
  local _top
  _top="$(command env -u GIT_DIR -u GIT_WORK_TREE git -C "${PWD}" rev-parse --show-toplevel 2>/dev/null && printf '.')" || _top=""
  _top="${_top%.}"; _top="${_top%$'\n'}"
  case "${_top}" in
    ""|*$'\n'*) printf '%s\n' "${PWD}" ;;
    *) printf '%s\n' "${_top}" ;;
  esac
}
