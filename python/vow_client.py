"""Asks a proved core what to do. The host stores every command first, and only then performs the effect."""
import pathlib
import subprocess

BIN = pathlib.Path(__file__).resolve().parent.parent / "bin"


class CoreError(Exception):
    """The core didn't accept its input, or didn't run."""


class Core:
    def __init__(self, name: str, folder: pathlib.Path = BIN):
        self.binary = pathlib.Path(folder) / name

    def decide_many(self, histories: list[tuple[str, list[str]]], timeout: float = 30) -> list[list[tuple]]:
        """For each (start line, command lines), the effect of every command, in order."""
        lines = [line for start, commands in histories for line in (start, *commands)]
        if any(not line or "\n" in line or "\r" in line for line in lines):
            raise CoreError("a start or a command is one line, and not an empty one")
        text = "".join("\n".join((start, *commands)) + "\n\n" for start, commands in histories)
        done = subprocess.run([self.binary], input=text, capture_output=True, text=True, timeout=timeout)
        if done.returncode:
            raise CoreError(f"{self.binary.name} refused its input (status {done.returncode})")
        answers, effects = [], []
        for line in done.stdout.splitlines():  # an empty line ends a history, which may have no effects
            if line:
                name, *numbers = line.split(" ")
                effects.append((name, *map(int, numbers)))
            else:
                answers.append(effects)
                effects = []
        if [len(a) for a in answers] != [len(commands) for _, commands in histories]:
            raise CoreError("the core gave another number of effects than there were commands")
        return answers

    def decide(self, start: str, commands: list[str]) -> tuple:
        """What to do about the last command."""
        if not commands:
            raise CoreError("there is no command to decide on")
        return self.decide_many([(start, commands)])[0][-1]
