#!/usr/bin/env sh
set -eu

version=$(moonc -v)
printf '%s\n' "$version"
if ! printf '%s\n' "$version" | awk '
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
  # Compare SemVer prerelease identifiers with the minimum identifier rc1.
  # Numeric identifiers sort before alphabetic ones. Build metadata is ignored.
  split(prerelease, pre, /[.]/)
  release_candidate = prerelease == "" ||
    (pre[1] !~ /^[0-9]+$/ && ("x" pre[1]) >= "xrc1")
  supported = later_core || (release_core && release_candidate)
}
END { exit !supported }'
then
  printf '%s\n' 'MoonFriction requires moonc 1.0.0-rc1 or later.' >&2
  exit 1
fi
