#!/usr/bin/env bash
# tools/new.sh NAME [EXAMPLE]: starts a program of your own in examples/NAME, from the template or from an example.
set -euo pipefail
cd "$(dirname "$0")/.."
name=${1:?usage: tools/new.sh NAME [EXAMPLE]}
if ! [[ $name =~ ^[a-z][a-z0-9_]*$ ]] || [[ $name =~ ^(vow|core|os|access|heap|global|alloc|std)$ ]]; then
  echo "a name has lower case letters, digits and _, and isn't a library's: $name" >&2
  exit 2
fi
if [ -e "examples/$name" ]; then
  echo "examples/$name is there already" >&2
  exit 2
fi
if [ $# -gt 1 ]; then
  if ! [ -f "examples/$2/src/main.rt" ]; then
    echo "there is no example $2. There are: $(ls examples | xargs)" >&2
    exit 2
  fi
  cp -r "examples/$2" "examples/$name"
  grep -rl "Rattle\.$2\." "examples/$name" | xargs sed -i "s/Rattle\.$2\./Rattle.$name./g"
else
  cp -r template "examples/$name"
  grep -rl NAME "examples/$name" | xargs sed -i "s/\bNAME\b/$name/g"
fi
echo "Wrote examples/$name. Prove it with: tools/build.py examples/$name"
