"""Asks a proved core what to do. To keep the commands as well, see vow_journal.py in the repository."""
import pathlib
import subprocess

HERE = pathlib.Path(__file__).resolve().parent
# A wheel brings the programs along. In the repository they are where tools/build.py puts them.
BIN = HERE / "bin" if (HERE / "bin").is_dir() else HERE.parent.parent / "bin"


class CoreError(Exception):
    """The core refused its input, or didn't run."""


class Core:
    def __init__(self, name, folder=BIN):
        self.name = name
        self.binary = pathlib.Path(folder) / name

    def decide_many(self, histories, timeout=30):
        """For each (start line, command lines), the effect of every command, in order."""
        histories = [(start, list(commands)) for start, commands in histories]
        lines = [line for start, commands in histories for line in (start, *commands)]
        if any(not isinstance(line, str) or not line or "\n" in line or "\r" in line for line in lines):
            raise CoreError("a start or a command is one line of text, and not an empty one")
        text = "".join("\n".join((start, *commands)) + "\n\n" for start, commands in histories)
        try:
            done = subprocess.run([self.binary], input=text.encode(), capture_output=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise CoreError(f"{self.binary} didn't run: {error}") from error
        if done.returncode:
            raise CoreError(f"{self.name} refused its input: {self._reason(done.stderr, histories)}")
        answers, effects = [], []
        for line in done.stdout.decode().splitlines():  # an empty line ends a history, which may have no effects
            if line:
                name, *numbers = line.split(" ")
                effects.append((name, *map(int, numbers)))
            else:
                answers.append(effects)
                effects = []
        if [len(a) for a in answers] != [len(commands) for _, commands in histories]:
            raise CoreError("the core gave another number of effects than there were commands")
        return answers

    @staticmethod
    def _reason(said, histories):
        """The line that the core couldn't read. It says only the number, and that counts the empty lines too."""
        words = said.decode(errors="replace").split()
        if words[:1] != ["line"] or not words[1].isdigit():
            return said.decode(errors="replace").strip() or "it said nothing"
        with_ends = [line for start, commands in histories for line in (start, *commands, "")]
        number = int(words[1]) - 1
        return f"can't read {with_ends[number]!r}" if number < len(with_ends) else "it ends too early"

    def decide(self, start, commands):
        """The effect of the last command. It belongs to whoever stored that command, and to nobody else."""
        commands = list(commands)
        if not commands:
            raise CoreError("there is no command to decide on")
        return self.decide_many([(start, commands)])[0][-1]
