#!/usr/bin/env bash
set -euo pipefail

# A newly initialized repository may contain only a README. Do not treat
# ordinary scan failures or repositories with other files as empty baselines.
test "$#" -eq 1
files=$(mktemp)
trap 'rm -f -- "$files"' EXIT
git -C "$1" ls-files -z -- . ':(exclude)README.md' > "$files"
[[ ! -s "$files" ]]
