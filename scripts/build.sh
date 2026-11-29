#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/.."
sh scripts/check_moonc.sh
moon check --target js
moon build --target js --release
