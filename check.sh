#!/usr/bin/env bash
# Proves the library and every example from scratch, one at a time, and tests the programs.
# With --full it also plants bugs, which the proofs have to refuse.
set -euo pipefail
cd "$(dirname "$0")"
[ $# = 0 ] || [ "$*" = --full ] || { echo "usage: ./check.sh [--full]" >&2; exit 2; }
tools/build.py --library-only --fresh
for example in examples/*; do
  tools/build.py "$example"
done
python3 tests/test_programs.py
python3 tests/test_plain.py bin
python3 python/example_host.py
python3 tests/test_hosts.py "$@"
python3 tests/test_check.py
python3 tests/test_wire.py
python3 tests/test_log.py
python3 tests/test_recipes.py
if [ "${1:-}" = --full ]; then
  python3 tests/test_mutants.py
fi
echo "All good."
