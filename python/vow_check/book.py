"""What a core has been told, and what it said."""
import collections
import os

from .client import Core
from .models import MODELS


def proved():
    """Whether the proved programs run on this computer. Otherwise the plain models of them do the job."""
    if os.environ.get("VOW_CHECK_PLAIN"):
        return False
    try:
        return Core("job").decide("job 1", ["next"]) == ("run", 1)
    except Exception:
        return False


class Book:
    """One history. The plain model answers at once, and `settle` asks the proved core about all of it."""

    def __init__(self, core, start):
        self.core, self.start, self.commands, self.said = core, start, [], []
        self._new = collections.deque()
        self._model = MODELS[core](start, iter(self._new.popleft, None))

    def tell(self, command):
        self.commands.append(command)
        self._new.append(command)
        self.said.append(next(self._model))
        return self.said[-1]


def settle(books, at_once=50_000):
    """Gives the proved core the last word on every history. Says whether it was there to have it."""
    if not proved():
        return False
    kinds = collections.defaultdict(list)
    for book in books:
        kinds[book.core].append(book)
    for core, mine in kinds.items():
        while mine:
            size, some = 0, []
            while mine and (not some or size + len(mine[-1].commands) < at_once):
                some.append(mine.pop())
                size += len(some[-1].commands) + 1
            for book, answers in zip(some, Core(core).decide_many([(book.start, book.commands) for book in some])):
                if answers != book.said:
                    raise RuntimeError(f"the plain model of {core!r} is wrong, please report this: {book.start} {book.commands}")
    return True


class Seat:
    """One thing that one customer at a time may have, as the core `booking` sees it. Times are in seconds.

    It is told only what customers were told: a yes when they hear it, and a cancellation when they ask for it. So the
    time that a customer has it is never longer here than it was, and two of them at once are a real mistake.
    """

    def __init__(self):
        self.book, self.people, self.names = Book("booking", f"booking {2**62}"), {}, {}
        self.owner = None

    def _who(self, name):
        number = self.people.setdefault(name, len(self.people) + 1)
        self.names[number] = name
        return number

    def held(self, name, now, until, renews=False):
        """`name` was told that it has it `until` then. The answer is None, or who else has it.
        Without `renews`, asking again may leave the end where it was."""
        who, now, until = self._who(name), int(now * 1000), int(until * 1000)
        if until <= now:
            return None  # over before they heard of it
        answer = self.book.tell(f"hold {who} {now} {now + 1}")
        if answer[0] == "holds" and (renews or answer == ("holds", who, now, now + 1)):
            self.book.tell(f"hold {who} {now} {until}")
        return self._other(answer)

    def confirmed(self, name, now):
        """`name` was told that it is theirs for good. Late is fine, as long as nobody else has it."""
        who, now = self._who(name), int(now * 1000)
        other = self._other(self.book.tell(f"hold {who} {now} {now + 1}"))
        if other is None:
            self.book.tell(f"confirm {who} {now}")
        return other

    def cancelled(self, name):
        who = self._who(name)
        self.book.tell(f"drop {who}")
        self.book.tell(f"cancel {who}")

    def _other(self, answer):
        if answer[0] == "holds":
            self.owner = answer[1]
        if answer[0] not in ("busy", "taken"):
            return None
        return self.names[self.owner]
