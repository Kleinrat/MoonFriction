#!/usr/bin/env sh
set -eu

case "$#:${1-}" in
  0:) minimum=1 ;;
  1:--release) minimum=3 ;;
  *) echo "Usage: sh scripts/check_moonc.sh [--release]" >&2; exit 2 ;;
esac

version=$(moonc -v)
printf '%s\n' "$version"
if ! printf '%s\n' "$version" | awk -v minimum="$minimum" '
NR == 1 && $1 ~ /^v?[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?([+][0-9A-Za-z.-]+)?$/ {
  version = $1
  sub(/^v/, "", version)
  split(version, parts, /[-+]/)
  split(parts[1], v, /[.]/)
  prerelease = ""
  if (substr(version, length(parts[1]) + 1, 1) == "-") {
    prerelease = substr(version, length(parts[1]) + 2)
    sub(/[+].*$/, "", prerelease)
  }
  later_core = (v[1] > 1 || (v[1] == 1 && (v[2] > 0 || v[3] > 0)))
  release_core = (v[1] == 1 && v[2] == 0 && v[3] == 0)
  # MoonBit uses rcN. Compare the counter numerically so rc10 follows rc3.
  split(prerelease, pre, /[.]/)
  release_candidate = prerelease == "" ||
    (pre[1] ~ /^rc[0-9]+$/ && substr(pre[1], 3) + 0 >= minimum)
  supported = later_core || (release_core && release_candidate)
}
END { exit !supported }'
then
  printf '%s\n' "MoonFriction requires moonc 1.0.0-rc$minimum or later." >&2
  exit 1
fi
