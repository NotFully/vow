#!/usr/bin/env python3
"""Compares the programs that tools/plain.py built with the proved ones: every byte of output and the status.

    tests/test_plain.py --proved bin --record tests/plain.json    ask the proved programs, where they run
    tests/test_plain.py --plain build/plain                       ask the plain ones the same, on any system
"""
import argparse
import hashlib
import json
import pathlib
import random
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_programs  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
NAMES = sorted(test_programs.EFFECTS)
JUNK = [b"", b" ", b"+1", b"-0", b"007", b"\r", b"\0", b"\xff", "٣".encode(), b"18446744073709551616", b"1_0", b"0x1", b"1.0", b"\n"]


def questions(name):
    """Inputs as bytes: many good histories at once, long ones, and broken ones on their own."""
    r, make = random.Random(f"plain {name}"), getattr(test_programs, f"random_{name}")

    def history(most):
        start, commands = make(r)
        return "\n".join([start, *(r.choice(commands)() for _ in range(r.randint(0, most)))]).encode() + b"\n\n"

    yield b""
    for _ in range(50):
        yield b"".join(history(12) for _ in range(2000))
    for _ in range(5):
        yield history(200_000)
    for start, commands in test_programs.MALFORMED[name]:
        yield "\n".join([start, *commands]).encode() + b"\n\n"
    for _ in range(1000):
        words = history(6)
        at = r.randrange(len(words) + 1)
        yield words[:at] + r.choice(JUNK) + words[at + r.choice([0, 0, 1, 5]):]


def digests(folder, name):
    """All that a program says, and how often each status came, which tells where to look for a difference."""
    said, statuses = hashlib.sha256(), {}
    for question in questions(name):
        done = subprocess.run([folder / name], input=question, capture_output=True, timeout=60)
        said.update(repr((question, done.returncode, done.stdout, done.stderr)).encode())
        statuses[str(done.returncode)] = statuses.get(str(done.returncode), 0) + 1
    return {"said": said.hexdigest(), "statuses": statuses}


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--proved", type=pathlib.Path)
    options.add_argument("--plain", type=pathlib.Path)
    options.add_argument("--record", type=pathlib.Path, default=HERE / "plain.json")
    given = options.parse_args()
    if given.proved:
        found = {name: digests(given.proved.resolve(), name) for name in NAMES}
        given.record.write_text(json.dumps(found, indent=1) + "\n")
    if given.plain:
        expected, wrong = json.loads(given.record.read_text()), []
        for name in NAMES:
            found = digests(given.plain.resolve(), name)
            print(f"[{'ok' if found == expected[name] else 'FAILED'}] {name}: {found['statuses']}")
            wrong += [name] if found != expected[name] else []
        if wrong:
            sys.exit(f"not the same as the proved programs: {wrong}")


main()
