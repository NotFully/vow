"""Asks the programs how they were built. On x86-64 Linux they are the very files that the proof is about."""
import os
import pathlib
import subprocess

from .client import BIN, CoreError


def builds(folder=BIN):
    """What each program says of itself. A proved one says nothing."""
    programs = [path for path in sorted(pathlib.Path(folder).iterdir()) if path.is_file() and os.access(path, os.X_OK)]
    if not programs:
        raise CoreError(f"there are no programs in {folder}")
    said = {}
    for path in programs:
        try:
            done = subprocess.run([path, "--build"], stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=True)
        except (OSError, subprocess.SubprocessError) as error:
            raise CoreError(f"{path} didn't run: {error}") from error
        said[path.name] = done.stdout.decode().strip()
    return said


def proved(folder=BIN):
    """Whether these are the proved programs themselves. Otherwise rustc built them from the same proved code."""
    return not any(builds(folder).values())
