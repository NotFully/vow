#!/usr/bin/env bash
# Builds the package vow-core into dist/core/: the programs and the journal, for one system. It publishes nothing.
#   tools/core_wheel.sh                         for x86-64 Linux, with the proved programs. Run ./check.sh first
#   tools/core_wheel.sh aarch64-apple-darwin    with the programs that rustc builds from the proved code, for one of
#                                               aarch64-apple-darwin, x86_64-apple-darwin, aarch64-unknown-linux-musl
set -euo pipefail
cd "$(dirname "$0")/.."
target=${1:-}
export MACOSX_DEPLOYMENT_TARGET=11.0
case "$target" in
  "") platform=manylinux2014_x86_64.musllinux_1_1_x86_64 ;;
  aarch64-unknown-linux-musl) platform=manylinux2014_aarch64.musllinux_1_1_aarch64 ;;
  aarch64-apple-darwin) platform=macosx_11_0_arm64 ;;
  x86_64-apple-darwin) platform=macosx_11_0_x86_64 ;;
  *) echo "there is no wheel for $target" >&2; exit 2 ;;
esac
cores=(agent approval booking coupon job order refund stock subscription)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
programs=bin
if [ -n "$target" ]; then
  programs=$work/programs
  python3 tools/plain.py --target "$target" --bin "$programs"
fi
mkdir -p "$work/package/vow_core/bin"
cp python/vow_core/{pyproject.toml,hatch_build.py,README.md,NOTICE} LICENSE "$work/package"
cp python/vow_core/{__init__,__main__,build,journal,postgres}.py python/vow_check/client.py "$work/package/vow_core"
for core in "${cores[@]}"; do
  [ -x "$programs/$core" ] || { echo "$programs/$core is missing: run ./check.sh first" >&2; exit 1; }
  # A wheel of proved programs must not get another one by mistake, nor the other way round.
  said=$("$programs/$core" --build < /dev/null)
  case "$target/$said" in
    /) ;;
    ?*/*" for $target, not proved") ;;
    *) echo "$programs/$core is of another build: ${said:-proved}" >&2; exit 1 ;;
  esac
  install -m 755 "$programs/$core" "$work/package/vow_core/bin/"
done
third=$work/package/vow_core/bin/third_party_notices.txt
if [ -z "$target" ]; then
  notices=toolchain/notices/rattle
  { cat "$notices/NOTICE" "$notices/LICENSE"; find "$notices/library" -type f | LC_ALL=C sort | while read -r file; do
    printf '\n\n======== %s ========\n\n' "${file#"$notices"/}"; cat "$file"; done; } > "$third"
else
  notices=$(rustc --print sysroot)/share/doc/rust
  { echo "The programs hold parts of the Rust standard library. COPYRIGHT-library.html has its notices."
    case "$target" in *musl) echo "They also hold parts of musl, Copyright 2005-2020 Rich Felker, et al., under the MIT license." ;; esac
    for license in Apache-2.0 MIT BSD-2-Clause Unicode-3.0; do
      printf '\n\n======== %s ========\n\n' "$license"; cat "$notices/licenses/$license.txt"; done; } > "$third"
  install -m 644 "$notices/COPYRIGHT-library.html" "$work/package/vow_core/bin/"
fi
rm -rf dist/core
VOW_PLATFORM=$platform uv build -q "$work/package" --wheel --out-dir "$PWD/dist/core"
(cd dist/core && python3 -c 'import hashlib, pathlib
for file in pathlib.Path().glob("*.whl"): print(hashlib.sha256(file.read_bytes()).hexdigest(), file)')
