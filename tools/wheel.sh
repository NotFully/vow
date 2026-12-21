#!/usr/bin/env bash
# Builds the package vow-check into dist/: a wheel with the proved programs, for x86-64 Linux, and one without them,
# for every other computer. Prove the examples first, with ./check.sh. It publishes nothing.
set -euo pipefail
cd "$(dirname "$0")/.."
cores=(agent approval booking coupon job order refund stock subscription)
for core in "${cores[@]}"; do
  [ -x "bin/$core" ] || { echo "bin/$core is missing: run ./check.sh first" >&2; exit 1; }
done
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/vow_check"
cp python/pyproject.toml python/hatch_build.py python/README.md LICENSE "$work"
cp python/vow_check/*.py "$work/vow_check"
cp python/NOTICE "$work"
rm -rf dist
uv build -q "$work" --sdist --wheel --out-dir "$PWD/dist"
mkdir "$work/vow_check/bin"
for core in "${cores[@]}"; do install -m 755 "bin/$core" "$work/vow_check/bin/"; done
notices=toolchain/notices/rattle
{ cat "$notices/NOTICE" "$notices/LICENSE"; find "$notices/library" -type f | LC_ALL=C sort | while read -r file; do
  printf '\n\n======== %s ========\n\n' "${file#"$notices"/}"; cat "$file"; done; } > "$work/vow_check/bin/third_party_notices.txt"
uv build -q "$work" --wheel --out-dir "$PWD/dist"
(cd dist && sha256sum ./*)
