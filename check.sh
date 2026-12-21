#!/usr/bin/env bash
# Proves the library and every example from scratch, one at a time, and tests the programs.
# With --full it also plants bugs, which the proofs have to refuse.
set -euo pipefail
cd "$(dirname "$0")"
tools/build.py --library-only --fresh
for example in order subscription refund; do
  tools/build.py "examples/$example"
done
python3 tests/test_programs.py
if [ "${1:-}" = --full ]; then
  python3 tests/test_mutants.py
fi
echo "All good."
