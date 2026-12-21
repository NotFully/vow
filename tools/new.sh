#!/usr/bin/env bash
# tools/new.sh NAME: starts a program from the template, in examples/NAME.
set -euo pipefail
cd "$(dirname "$0")/.."
name=${1:?usage: tools/new.sh NAME}
if ! [[ $name =~ ^[a-z][a-z0-9_]*$ ]] || [[ $name =~ ^(vow|core|os|access|heap|global|alloc|std)$ ]]; then
  echo "a name has lower case letters, digits and _, and isn't a library's: $name" >&2
  exit 2
fi
if [ -e "examples/$name" ]; then
  echo "examples/$name is there already" >&2
  exit 2
fi
cp -r template "examples/$name"
grep -rl NAME "examples/$name" | xargs sed -i "s/\bNAME\b/$name/g"
echo "Wrote examples/$name. Prove it with: tools/build.py examples/$name"
