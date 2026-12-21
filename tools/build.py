#!/usr/bin/env python3
"""Proves a Rattle program that uses vow, and writes its executable to bin/. It needs no Bazel.

    tools/build.py examples/refund     prove a program (and vow, if that has changed)
    tools/build.py --library-only      prove vow alone

The steps and their arguments are upstream's own: rattleup recorded them from Anthropic's Bazel rules for a
program that uses only `std`, and this adds one more library to them.
"""
import argparse
import hashlib
import os
import pathlib
import shutil
import subprocess
import sys
import time

HOME = pathlib.Path(__file__).resolve().parent.parent
TOOLCHAIN = pathlib.Path(os.environ.get("VOW_TOOLCHAIN", HOME / "toolchain")).resolve()
STANDARD = "core,os,access,heap,global,alloc,std"


def step(words, name):
    """Runs one step of the compiler, and stops the build if it fails."""
    # The checker trusts the cache beside a step's output, so each step starts without one, as under Bazel.
    shutil.rmtree(words[words.index("--output") + 1] + ".cache", ignore_errors=True)
    began = time.monotonic()
    done = subprocess.run(
        [TOOLCHAIN / "bin/rattle", *words],
        cwd=TOOLCHAIN / "toolchain/root",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    # A step that was killed, for lack of memory perhaps, says nothing of the proof.
    result = "ok" if done.returncode == 0 else "FAILED" if done.returncode > 0 else "KILLED"
    print(f"[{result}] {name} {words[0]} {time.monotonic() - began:.1f}s", flush=True)
    if done.returncode:
        print(done.stdout)
        sys.exit(1)


def recorded(kind, name, stem, root, proofs=()):
    """The recorded arguments of a step, for this crate."""
    words = []
    for word in (TOOLCHAIN / f"toolchain/steps/{kind}.args").read_text().splitlines():
        if word == "@EXTRA@":
            words += proofs
        else:
            words.append(word.replace("@NAME@", name).replace("@OUT@", stem).replace("@ROOT@", root))
    return words


def renamed(words, kind, output):
    """The same arguments for another step, with another output."""
    words = [kind, *words[1:]]
    words[words.index("--output") + 1] = output
    return words


def with_library(words, library):
    """Adds the library after the standard library's crates, in each list that the step has."""
    for option, suffix in (("--interface", ".rti"), ("--codegen-interface", ".rtc"), ("--contracts", ".contracts")):
        if option in words:
            end = len(words) - words[::-1].index(option) + 1
            words = [*words[:end], option, library + suffix, *words[end:]]
    return words


def without(words, options):
    """Leaves out these options, each with its value."""
    kept, rest = [], iter(words)
    for word in rest:
        if word in options:
            next(rest)
        else:
            kept.append(word)
    return kept


def antt(option, crate, folder, prefix=""):
    files = sorted((crate / folder).rglob("*.antt"))
    return [word for file in files for word in (option, f"{prefix}{file.relative_to(crate / folder)}={file}")]


def fingerprint(crate):
    """Changes with the compiler, this script or any file of the crate."""
    digest = hashlib.sha256((TOOLCHAIN / "SHA256SUMS").read_bytes() + pathlib.Path(__file__).read_bytes())
    for file in sorted(file for file in crate.rglob("*") if file.is_file()):
        digest.update(f"{file.relative_to(crate)}\0{file.stat().st_size}\0".encode() + file.read_bytes())
    return digest.hexdigest()


def prove_library(crate, out, fresh):
    name, stem, root = crate.name, str(out / crate.name), str(crate / "src/lib.rt")
    stamp, current = out / f"{name}.stamp", fingerprint(crate)
    if not fresh and stamp.exists() and stamp.read_text() == current:
        print(f"[ok] {name} is proved already")
        return stem
    stamp.unlink(missing_ok=True)

    bodies = recorded("bodies", name, stem, root)
    exports = bodies.index("--export-output")
    interface = [*bodies[:exports], "--codegen-output", f"{stem}.rtc", *bodies[exports + 2 :]]
    step(renamed(interface, "interface", f"{stem}.rti"), name)
    step(bodies, name)

    specs = antt("--antt", crate, "specs") + antt("--antt", crate, "lemmas", "Lemmas/")
    contracts = renamed(recorded("theorem", name, stem, root, specs), "contracts", f"{stem}.contracts")
    step([contracts[0], "--library-crates", STANDARD, *contracts[1:]], name)

    theorem = renamed(recorded("theorem", name, stem, root, antt("--antt", crate, "proofs")), "theorem", f"{stem}.untyped")
    end = len(theorem) - theorem[::-1].index("--contracts") + 1
    step([*theorem[:end], "--contracts", f"{stem}.contracts", *theorem[end:]], name)

    # A library isn't proved before its theorem's MIR is type checked as well.
    typing = without(theorem, {"--interface", "--codegen-interface", "--antt"})
    typing = [word for word in typing if word not in ("--untracked", root)]
    step([*renamed(typing, "typing", f"{stem}.theorem"), f"{stem}.untyped"], name)
    stamp.write_text(current)
    return stem


def prove_program(crate, library, out, binaries):
    name, stem, root = crate.name, str(out / crate.name), str(crate / "src/main.rt")
    step(with_library(recorded("bodies", name, stem, root), library), name)
    proofs = antt("--antt", crate, "proofs") + antt("--spec", crate, "specs") + antt("--spec", crate, "lemmas", "Lemmas/")
    step(with_library(recorded("theorem", name, stem, root, proofs), library), name)

    # The verdict takes every crate's bodies and theorem, with what is below first.
    verdict = recorded("verdict", name, stem, root)
    own = verdict.index(f"{stem}.rtb") - 1
    verdict[own:own] = ["--bodies", f"{library}.rtb"]
    verdict.insert(verdict.index(f"{stem}.theorem"), f"{library}.theorem")
    step(verdict, name)
    installed = binaries / name
    shutil.copy(f"{stem}.verdict", installed)
    installed.chmod(0o755)
    print(f"proved: {installed}")


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("program", nargs="?", type=pathlib.Path, help="the folder of a program, with src/main.rt")
    options.add_argument("--library-only", action="store_true", help="prove only the library")
    options.add_argument("--fresh", action="store_true", help="prove the library again, even if it hasn't changed")
    options.add_argument("--library", type=pathlib.Path, default=HOME / "vow", help="the library's folder")
    options.add_argument("--out", type=pathlib.Path, default=HOME / "build", help="where the steps write their files")
    options.add_argument("--bin", type=pathlib.Path, default=HOME / "bin", help="where the executable goes")
    given = options.parse_args()
    if bool(given.program) == given.library_only:
        options.error("give a program's folder, or --library-only")
    if given.program and not (given.program / "src/main.rt").is_file():
        options.error(f"{given.program} has no src/main.rt")
    if not (TOOLCHAIN / "bin/rattle").is_file():
        sys.exit(f"there is no compiler in {TOOLCHAIN}: run tools/setup.sh first")
    for folder in (given.out, given.bin):
        folder.mkdir(parents=True, exist_ok=True)
    if given.program:  # so that an old program isn't taken for this one if a step fails
        (given.bin / given.program.resolve().name).unlink(missing_ok=True)
    library = prove_library(given.library.resolve(), given.out.resolve(), given.fresh)
    if given.program:
        prove_program(given.program.resolve(), library, given.out.resolve(), given.bin.resolve())


main()
