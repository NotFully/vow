#!/usr/bin/env bash
# Downloads the Rattle compiler into toolchain/: 0.9 GB, and up to 3.4 GB unpacked.
# It is rattleup's unofficial build. Anthropic publishes no binaries, but several people who built the same
# commit from source reported this SHA-256 for bin/rattle: https://github.com/anthropics/rattle/issues/13
# Nobody has reported that of the rest of the archive, which has the standard library and its recorded proofs.
# With --check it only checks the compiler that is in toolchain/ already.
set -euo pipefail
cd "$(dirname "$0")/.."
url=https://github.com/mikamika06/rattleup/releases/download/rattle-3237c1496/rattle-x86_64-linux.tar.zst
archive_sum=71fce15c5c67b74e81a5236d9e5d1a3018adb6ad7244cd82bafa6cd810b3d78f
compiler_sum=f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0

if [ "${1:-}" = --check ]; then
  echo "$compiler_sum  toolchain/bin/rattle" | sha256sum -c
  exit
fi
[ "$(uname -sm)" = "Linux x86_64" ] && grep -qw avx2 /proc/cpuinfo || { echo "Rattle needs x86-64 Linux with AVX2" >&2; exit 1; }
for tool in curl zstd tar sha256sum python3; do
  command -v "$tool" > /dev/null || { echo "$tool is needed" >&2; exit 1; }
done
[ ! -e toolchain ] || { echo "toolchain/ is there already; remove it to install again" >&2; exit 1; }

work=$(mktemp -d "$PWD/.setup.XXXXXX")
trap 'rm -rf "$work"' EXIT
curl -fL --retry 5 -o "$work/archive" "$url"
echo "$archive_sum  $work/archive" | sha256sum -c --quiet
mkdir "$work/toolchain"
# The recorded proofs in checked.tar.gz are only for Bazel.
zstd -dc "$work/archive" | tar -xf - -C "$work/toolchain" --strip-components=1 --exclude='*/checked.tar.gz'
echo "$compiler_sum  $work/toolchain/bin/rattle" | sha256sum -c --quiet
mv "$work/toolchain" toolchain
echo "The compiler is in toolchain/. Now run ./check.sh"
