#!/usr/bin/env python3
"""Builds the programs with plain rustc, for systems that Rattle has no target for: a Mac, and Linux on ARM.

    tools/plain.py --target aarch64-unknown-linux-musl --bin build/plain

The code is the code that was proved, with the promises and the proof attributes taken out, and nothing else changed.
So the logic is proved, and this translation of it into machine code is not: rustc is trusted, and
tests/test_plain.py compares the result with the proved programs. Asked with --build, such a program says that it is one
of these, and a proved one says nothing.
"""
import argparse
import os
import pathlib
import re
import subprocess
import sys

HOME = pathlib.Path(__file__).resolve().parent.parent
ATTRIBUTE = re.compile(r'\s*(#\[(total|partial|unconfined)\]|#!\[dialect\(Rust\)\]|#!\[targets\("x86_64-linux"\)\])\s*')
CLAUSE = re.compile(r"\s*(requires|ensures|total_if|panics_only_if)\b(\s+[a-z_]+)?\s*\{")
MAIN = "fn main() -> u8 {\n    host::serve()\n}\n"
PLAIN_MAIN = """fn main() -> std::process::ExitCode {
    if std::env::args_os().nth(1).is_some_and(|word| word == "--build") {
        println!("{}", env!("VOW_BUILD"));
        return std::process::ExitCode::SUCCESS;
    }
    host::serve().into()
}
"""


def depth(line):
    code = line.split("//")[0]
    return code.count("{") - code.count("}")


def plain(text, name):
    """The same program without what only the proof needs. What it doesn't know, it leaves for rustc to refuse."""
    out, lines = [], iter(text.splitlines())
    for line in lines:
        if ATTRIBUTE.fullmatch(line) or line == "use core::marker::Unconditional;":
            continue
        if line.lstrip().startswith("ghost "):
            if depth(line) or not line.endswith(";"):
                sys.exit(f"{name}: a ghost has to be on one line: {line}")
            continue
        if CLAUSE.match(line):
            open_, last = depth(line), line
            while open_ > 0:
                last = next(lines)
                open_ += depth(last)
            if open_ or not re.search(r"\};?$", last):
                sys.exit(f"{name}: can't tell where this ends: {line.strip()}")
            if last.endswith(";"):  # the last promise of a function that a trait only declares
                out.append(";")
            continue
        # Rattle has to be told that an effect can be dropped, and in Rust anything can.
        out.append(line.replace(" + Unconditional", "").replace("type Effect: Drop;", "type Effect;"))
    return "\n".join(out) + "\n"


def program(text, name):
    text = plain(text, name)
    if text.count(MAIN) != 1:
        sys.exit(f"{name}: main isn't the one that every program has")
    return text.replace(MAIN, PLAIN_MAIN)


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--target", help="rustc's name of the system, or else this one")
    options.add_argument("--bin", type=pathlib.Path, default=HOME / "build/plain", help="where the programs go")
    options.add_argument("--work", type=pathlib.Path, default=HOME / "build/plain-src", help="where the plain code goes")
    given = options.parse_args()

    about = dict(line.split(": ", 1) for line in subprocess.check_output(["rustc", "-vV"], text=True).splitlines()[1:])
    build = {**os.environ, "VOW_BUILD": f"rustc {about['release']} for {given.target or about['host']}, not proved"}

    def rustc(source, *words):
        # A sum that overflows stops the program, as in Rattle, and never wraps.
        flags = ["--edition=2021", "-O", "-Coverflow-checks=on", "-Cstrip=symbols", "-Dunsafe-code"]
        target = ["--target", given.target] if given.target else []
        if subprocess.run(["rustc", *flags, *target, *words, source], env=build).returncode:
            sys.exit(f"rustc refused {source}")

    def put(file, text):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        return file

    given.bin.mkdir(parents=True, exist_ok=True)
    for file in ("text", "lib"):
        library = put(given.work / f"vow/{file}.rs", plain((HOME / f"vow/src/{file}.rt").read_text("utf-8"), file))
    rlib = given.work / "libvow.rlib"
    rustc(library, "--crate-type=rlib", "--crate-name=vow", "-o", rlib)
    for crate in sorted((HOME / "examples").iterdir()):
        name = crate.name
        put(given.work / name / "host.rs", plain((crate / "src/host.rt").read_text("utf-8"), name))
        source = put(given.work / name / "main.rs", program((crate / "src/main.rt").read_text("utf-8"), name))
        rustc(source, f"--crate-name={name}", "--extern", f"vow={rlib}", "-o", given.bin / name)
        print(f"built, not proved: {given.bin / name}")


main()
