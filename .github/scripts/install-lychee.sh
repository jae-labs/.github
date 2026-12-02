#!/usr/bin/env bash
set -euo pipefail

filename=lychee-x86_64-unknown-linux-gnu.tar.gz
archive="$RUNNER_TEMP/$filename"
url="https://github.com/lycheeverse/lychee/releases/download/lychee-v0.24.2/$filename"
curl -fsSL --retry 3 -o "$archive" "$url"
printf '%s  %s\n' 1f4e0ef7f6554a6ed33dd7ac144fb2e1bbed98598e7af973042fc5cd43951c9a "$archive" |
  sha256sum --check
tar -xzf "$archive" --strip-components=1 -C "$RUNNER_TEMP" \
  lychee-x86_64-unknown-linux-gnu/lychee
"$RUNNER_TEMP/lychee" --version
