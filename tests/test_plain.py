#!/usr/bin/env python3
"""Compares programs with what the proved ones said: every byte of output, and the status.

    tests/test_plain.py bin --record    ask the proved programs, and keep a digest of it in tests/plain.json
    tests/test_plain.py bin             see that the digests are still of these programs
    tests/test_plain.py build/plain     ask those of tools/plain.py the same, on any system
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
import test_programs  # noqa: E402  it finds the packages too
from vow_core import build  # noqa: E402

RECORD = pathlib.Path(__file__).resolve().parent / "plain.json"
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
    options.add_argument("folder", type=pathlib.Path)
    options.add_argument("--record", action="store_true")
    given = options.parse_args()
    found = {name: digests(given.folder.resolve(), name) for name in NAMES}
    if given.record:
        if build.proved(given.folder) is not True:
            sys.exit(f"{given.folder} doesn't hold the proved programs")
        RECORD.write_text(json.dumps(found, indent=1) + "\n")
    expected = json.loads(RECORD.read_text())
    for name in NAMES:
        print(f"[{'ok' if found[name] == expected[name] else 'FAILED'}] {name}: how often each status came: {found[name]['statuses']}")
    if found != expected:
        sys.exit("this isn't what the proved programs said. If those have changed, record it again")


main()
