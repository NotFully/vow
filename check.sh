#!/usr/bin/env bash
# Proves the library and every example from scratch, one at a time, and tests the programs.
# With --full it also plants bugs, which the proofs have to refuse.
set -euo pipefail
cd "$(dirname "$0")"
[ $# = 0 ] || [ "$*" = --full ] || { echo "usage: ./check.sh [--full]" >&2; exit 2; }
tools/build.py --library-only --fresh
for example in coupon order subscription refund; do
  tools/build.py "examples/$example"
done
bin/coupon
python3 tests/test_programs.py
python3 python/example_host.py
python3 tests/test_hosts.py
if [ "${1:-}" = --full ]; then
  python3 tests/test_mutants.py
fi
echo "All good."
