#!/usr/bin/env sh
set -eu

script_dir=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
fixture=$(mktemp -d)
trap 'rm -rf "$fixture"' EXIT HUP INT TERM
cat > "$fixture/moonc" <<'STUB'
#!/usr/bin/env sh
printf '%s\n' "$MOONFRICTION_COMPILER_TEST_VERSION"
STUB
chmod +x "$fixture/moonc"

for compiler_version in   'v1.0.0-rc1+3c0520448 (2026-11-26)'   'v1.0.0-rc1' 'v1.0.0-rc1.1' 'v1.0.0-rc2' 'v1.0.0-rc10'   '1.0.0' 'v1.0.0+build' 'v1.0.1-alpha.1' 'v1.1.0' 'v2.0.0'
do
  MOONFRICTION_COMPILER_TEST_VERSION="$compiler_version" PATH="$fixture:$PATH"     sh "$script_dir/check_moonc.sh" > "$fixture/output" 2>&1 || {
      cat "$fixture/output"
      exit 1
    }
done

for compiler_version in   'v0.10.16' 'v0.10.20' 'v0.99.99'   'v1.0.0-alpha.1' 'v1.0.0-beta.9' 'v1.0.0-rc' 'v1.0.0-rc0'   'v1.0.0-1' 'v1.0.0-rc0+rc1' 'v1.0' 'invalid'
do
  if MOONFRICTION_COMPILER_TEST_VERSION="$compiler_version" PATH="$fixture:$PATH"     sh "$script_dir/check_moonc.sh" > "$fixture/output" 2>&1
  then
    printf 'Unexpectedly accepted compiler %s\n' "$compiler_version" >&2
    exit 1
  fi
done
printf '%s\n' 'Compiler requirement regression passed (minimum 1.0.0-rc1)'
