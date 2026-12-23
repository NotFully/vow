#!/usr/bin/env bash
# Builds the package vow-core into dist/core/: the proved programs and the journal, for x86-64 Linux.
# Prove the examples first, with ./check.sh. It publishes nothing.
set -euo pipefail
cd "$(dirname "$0")/.."
cores=(agent approval booking coupon job order refund stock subscription)
for core in "${cores[@]}"; do
  [ -x "bin/$core" ] || { echo "bin/$core is missing: run ./check.sh first" >&2; exit 1; }
done
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/vow_core/bin"
cp python/vow_core/{pyproject.toml,hatch_build.py,README.md,NOTICE} LICENSE "$work"
cp python/vow_core/{__init__,journal,postgres}.py python/vow_check/client.py "$work/vow_core"
for core in "${cores[@]}"; do install -m 755 "bin/$core" "$work/vow_core/bin/"; done
notices=toolchain/notices/rattle
{ cat "$notices/NOTICE" "$notices/LICENSE"; find "$notices/library" -type f | LC_ALL=C sort | while read -r file; do
  printf '\n\n======== %s ========\n\n' "${file#"$notices"/}"; cat "$file"; done; } > "$work/vow_core/bin/third_party_notices.txt"
rm -rf dist/core
uv build -q "$work" --wheel --out-dir "$PWD/dist/core"
(cd dist/core && sha256sum ./*.whl)
