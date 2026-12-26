#!/bin/bash
# Run the downloaded project with a clean system PATH. Project data stays in JSON.
set -euo pipefail
umask 077
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
cd -P -- "$(dirname "$0")"
if [[ $(uname -sm) != 'Darwin arm64' ]]; then
  echo 'This launcher requires an Apple Silicon Mac with a native Terminal.' >&2
  exit 1
fi
if ! xcode-select -p >/dev/null 2>&1; then
  echo 'Apple Command Line Tools are required. Confirm the macOS installation dialog to continue.'
  xcode-select --install
  for ((i=0; i<360; i++)); do
    if xcode-select -p >/dev/null 2>&1; then break; fi
    sleep 5
  done
  xcode-select -p >/dev/null
fi
echo '@RUNNER_SHA@  runner.zip' | shasum -a 256 -c - >/dev/null
exec /usr/bin/env -i HOME="$HOME" PATH="$PATH" TMPDIR="${TMPDIR:-/tmp}" \
  LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 /usr/bin/python3 -I -B ./runner.zip
